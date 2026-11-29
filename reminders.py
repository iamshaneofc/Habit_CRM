"""
Daily habit reminder emails.

`send_due_reminders()` is safe to call as often as you like (every 5-15 minutes): each user gets at
most one reminder per local day, sent once their local time passes their chosen reminder time
(within a 3 hour window, so an outage does not produce a stale 11pm "reminder"), and only when there is
something left to do today. Requires a verified email address.
"""
import logging
import re
from datetime import date, timedelta
from typing import Dict, List

from sqlalchemy import or_
from sqlalchemy.orm import Session

import auth
import database
import email_service
import insights
import schedule
import timeutil
from models import Habit, HabitLog, StreakFreeze, User

logger = logging.getLogger("habit_crm.reminders")

DEFAULT_REMINDER_TIME = "20:00"
SEND_WINDOW_MINUTES = 180
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
UNSUBSCRIBE_PURPOSE = "unsubscribe_reminders"
UNSUBSCRIBE_SUMMARY_PURPOSE = "unsubscribe_summary"
SUMMARY_START_MINUTES = 8 * 60       # Monday 08:00 local
SUMMARY_WINDOW_MINUTES = 180


def valid_time(value: str) -> bool:
    return bool(value and TIME_RE.match(value))


def _minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def pending_habits(db: Session, user: User, local_today: date) -> List[Dict]:
    """Active habits the user still has to do today, honouring schedules and freezes."""
    habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).order_by(Habit.display_order, Habit.id).all()  # noqa: E712
    if not habits:
        return []
    ids = [h.id for h in habits]
    monday = local_today - timedelta(days=local_today.weekday())
    done_today = {hid for (hid,) in db.query(HabitLog.habit_id).filter(
        HabitLog.habit_id.in_(ids), HabitLog.date == local_today, HabitLog.completed == True)}  # noqa: E712
    week_counts: Dict[int, int] = {}
    for hid, _d in db.query(HabitLog.habit_id, HabitLog.date).filter(
            HabitLog.habit_id.in_(ids), HabitLog.date >= monday, HabitLog.date <= local_today,
            HabitLog.completed == True):  # noqa: E712
        week_counts[hid] = week_counts.get(hid, 0) + 1
    frozen_today = {hid for (hid,) in db.query(StreakFreeze.habit_id).filter(
        StreakFreeze.habit_id.in_(ids), StreakFreeze.date == local_today)}

    pending = []
    for h in habits:
        if h.id in done_today or h.id in frozen_today:
            continue
        if h.schedule_type == schedule.SCHEDULE_WEEKLY_COUNT:
            if week_counts.get(h.id, 0) >= (h.weekly_target or 1):
                continue
        elif not schedule.is_scheduled(h.schedule_type, h.schedule_days, local_today):
            continue
        pending.append({"id": h.id, "name": h.name, "icon": h.icon or "🎯", "habit": h})
    return pending


def make_unsubscribe_token(user: User) -> str:
    return auth.create_purpose_token(user, UNSUBSCRIBE_PURPOSE, days=365)


def _compose(user: User, pending: List[Dict], streaks: Dict[int, int], base_url: str):
    name = (user.display_name or user.full_name or user.email.split("@")[0]).split(" ")[0]
    n = len(pending)
    subject = f"⏰ {n} habit{'s' if n != 1 else ''} left today"
    token = make_unsubscribe_token(user)
    unsubscribe_page = f"{base_url}/unsubscribe?token={token}"
    unsubscribe_api = f"{base_url}/api/reminders/unsubscribe?token={token}"

    lines = []
    for p in pending[:12]:
        streak = streaks.get(p["id"], 0)
        suffix = f" - protect your {streak}-day streak" if streak >= 3 else ""
        lines.append(f"  {p['icon']} {p['name']}{suffix}")
    more = f"\n  ...and {n - 12} more" if n > 12 else ""
    text = (f"Hi {name},\n\nA quick nudge - you still have {n} habit{'s' if n != 1 else ''} to do today:\n\n"
            + "\n".join(lines) + more + f"\n\nOpen your dashboard: {base_url}/\n\n"
            f"Don't want these? Unsubscribe: {unsubscribe_page}\n")
    items_html = "".join(
        f"<li style='margin:4px 0'>{p['icon']} {_esc(p['name'])}"
        + (f" <span style='color:#10b981'>- protect your {streaks.get(p['id'], 0)}-day streak</span>" if streaks.get(p['id'], 0) >= 3 else "")
        + "</li>" for p in pending[:12])
    html = email_service._wrap_html(
        f"{n} habit{'s' if n != 1 else ''} left today",
        f"<p>Hi {_esc(name)}, a quick nudge:</p><ul style='padding-left:18px'>{items_html}</ul>"
        + email_service._button(f"{base_url}/", "Open my dashboard")
        + f"<p style='font-size:12px'><a href='{unsubscribe_page}' style='color:#94a3b8'>Unsubscribe from reminders</a></p>")
    headers = {"List-Unsubscribe": f"<{unsubscribe_api}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
    return subject, text, html, headers


def _esc(value: str) -> str:
    return (value or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def send_due_reminders(db: Session = None, base_url: str = None) -> Dict[str, int]:
    """Sends every reminder that is due right now. Returns counters for logging/monitoring."""
    own_session = db is None
    db = db or database.SessionLocal()
    stats = {"checked": 0, "sent": 0, "skipped_nothing_pending": 0, "skipped_not_due": 0, "failed": 0}
    try:
        base_url = base_url or email_service.get_base_url()
        users = db.query(User).filter(
            User.reminders_enabled == True, User.is_active == True, User.email_verified == True  # noqa: E712
        ).all()
        for user in users:
            stats["checked"] += 1
            tz_now = timeutil.now(user.timezone)
            local_today = tz_now.date()
            due_at = _minutes(user.reminder_time if valid_time(user.reminder_time) else DEFAULT_REMINDER_TIME)
            minutes_now = tz_now.hour * 60 + tz_now.minute
            if not (due_at <= minutes_now < due_at + SEND_WINDOW_MINUTES) or user.last_reminder_date == local_today:
                stats["skipped_not_due"] += 1
                continue

            # Claim today's slot atomically so overlapping runs cannot double-send.
            claimed = db.query(User).filter(
                User.id == user.id,
                or_(User.last_reminder_date.is_(None), User.last_reminder_date < local_today),
            ).update({"last_reminder_date": local_today}, synchronize_session=False)
            db.commit()
            if claimed != 1:
                stats["skipped_not_due"] += 1
                continue

            pending = pending_habits(db, user, local_today)
            if not pending:
                stats["skipped_nothing_pending"] += 1
                continue

            import services
            streaks = {}
            for p in pending:
                streaks[p["id"]] = services.calculate_habit_streak(p["id"], db, user_id=user.id).get("current_streak", 0)
            subject, text, html, headers = _compose(user, pending, streaks, base_url)
            if email_service.send_email(user.email, subject, text, html, headers=headers):
                stats["sent"] += 1
            else:
                stats["failed"] += 1
        stats.update(send_due_summaries(db, base_url))
        logger.info("Reminder run: %s", stats)
        return stats
    finally:
        if own_session:
            db.close()


def _compose_summary(user: User, ins: Dict, base_url: str):
    lw = ins["last_week"]
    prev = ins["weekly_trend"][1]
    name = (user.display_name or user.full_name or user.email.split("@")[0]).split(" ")[0]
    delta = lw["rate_pct"] - prev["rate_pct"] if prev["eligible"] else None
    delta_txt = "" if delta is None else (f" ({'+' if delta >= 0 else ''}{delta} pts vs the week before)")
    subject = f"Your week in habits: {lw['rate_pct']}%{delta_txt}"
    lines = insights.make_highlights(ins, for_summary=True)
    token = auth.create_purpose_token(user, UNSUBSCRIBE_SUMMARY_PURPOSE, days=365)
    unsubscribe_page = f"{base_url}/unsubscribe?token={token}"
    unsubscribe_api = f"{base_url}/api/reminders/unsubscribe?token={token}"
    headline = (f"Last week you completed {lw['completed']} of {lw['eligible']} planned check-ins "
                f"({lw['rate_pct']}%){delta_txt}" + (f" and logged {lw['hours']} focus hours." if lw["hours"] else "."))
    text = (f"Hi {name},\n\nHere is your week in habits.\n\n{headline}\n\n"
            + "\n".join(f"  - {l}" for l in lines) + f"\n\nOpen your dashboard: {base_url}/\n\n"
            f"Don't want this summary? Unsubscribe: {unsubscribe_page}\n")
    items = "".join(f"<li style='margin:6px 0'>{_esc(l)}</li>" for l in lines)
    html = email_service._wrap_html(
        "Your week in habits",
        f"<p>Hi {_esc(name)},</p><p style='font-size:16px'><strong>{_esc(headline)}</strong></p>"
        f"<ul style='padding-left:18px'>{items}</ul>" + email_service._button(f"{base_url}/", "Open my dashboard")
        + f"<p style='font-size:12px'><a href='{unsubscribe_page}' style='color:#94a3b8'>Unsubscribe from weekly summaries</a></p>")
    headers = {"List-Unsubscribe": f"<{unsubscribe_api}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
    return subject, text, html, headers


def send_due_summaries(db: Session, base_url: str) -> Dict[str, int]:
    """Monday-morning (local) recap of the previous week, once per week, only if there was something planned."""
    stats = {"summaries_sent": 0, "summaries_failed": 0}
    users = db.query(User).filter(
        User.weekly_summary_enabled == True, User.is_active == True, User.email_verified == True  # noqa: E712
    ).all()
    for user in users:
        tz_now = timeutil.now(user.timezone)
        local_today = tz_now.date()
        minutes_now = tz_now.hour * 60 + tz_now.minute
        if tz_now.weekday() != 0 or not (SUMMARY_START_MINUTES <= minutes_now < SUMMARY_START_MINUTES + SUMMARY_WINDOW_MINUTES):
            continue
        if user.last_summary_week == local_today:
            continue
        claimed = db.query(User).filter(
            User.id == user.id,
            or_(User.last_summary_week.is_(None), User.last_summary_week < local_today),
        ).update({"last_summary_week": local_today}, synchronize_session=False)
        db.commit()
        if claimed != 1:
            continue
        ins = insights.compute_for_user(db, user, local_today)
        if not ins["last_week"]["eligible"]:
            continue
        subject, text, html, headers = _compose_summary(user, ins, base_url)
        if email_service.send_email(user.email, subject, text, html, headers=headers):
            stats["summaries_sent"] += 1
        else:
            stats["summaries_failed"] += 1
    return stats
