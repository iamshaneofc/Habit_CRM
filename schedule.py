"""
Habit schedules and streak maths (pure functions, no database access).

Schedule types
  daily         every day counts (default; identical to the original behaviour)
  weekdays      only the chosen weekdays count (Mon=0 .. Sun=6); other days are "rest days"
  weekly_count  hit the habit N times per Monday-Sunday week, on any days

Streak rules
  * A completed day always counts (even on a rest day - a bonus never hurts).
  * Rest days and frozen days ("streak freezes") are neutral: they neither extend nor break a streak.
  * A scheduled day that was missed breaks the streak - except today, which is still pending.
  * weekly_count habits are measured in weeks: consecutive weeks that met the target. A frozen day
    lowers that week's requirement by one (never below 1). The current week is pending until met.
"""
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional, Set

SCHEDULE_DAILY = "daily"
SCHEDULE_WEEKDAYS = "weekdays"
SCHEDULE_WEEKLY_COUNT = "weekly_count"
SCHEDULE_TYPES = (SCHEDULE_DAILY, SCHEDULE_WEEKDAYS, SCHEDULE_WEEKLY_COUNT)

MAX_FREEZES_PER_MONTH = 2
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def parse_days(value: Optional[str]) -> List[int]:
    """'0,2,4' -> [0, 2, 4]; ignores junk and duplicates."""
    if not value:
        return []
    days = set()
    for part in str(value).split(","):
        part = part.strip()
        if part.isdigit() and 0 <= int(part) <= 6:
            days.add(int(part))
    return sorted(days)


def format_days(days: Iterable[int]) -> str:
    return ",".join(str(d) for d in sorted(set(days)))


def normalize_schedule(schedule_type: Optional[str], days: Optional[Iterable[int]] = None,
                       weekly_target: Optional[int] = None):
    """Validates and canonicalises schedule input. Returns (type, days_csv_or_None, weekly_target_or_None)."""
    stype = (schedule_type or SCHEDULE_DAILY).strip().lower()
    if stype not in SCHEDULE_TYPES:
        raise ValueError(f"schedule_type must be one of: {', '.join(SCHEDULE_TYPES)}")
    if stype == SCHEDULE_WEEKDAYS:
        clean = sorted({int(d) for d in (days or []) if str(d).strip().lstrip('-').isdigit() and 0 <= int(d) <= 6})
        if not clean:
            raise ValueError("Choose at least one weekday for this schedule.")
        return stype, format_days(clean), None
    if stype == SCHEDULE_WEEKLY_COUNT:
        try:
            target = int(weekly_target)
        except (TypeError, ValueError):
            raise ValueError("Choose how many times per week (1-7).")
        if not 1 <= target <= 7:
            raise ValueError("Times per week must be between 1 and 7.")
        return stype, None, target
    return SCHEDULE_DAILY, None, None


def describe(schedule_type: Optional[str], days_csv: Optional[str], weekly_target: Optional[int]) -> str:
    stype = schedule_type or SCHEDULE_DAILY
    if stype == SCHEDULE_WEEKDAYS:
        days = parse_days(days_csv)
        if days == [0, 1, 2, 3, 4]:
            return "Weekdays"
        if days == [5, 6]:
            return "Weekends"
        return ", ".join(DAY_NAMES[d] for d in days) or "Daily"
    if stype == SCHEDULE_WEEKLY_COUNT:
        return f"{weekly_target or 1}x per week"
    return "Daily"


def is_scheduled(schedule_type: Optional[str], days_csv: Optional[str], d: date) -> bool:
    """Whether `d` is a day the habit is expected on (weekly_count habits can be done any day)."""
    if (schedule_type or SCHEDULE_DAILY) == SCHEDULE_WEEKDAYS:
        return d.weekday() in parse_days(days_csv)
    return True


def week_target(schedule_type: Optional[str], days_csv: Optional[str], weekly_target: Optional[int],
                frozen_in_week: int = 0) -> int:
    """How many completions a Monday-Sunday week asks for."""
    stype = schedule_type or SCHEDULE_DAILY
    if stype == SCHEDULE_WEEKDAYS:
        return max(1, len(parse_days(days_csv)) - frozen_in_week) if parse_days(days_csv) else 7
    if stype == SCHEDULE_WEEKLY_COUNT:
        return max(1, (weekly_target or 1) - frozen_in_week)
    return max(1, 7 - frozen_in_week)


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


# ------------------------------------------------------------------ streaks
def _day_streaks(completed: Set[date], frozen: Set[date], today: date, stype: str, days_csv: Optional[str]) -> Dict[str, int]:
    day_set = set(parse_days(days_csv)) if stype == SCHEDULE_WEEKDAYS else None

    def scheduled(d: date) -> bool:
        return True if day_set is None else d.weekday() in day_set

    earliest = min(completed)
    # current streak: walk back from today
    current = 0
    d = today
    while d >= earliest:
        if d in completed:
            current += 1
        elif d in frozen or not scheduled(d) or d == today:
            pass  # neutral (rest day, frozen day, or today still pending)
        else:
            break
        d -= timedelta(days=1)

    # longest streak: walk forward
    longest = run = 0
    d = earliest
    end = max(today, max(completed))
    while d <= end:
        if d in completed:
            run += 1
            longest = max(longest, run)
        elif d in frozen or not scheduled(d):
            pass
        elif d == today:
            pass
        else:
            run = 0
        d += timedelta(days=1)
    return {"current_streak": current, "longest_streak": longest}


def _week_streaks(completed: Set[date], frozen: Set[date], today: date, target: int) -> Dict[str, int]:
    per_week: Dict[date, int] = {}
    for d in completed:
        per_week[_monday(d)] = per_week.get(_monday(d), 0) + 1
    frozen_per_week: Dict[date, int] = {}
    for d in frozen:
        frozen_per_week[_monday(d)] = frozen_per_week.get(_monday(d), 0) + 1

    def met(week: date) -> bool:
        need = max(1, target - frozen_per_week.get(week, 0))
        return per_week.get(week, 0) >= need

    this_week = _monday(today)
    earliest_week = min(per_week)
    current = 0
    week = this_week
    while week >= earliest_week:
        if met(week):
            current += 1
        elif week != this_week:
            break
        week -= timedelta(days=7)

    longest = run = 0
    week = earliest_week
    while week <= max(this_week, max(per_week)):
        if met(week):
            run += 1
            longest = max(longest, run)
        elif week != this_week:
            run = 0
        week += timedelta(days=7)
    return {"current_streak": current, "longest_streak": longest}


def calculate_streaks(completed: Set[date], today: date, schedule_type: Optional[str] = None,
                      days_csv: Optional[str] = None, weekly_target: Optional[int] = None,
                      frozen: Optional[Set[date]] = None) -> Dict[str, object]:
    """Current/longest streak for any schedule. `streak_unit` is "day" or "week"."""
    stype = schedule_type or SCHEDULE_DAILY
    frozen = frozen or set()
    unit = "week" if stype == SCHEDULE_WEEKLY_COUNT else "day"
    if not completed:
        return {"current_streak": 0, "longest_streak": 0, "total_completed": 0, "streak_unit": unit}
    if stype == SCHEDULE_WEEKLY_COUNT:
        result = _week_streaks(completed, frozen, today, weekly_target or 1)
    else:
        result = _day_streaks(completed, frozen, today, stype, days_csv)
    result.update({"total_completed": len(completed), "streak_unit": unit})
    return result
