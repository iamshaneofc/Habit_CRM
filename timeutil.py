"""
Per-user timezone support.

The application stores plain calendar dates (a habit is done "on 2026-11-29"), so "today"
has to be computed in the user's own timezone, not the server's. The authenticated user's
timezone is bound to a ContextVar at the start of each request (see auth.get_current_user_optional);
all date logic calls `today()` instead of `date.today()`.
"""
from contextvars import ContextVar
from datetime import date, datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

DEFAULT_TIMEZONE = "UTC"

_request_timezone: ContextVar[str] = ContextVar("request_timezone", default=DEFAULT_TIMEZONE)
_ZONE_CACHE = {}


def is_valid_timezone(name: Optional[str]) -> bool:
    if not name or len(name) > 50:
        return False
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError, OSError):
        return False


def normalize_timezone(name: Optional[str]) -> str:
    """Returns `name` if it is a valid IANA zone, otherwise UTC."""
    name = (name or "").strip()
    return name if is_valid_timezone(name) else DEFAULT_TIMEZONE


def _zone(name: str) -> ZoneInfo:
    zone = _ZONE_CACHE.get(name)
    if zone is None:
        zone = _ZONE_CACHE[name] = ZoneInfo(normalize_timezone(name))
    return zone


def set_request_timezone(name: Optional[str]) -> None:
    _request_timezone.set(normalize_timezone(name))


def get_request_timezone() -> str:
    return _request_timezone.get()


def now(tz_name: Optional[str] = None) -> datetime:
    """Current time as an aware datetime in the given (or current request's) timezone."""
    return datetime.now(timezone.utc).astimezone(_zone(tz_name or get_request_timezone()))


def today(tz_name: Optional[str] = None) -> date:
    """Today's calendar date in the given (or current request's) timezone."""
    return now(tz_name).date()


def common_timezones() -> list:
    """Sorted list of IANA zone names suitable for a picker."""
    return sorted(z for z in available_timezones() if "/" in z and not z.startswith(("Etc/", "SystemV/", "US/")))
