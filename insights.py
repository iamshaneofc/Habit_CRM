"""
Habit insights: what is working, what is not, and how this week compares.

Everything is derived from the user's own logs with the same rules as the dashboard:
schedules (rest days), streak freezes and weekly targets are respected, and a habit is only
measured from the day it was created. The functions at the top are pure (no database) so they
can be tested with plain objects.
"""
import math
from collections import defaultdict
from datetime import date, timedelta
from typing import Dict, Iterable, List, Set, Tuple

from sqlalchemy.orm import Session

import schedule
from models import Habit, HabitLog, StreakFreeze, User

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
HISTORY_DAYS = 84          # 12 weeks of history for the day-of-week analysis
RANK_WINDOW_DAYS = 28      # strongest / weakest habit window
MIN_ELIGIBLE_FOR_RANKING = 7
MIN_ELIGIBLE_FOR_DAY_STATS = 4


def _daterange(start: date, end: date) -> Iterable[date]:
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


def effective_start(habit, window_start: date) -> date:
    """A habit is only measured from the day it was created."""
    created = getattr(habit, "activation_date", None)
    if created is None and getattr(habit, "created_at", None) is not None:
        created = habit.created_at.date()
    return max(window_start, created) if created else window_start


def day_results(habit, done: Set[date], frozen: Set[date], start: date, end: date) -> List[Tuple[date, bool]]:
    """(date, was_done) for every day that counts for a daily/weekdays habit in [start, end].
    Frozen and rest days are skipped unless the habit was done (a bonus completion counts)."""
    out = []
    s = effective_start(habit, start)
    for d in _daterange(s, end):
        is_done = d in done
        if d in frozen and not is_done:
            continue
        if is_done or schedule.is_scheduled(habit.schedule_type, habit.schedule_days, d):
            out.append((d, is_done))
    return out


def window_stats(habit, done: Set[date], frozen: Set[date], start: date, end: date) -> Tuple[int, int]:
    """(done, eligible) for one habit in [start, end]."""
    s = effective_start(habit, start)
    if s > end:
        return 0, 0
    if habit.schedule_type == schedule.SCHEDULE_WEEKLY_COUNT:
        total_done = total_need = 0
        monday = s - timedelta(days=s.weekday())
        while monday <= end:
            seg_start, seg_end = max(s, monday), min(end, monday + timedelta(days=6))
            days = (seg_end - seg_start).days + 1
            frozen_n = sum(1 for f in frozen if seg_start <= f <= seg_end)
            target = max(1, (habit.weekly_target or 1) - frozen_n)
            need = math.ceil(target * days / 7)
            got = sum(1 for d in done if seg_start <= d <= seg_end)
            total_need += need
            total_done += min(got, need)
            monday += timedelta(days=7)
        return total_done, total_need
    results = day_results(habit, done, frozen, start, end)
    return sum(1 for _, ok in results if ok), len(results)


def pct(done: int, eligible: int) -> int:
    return round(done / eligible * 100) if eligible else 0


def week_summary(habits, done_by_habit, frozen_by_habit, hours_by_date: Dict[date, int], monday: date, today: date) -> Dict:
    end = min(monday + timedelta(days=6), today)
    done = eligible = 0
    for h in habits:
        d, e = window_stats(h, done_by_habit.get(h.id, set()), frozen_by_habit.get(h.id, set()), monday, end)
        done += d
        eligible += e
    hours = sum(v for d, v in hours_by_date.items() if monday <= d <= end)
    return {"week_start": monday.isoformat(), "completed": done, "eligible": eligible,
            "rate_pct": pct(done, eligible), "hours": hours}


def build_insights(habits, done_by_habit: Dict[int, Set[date]], frozen_by_habit: Dict[int, Set[date]],
                   hours_by_date: Dict[date, int], streaks: Dict[int, Dict], today: date) -> Dict:
    this_monday = today - timedelta(days=today.weekday())
    history_start = today - timedelta(days=HISTORY_DAYS - 1)

    # ---- weekly trend (oldest -> newest, last 4 weeks incl. the current one)
    trend = [week_summary(habits, done_by_habit, frozen_by_habit, hours_by_date,
                          this_monday - timedelta(weeks=i), today) for i in (3, 2, 1, 0)]
    this_week, last_week = trend[3], trend[2]
    delta = this_week["rate_pct"] - last_week["rate_pct"] if last_week["eligible"] and this_week["eligible"] else None

    # ---- day of week (daily + weekday schedules only)
    per_day = defaultdict(lambda: [0, 0])  # weekday -> [done, eligible]
    for h in habits:
        if h.schedule_type == schedule.SCHEDULE_WEEKLY_COUNT:
            continue
        for d, ok in day_results(h, done_by_habit.get(h.id, set()), frozen_by_habit.get(h.id, set()), history_start, today):
            if d == today and not ok:
                continue  # today is not over yet
            per_day[d.weekday()][1] += 1
            per_day[d.weekday()][0] += int(ok)
    ranked_days = [(wd, pct(v[0], v[1]), v[0], v[1]) for wd, v in per_day.items() if v[1] >= MIN_ELIGIBLE_FOR_DAY_STATS]
    best_day = toughest_day = None
    if len(ranked_days) >= 2:
        top = max(ranked_days, key=lambda t: (t[1], t[2]))
        low = min(ranked_days, key=lambda t: (t[1], -t[3]))
        if top[1] != low[1]:
            best_day = {"weekday": top[0], "name": DAY_NAMES[top[0]], "rate_pct": top[1]}
            toughest_day = {"weekday": low[0], "name": DAY_NAMES[low[0]], "rate_pct": low[1]}

    # ---- strongest / weakest habit over the last 28 days
    rank_start = today - timedelta(days=RANK_WINDOW_DAYS - 1)
    scored = []
    for h in habits:
        d, e = window_stats(h, done_by_habit.get(h.id, set()), frozen_by_habit.get(h.id, set()), rank_start, today)
        if e >= MIN_ELIGIBLE_FOR_RANKING or (h.schedule_type == schedule.SCHEDULE_WEEKLY_COUNT and e >= 3):
            scored.append({"id": h.id, "name": h.name, "icon": h.icon or "🎯", "rate_pct": pct(d, e), "done": d, "eligible": e})
    strongest = max(scored, key=lambda x: (x["rate_pct"], x["done"])) if scored else None
    weakest = min(scored, key=lambda x: (x["rate_pct"], -x["eligible"])) if scored else None
    # Only call something "weakest" if there is a real spread between habits.
    if len(scored) < 2 or (strongest and weakest and strongest["rate_pct"] == weakest["rate_pct"]):
        weakest = None

    # ---- streaks at risk: a streak of 3+ that is not secured today
    at_risk = []
    for h in habits:
        info = streaks.get(h.id) or {}
        streak = info.get("current_streak", 0)
        if streak < 3:
            continue
        done = done_by_habit.get(h.id, set())
        if today in done or today in frozen_by_habit.get(h.id, set()):
            continue
        if h.schedule_type == schedule.SCHEDULE_WEEKLY_COUNT:
            monday = today - timedelta(days=today.weekday())
            if sum(1 for d in done if monday <= d <= today) >= (h.weekly_target or 1):
                continue
        elif not schedule.is_scheduled(h.schedule_type, h.schedule_days, today):
            continue
        at_risk.append({"id": h.id, "name": h.name, "icon": h.icon or "🎯", "streak": streak,
                        "unit": info.get("streak_unit", "day")})
    at_risk.sort(key=lambda x: -x["streak"])

    # ---- last 30 days totals
    since = today - timedelta(days=29)
    active_days = {d for ds in done_by_habit.values() for d in ds if since <= d <= today}
    completions = sum(1 for ds in done_by_habit.values() for d in ds if since <= d <= today)
    hours_30 = sum(v for d, v in hours_by_date.items() if since <= d <= today)

    result = {
        "generated_for": today.isoformat(),
        "has_data": any(done_by_habit.get(h.id) for h in habits),
        "this_week": this_week,
        "last_week": last_week,
        "delta_pct": delta,
        "weekly_trend": trend,
        "best_day": best_day,
        "toughest_day": toughest_day,
        "strongest_habit": strongest,
        "weakest_habit": weakest,
        "streaks_at_risk": at_risk[:3],
        "last_30_days": {"completions": completions, "hours": hours_30, "active_days": len(active_days)},
    }
    result["highlights"] = make_highlights(result)
    return result


def make_highlights(r: Dict, for_summary: bool = False) -> List[str]:
    """Plain-language takeaways. `for_summary` drops the this-week-so-far comparison (used in the Monday email)."""
    out = []
    lw = r["last_week"]
    if lw["eligible"] and not for_summary:
        line = f"Last week you completed {lw['completed']} of {lw['eligible']} planned check-ins ({lw['rate_pct']}%)."
        out.append(line)
    if r.get("delta_pct") is not None and not for_summary:
        if r["delta_pct"] >= 5:
            out.append(f"You're up {r['delta_pct']} points on last week so far - keep the momentum.")
        elif r["delta_pct"] <= -5:
            out.append(f"You're {abs(r['delta_pct'])} points behind last week so far - there's still time to catch up.")
        else:
            out.append("You're right in line with last week.")
    if r["best_day"]:
        out.append(f"{r['best_day']['name']} is your strongest day ({r['best_day']['rate_pct']}% completed).")
    if r["toughest_day"]:
        out.append(f"{r['toughest_day']['name']} is your toughest day ({r['toughest_day']['rate_pct']}%) - "
                   "try a lighter plan or a reminder for it.")
    if r["strongest_habit"]:
        s = r["strongest_habit"]
        out.append(f"\"{s['name']}\" is your most consistent habit ({s['rate_pct']}% over 4 weeks).")
    if r["weakest_habit"]:
        w = r["weakest_habit"]
        out.append(f"\"{w['name']}\" needs attention: {w['rate_pct']}% over the last 4 weeks.")
    for s in r["streaks_at_risk"][:2]:
        out.append(f"Keep your {s['streak']}-{s['unit']} streak on \"{s['name']}\" alive today.")
    if not out:
        out.append("Log a few days of habits and your personal insights will appear here.")
    return out[:6]


# ------------------------------------------------------------------ database loading
def compute_for_user(db: Session, user: User, today: date) -> Dict:
    habits = db.query(Habit).filter(Habit.user_id == user.id, Habit.is_active == True).order_by(Habit.display_order, Habit.id).all()  # noqa: E712
    if not habits:
        return build_insights([], {}, {}, {}, {}, today)
    ids = [h.id for h in habits]
    since = today - timedelta(days=HISTORY_DAYS + 7)

    done_by_habit: Dict[int, Set[date]] = {i: set() for i in ids}
    hours_by_date: Dict[date, int] = defaultdict(int)
    all_done: Dict[int, Set[date]] = {i: set() for i in ids}   # complete history for streaks
    for hid, d, value in db.query(HabitLog.habit_id, HabitLog.date, HabitLog.value).filter(
            HabitLog.habit_id.in_(ids), HabitLog.completed == True):  # noqa: E712
        all_done[hid].add(d)
        if d >= since:
            done_by_habit[hid].add(d)
            hours_by_date[d] += int(value or 0)
    frozen_by_habit: Dict[int, Set[date]] = {i: set() for i in ids}
    for hid, d in db.query(StreakFreeze.habit_id, StreakFreeze.date).filter(StreakFreeze.habit_id.in_(ids)):
        frozen_by_habit[hid].add(d)

    streaks = {h.id: schedule.calculate_streaks(all_done[h.id], today, h.schedule_type, h.schedule_days,
                                                h.weekly_target, frozen_by_habit[h.id]) for h in habits}
    return build_insights(habits, done_by_habit, frozen_by_habit, dict(hours_by_date), streaks, today)
