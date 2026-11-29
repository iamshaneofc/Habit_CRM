"""Step 7: per-user timezones."""
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone

os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["EMAIL_BACKEND"] = "memory"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
import database
import timeutil
from main import app
from models import User

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"

EARLY = "Pacific/Kiritimati"   # UTC+14: always the furthest ahead
LATE = "Pacific/Pago_Pago"     # UTC-11: always the furthest behind


def _register(tz=None):
    body = {"email": f"tz_{uuid.uuid4().hex[:10]}@example.com", "password": PW}
    if tz is not None:
        body["timezone"] = tz
    r = client.post("/api/auth/register", json=body)
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return body["email"], {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["user"]


def test_timeutil_basics():
    assert timeutil.is_valid_timezone("Asia/Kolkata")
    assert not timeutil.is_valid_timezone("Mars/Olympus")
    assert not timeutil.is_valid_timezone("")
    assert not timeutil.is_valid_timezone("x" * 80)
    assert timeutil.normalize_timezone("Nope/Nope") == "UTC"
    assert timeutil.normalize_timezone(None) == "UTC"
    utc_today = datetime.now(timezone.utc).date()
    assert timeutil.today("UTC") == utc_today
    # +14h and -11h are 25h apart, so the calendar dates always differ
    assert timeutil.today(EARLY) > timeutil.today(LATE)
    assert "Asia/Kolkata" in timeutil.common_timezones()


def test_request_timezone_is_isolated_per_context():
    import contextvars
    def in_ctx():
        timeutil.set_request_timezone(EARLY)
        return timeutil.today()
    assert contextvars.copy_context().run(in_ctx) == timeutil.today(EARLY)
    assert timeutil.get_request_timezone() == "UTC"  # did not leak out of the copied context


def test_register_stores_browser_timezone_and_ignores_garbage():
    _, _, user = _register(EARLY)
    assert user["timezone"] == EARLY
    _, _, user = _register("Not/AZone")
    assert user["timezone"] == "UTC"
    _, _, user = _register()
    assert user["timezone"] == "UTC"


def test_settings_validates_timezone():
    _, h, _ = _register()
    bad = client.put("/api/settings", json={"timezone": "Mars/Olympus"}, headers=h)
    assert bad.status_code == 422
    ok = client.put("/api/settings", json={"timezone": "Asia/Kolkata"}, headers=h)
    assert ok.status_code == 200 and ok.json()["settings"]["timezone"] == "Asia/Kolkata"
    assert client.get("/api/auth/me", headers=h).json()["user"]["timezone"] == "Asia/Kolkata"


def _make_habit(h):
    r = client.post("/api/habits", json={"name": f"TZ habit {uuid.uuid4().hex[:4]}", "daily_target": 1}, headers=h)
    assert r.status_code in (200, 201), r.text
    body = r.json()
    return (body.get("habit") or body)["id"]


def test_future_date_check_uses_the_users_timezone():
    _, h_early, _ = _register(EARLY)
    _, h_late, _ = _register(LATE)
    hid_early = _make_habit(h_early)
    hid_late = _make_habit(h_late)

    early_today = timeutil.today(EARLY)
    late_today = timeutil.today(LATE)
    assert early_today > late_today

    # The Kiritimati user may complete their own "today" ...
    ok = client.post("/api/habits/toggle", json={"habit_id": hid_early, "date": early_today.isoformat()}, headers=h_early)
    assert ok.status_code == 200, ok.text
    # ... but for the Pago Pago user that same calendar date is still in the future.
    blocked = client.post("/api/habits/toggle", json={"habit_id": hid_late, "date": early_today.isoformat()}, headers=h_late)
    assert blocked.status_code == 400, blocked.text
    # and their own today is fine
    ok2 = client.post("/api/habits/toggle", json={"habit_id": hid_late, "date": late_today.isoformat()}, headers=h_late)
    assert ok2.status_code == 200, ok2.text


def test_dashboard_marks_users_own_today():
    _, h_early, _ = _register(EARLY)
    page = client.get("/", headers=h_early)
    assert page.status_code == 200
    assert f'window.USER_TZ = "{EARLY}"' in page.text


def test_changing_timezone_changes_effective_today():
    _, h, _ = _register(LATE)
    hid = _make_habit(h)
    early_today = timeutil.today(EARLY).isoformat()
    assert client.post("/api/habits/toggle", json={"habit_id": hid, "date": early_today}, headers=h).status_code == 400
    assert client.put("/api/settings", json={"timezone": EARLY}, headers=h).status_code == 200
    assert client.post("/api/habits/toggle", json={"habit_id": hid, "date": early_today}, headers=h).status_code == 200


def test_unauthenticated_requests_default_to_utc():
    client.cookies.clear()
    assert client.get("/health/live").status_code == 200
    assert timeutil.get_request_timezone() == "UTC"


def test_ui_has_timezone_controls():
    html = open(os.path.join(os.path.dirname(__file__), "..", "templates", "index.html"), encoding="utf-8").read()
    assert 'id="settings-timezone"' in html and "settings-timezone-list" in html
    js = open(os.path.join(os.path.dirname(__file__), "..", "static", "js", "app.js"), encoding="utf-8").read()
    assert "autoDetectTimezone" in js and "tzAutoDetected" in js
    reg = open(os.path.join(os.path.dirname(__file__), "..", "templates", "register.html"), encoding="utf-8").read()
    assert "resolvedOptions().timeZone" in reg


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 7 tests passed")
