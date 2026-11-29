"""
Data portability and account erasure: CSV export, JSON import (merge), account deletion.

Import is deliberately conservative: it only ever ADDS data to the signed-in user's own account,
never overwrites existing logs, never touches profile/security fields, enforces size limits and
validates every field, and runs inside one transaction (all-or-nothing).
"""
import csv
import io
import json
from datetime import date
from typing import Any, Dict

from sqlalchemy.orm import Session

from models import AuthToken, Habit, HabitLog, Note, RateLimitEvent, StreakFreeze, User
import schedule

MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_HABITS = 200
MAX_LOGS = 200_000
MAX_NOTES = 20_000


class ImportError_(ValueError):
    """Raised for invalid import files; the message is safe to show to the user."""


# ---------------------------------------------------------------- CSV export
def _csv_safe(value: Any) -> Any:
    """Neutralise spreadsheet formula injection (cells starting with = + - @ are executed by Excel)."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def export_logs_csv(db: Session, user: User) -> str:
    habits = {h.id: h for h in db.query(Habit).filter(Habit.user_id == user.id).all()}
    logs = (db.query(HabitLog).filter(HabitLog.user_id == user.id)
            .order_by(HabitLog.date, HabitLog.habit_id).all())
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["date", "habit", "category", "completed", "value", "notes"])
    for log in logs:
        habit = habits.get(log.habit_id)
        writer.writerow([
            log.date.isoformat(),
            _csv_safe(habit.name if habit else ""),
            _csv_safe(habit.category if habit else ""),
            "yes" if log.completed else "no",
            log.value if log.value is not None else "",
            _csv_safe(log.notes or ""),
        ])
    return out.getvalue()


# ---------------------------------------------------------------- JSON import
def _text(value: Any, field: str, max_len: int, required: bool = False, default: str = "") -> str:
    if value is None or value == "":
        if required:
            raise ImportError_(f"Missing required field '{field}'.")
        return default
    if not isinstance(value, str):
        value = str(value)
    value = value.strip()
    if required and not value:
        raise ImportError_(f"Missing required field '{field}'.")
    return value[:max_len]


def _date(value: Any, field: str) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except (ValueError, TypeError):
        raise ImportError_(f"Invalid date in '{field}': {str(value)[:30]!r}.")


def _int(value: Any, lo: int, hi: int, default: int) -> int:
    try:
        return max(lo, min(hi, int(value)))
    except (ValueError, TypeError):
        return default


def _color(value: Any, default: str) -> str:
    value = str(value or "").strip()
    return value if len(value) <= 9 and value.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in value[1:]) and len(value) > 1 else default


def parse_import_bytes(raw: bytes) -> Dict[str, Any]:
    if len(raw) > MAX_IMPORT_BYTES:
        raise ImportError_("File is too large (limit 10 MB).")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ImportError_("That file is not valid JSON.")
    if not isinstance(data, dict):
        raise ImportError_("Unexpected file format.")
    version = str(data.get("export_version", ""))
    if not version.startswith("1."):
        raise ImportError_("This does not look like a Habit CRM / Focus OS backup (missing or unsupported export_version).")
    return data


def import_user_data(db: Session, user: User, data: Dict[str, Any]) -> Dict[str, int]:
    """Merges a backup into `user`'s account. Returns counts of what was added/skipped."""
    habits_in = data.get("habits") or []
    logs_in = data.get("habit_logs") or []
    notes_in = data.get("notes") or []
    for name, items, cap in (("habits", habits_in, MAX_HABITS), ("habit_logs", logs_in, MAX_LOGS), ("notes", notes_in, MAX_NOTES)):
        if not isinstance(items, list):
            raise ImportError_(f"'{name}' must be a list.")
        if len(items) > cap:
            raise ImportError_(f"Too many {name} (limit {cap}).")

    summary = {"habits_added": 0, "habits_matched": 0, "logs_added": 0, "logs_skipped": 0,
               "notes_added": 0, "notes_skipped": 0}
    try:
        existing = {h.name.strip().lower(): h for h in db.query(Habit).filter(Habit.user_id == user.id).all()}
        if len(existing) + len(habits_in) > MAX_HABITS * 2:
            raise ImportError_("Account would exceed the maximum number of habits.")
        id_map: Dict[Any, int] = {}
        next_order = max([h.display_order or 0 for h in existing.values()] + [0]) + 1

        for item in habits_in:
            if not isinstance(item, dict):
                raise ImportError_("Each habit must be an object.")
            name = _text(item.get("name"), "habit.name", 100, required=True)
            habit = existing.get(name.lower())
            if habit is None:
                subtopics = item.get("subtopics")
                if isinstance(subtopics, list):
                    subtopics = ", ".join(str(s).strip() for s in subtopics if str(s).strip())
                activation = item.get("activation_date")
                try:
                    stype, sdays, starget = schedule.normalize_schedule(
                        item.get("schedule_type"), item.get("schedule_days"), item.get("weekly_target"))
                except ValueError:
                    stype, sdays, starget = schedule.SCHEDULE_DAILY, None, None
                habit = Habit(
                    schedule_type=stype, schedule_days=sdays, weekly_target=starget,
                    user_id=user.id,
                    name=name,
                    category=_text(item.get("category"), "habit.category", 50, default="General") or "General",
                    description=_text(item.get("description"), "habit.description", 255) or None,
                    subtopics=_text(subtopics, "habit.subtopics", 2000) or None,
                    icon=_text(item.get("icon"), "habit.icon", 20, default="🎯") or "🎯",
                    color=_color(item.get("color"), "#10b981"),
                    daily_target=_int(item.get("daily_target"), 1, 100, 1),
                    is_active=bool(item.get("is_active", True)),
                    display_order=next_order,
                    activation_date=_date(activation, "habit.activation_date") if activation else None,
                )
                db.add(habit)
                db.flush()
                existing[name.lower()] = habit
                next_order += 1
                summary["habits_added"] += 1
            else:
                summary["habits_matched"] += 1
            if item.get("id") is not None:
                id_map[item["id"]] = habit.id

        # logs ---------------------------------------------------------------
        have_logs = {(l.habit_id, l.date) for l in db.query(HabitLog.habit_id, HabitLog.date).filter(HabitLog.user_id == user.id)}
        for item in logs_in:
            if not isinstance(item, dict):
                raise ImportError_("Each habit log must be an object.")
            habit_id = id_map.get(item.get("habit_id"))
            if habit_id is None:
                summary["logs_skipped"] += 1
                continue
            log_date = _date(item.get("date"), "habit_log.date")
            if (habit_id, log_date) in have_logs:
                summary["logs_skipped"] += 1
                continue
            db.add(HabitLog(
                user_id=user.id, habit_id=habit_id, date=log_date,
                completed=bool(item.get("completed", False)),
                value=_int(item.get("value"), 0, 1_000_000, 1),
                notes=_text(item.get("notes"), "habit_log.notes", 255) or None,
            ))
            have_logs.add((habit_id, log_date))
            summary["logs_added"] += 1

        # notes --------------------------------------------------------------
        have_notes = {(n.title, n.date, n.content) for n in
                      db.query(Note.title, Note.date, Note.content).filter(Note.user_id == user.id)}
        for item in notes_in:
            if not isinstance(item, dict):
                raise ImportError_("Each note must be an object.")
            title = _text(item.get("title"), "note.title", 255, required=True)
            content = _text(item.get("content"), "note.content", 20000)
            note_date = _date(item.get("date"), "note.date")
            if (title, note_date, content) in have_notes:
                summary["notes_skipped"] += 1
                continue
            db.add(Note(
                user_id=user.id, habit_id=id_map.get(item.get("habit_id")),
                title=title, content=content, date=note_date,
                tag=_text(item.get("tag"), "note.tag", 100) or None,
                category=_text(item.get("category"), "note.category", 100, default="General") or "General",
                is_pinned=bool(item.get("is_pinned", False)),
            ))
            have_notes.add((title, note_date, content))
            summary["notes_added"] += 1

        goals = data.get("weekly_goals")
        if isinstance(goals, list) and goals and not user.weekly_goals:
            cleaned = [str(g).strip() for g in goals if str(g).strip()][:5]
            user.weekly_goals = json.dumps(cleaned)

        db.commit()
    except ImportError_:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    return summary


# ---------------------------------------------------------------- erasure
def delete_account(db: Session, user: User) -> None:
    """Permanently removes the user and everything they own (explicit deletes: SQLite does not enforce FK cascades)."""
    uid = user.id
    db.query(HabitLog).filter(HabitLog.user_id == uid).delete(synchronize_session=False)
    habit_ids = [h for (h,) in db.query(Habit.id).filter(Habit.user_id == uid)]
    if habit_ids:
        db.query(HabitLog).filter(HabitLog.habit_id.in_(habit_ids)).delete(synchronize_session=False)
    db.query(Note).filter(Note.user_id == uid).delete(synchronize_session=False)
    db.query(StreakFreeze).filter(StreakFreeze.user_id == uid).delete(synchronize_session=False)
    db.query(Habit).filter(Habit.user_id == uid).delete(synchronize_session=False)
    db.query(AuthToken).filter(AuthToken.user_id == uid).delete(synchronize_session=False)
    db.query(RateLimitEvent).filter(RateLimitEvent.identifier == f"user:{uid}").delete(synchronize_session=False)
    db.query(RateLimitEvent).filter(RateLimitEvent.identifier == user.email).delete(synchronize_session=False)
    db.query(User).filter(User.id == uid).delete(synchronize_session=False)
    db.commit()
