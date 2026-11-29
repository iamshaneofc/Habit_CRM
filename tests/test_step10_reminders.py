"""Step 10: email reminders (settings, scheduling logic, unsubscribe, cron trigger)."""
import contextlib
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["EMAIL_BACKEND"] = "memory"
os.environ["APP_BASE_URL"] = "https://habits.example.com"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
import auth
import database
import email_service
import reminders
import timeutil
from main import app
from models import Habit, HabitLog, StreakFreeze, User

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"

# a Wednesday: 2026-06-10 14:00 UTC == 19:30 in Asia/Kolkata
BASE_UTC = datetime(2026, 6, 10, 14, 0, tzinfo=timezone.utc)
assert BASE_UTC.weekday() == 2


@contextlib.contextmanager
def frozen_utc(moment):
    """Pretend the current instant is `moment` (aware UTC) for everything that uses timeutil."""
    original = timeutil.now

    def fake_now(tz_name=None):
        return moment.astimezone(ZoneInfo(timeutil.normalize_timezone(tz_name or timeutil.get_request_timezone())))
    timeutil.now = fake_now
    try:
        yield
    finally:
        timeutil.now = original


def _disable_everyone():
    db = database.SessionLocal()
    try:
        db.query(User).update({"reminders_enabled": False})
        db.commit()
    finally:
        db.close()


def _user(verified=True, tz="Asia/Kolkata", enabled=True, time="20:00"):
    email = f"rem_{uuid.uuid4().hex[:10]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": PW, "timezone": tz})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    db = database.SessionLocal()
    try:
        u = db.query(User).filter(User.email == email).first()
        u.email_verified = verified
        u.reminders_enabled = enabled
        u.reminder_time = time
        db.commit()
        uid = u.id
    finally:
        db.close()
    return email, uid, {"Authorization": f"Bearer {r.json()['token']}"}


def _mails_for(email):
    return [m for m in email_service.OUTBOX if m["to"] == email]


def test_settings_require_verified_email_and_validate_time():
    _disable_everyone()
    email, uid, h = _user(verified=False, enabled=False)
    r = client.put("/api/settings", json={"reminders_enabled": True}, headers=h)
    assert r.status_code == 403
    db = database.SessionLocal()
    try:
        db.query(User).filter(User.id == uid).update({"email_verified": True})
        db.commit()
    finally:
        db.close()
    assert client.put("/api/settings", json={"reminder_time": "25:99"}, headers=h).status_code == 422
    assert client.put("/api/settings", json={"reminder_time": "7:30"}, headers=h).status_code == 422
    ok = client.put("/api/settings", json={"reminders_enabled": True, "reminder_time": "07:30"}, headers=h)
    assert ok.status_code == 200
    s = client.get("/api/settings", headers=h).json()["settings"]
    assert s["reminders_enabled"] is True and s["reminder_time"] == "07:30" and s["email_verified"] is True


def test_reminder_sent_once_per_day_inside_window():
    _disable_everyone()
    email, uid, _ = _user()
    email_service.OUTBOX.clear()

    with frozen_utc(BASE_UTC):                       # 19:30 IST, before 20:00
        stats = reminders.send_due_reminders()
        assert _mails_for(email) == [] and stats["checked"] >= 1

    with frozen_utc(BASE_UTC + timedelta(minutes=45)):   # 20:15 IST
        reminders.send_due_reminders()
        mails = _mails_for(email)
        assert len(mails) == 1, mails
        m = mails[0]
        assert "left today" in m["subject"]
        assert "/unsubscribe?token=" in m["text"]
        assert m["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
        assert "/api/reminders/unsubscribe?token=" in m["headers"]["List-Unsubscribe"]
        reminders.send_due_reminders()                    # same day again: nothing new
        assert len(_mails_for(email)) == 1

    with frozen_utc(BASE_UTC + timedelta(days=1, minutes=45)):   # next evening
        reminders.send_due_reminders()
        assert len(_mails_for(email)) == 2

    email_service.OUTBOX.clear()
    with frozen_utc(BASE_UTC + timedelta(days=2, hours=5)):      # 01:30 IST next day: outside the 3h window... too early
        reminders.send_due_reminders()
        assert _mails_for(email) == []
    with frozen_utc(BASE_UTC + timedelta(days=2, hours=3, minutes=45)):  # 23:15 IST, > 3h after 20:00
        reminders.send_due_reminders()
        assert _mails_for(email) == []


def test_respects_each_users_timezone():
    _disable_everyone()
    ist_email, _, _ = _user(tz="Asia/Kolkata")
    ny_email, _, _ = _user(tz="America/New_York")
    email_service.OUTBOX.clear()
    with frozen_utc(BASE_UTC + timedelta(minutes=45)):   # 20:15 IST == 10:15 New York
        reminders.send_due_reminders()
    assert len(_mails_for(ist_email)) == 1 and _mails_for(ny_email) == []


def test_not_sent_when_disabled_unverified_or_nothing_pending():
    _disable_everyone()
    off, _, _ = _user(enabled=False)
    unverified, _, _ = _user(verified=False)
    done_email, done_uid, _ = _user()
    db = database.SessionLocal()
    try:
        today_ist = timeutil.today("Asia/Kolkata")
        # at the frozen instant the user's local date is 2026-06-10
        local = date(2026, 6, 10)
        for hb in db.query(Habit).filter(Habit.user_id == done_uid).all():
            db.add(HabitLog(user_id=done_uid, habit_id=hb.id, date=local, completed=True, value=1))
        db.commit()
    finally:
        db.close()
    email_service.OUTBOX.clear()
    with frozen_utc(BASE_UTC + timedelta(minutes=45)):
        stats = reminders.send_due_reminders()
    assert _mails_for(off) == [] and _mails_for(unverified) == [] and _mails_for(done_email) == []
    assert stats["skipped_nothing_pending"] >= 1


def test_pending_respects_schedule_freeze_and_weekly_target():
    _disable_everyone()
    _, uid, h = _user()
    local = date(2026, 6, 10)  # Wednesday
    db = database.SessionLocal()
    try:
        db.query(Habit).filter(Habit.user_id == uid).update({"is_active": False})
        db.commit()
    finally:
        db.close()

    def make(**kw):
        r = client.post("/api/habits", json={"name": f"H{uuid.uuid4().hex[:4]}", "daily_target": 1, **kw}, headers=h)
        assert r.status_code == 200, r.text
        return r.json()["habit"]["id"]

    daily = make()
    mon_only = make(schedule_type="weekdays", schedule_days=[0])          # not today (Wed)
    wed_only = make(schedule_type="weekdays", schedule_days=[2])          # today
    frozen = make()
    weekly_met = make(schedule_type="weekly_count", weekly_target=2)
    weekly_open = make(schedule_type="weekly_count", weekly_target=3)
    db = database.SessionLocal()
    try:
        db.add(StreakFreeze(user_id=uid, habit_id=frozen, date=local))
        for d in (date(2026, 6, 8), date(2026, 6, 9)):   # Mon + Tue
            db.add(HabitLog(user_id=uid, habit_id=weekly_met, date=d, completed=True, value=1))
        db.commit()
        user = db.query(User).filter(User.id == uid).first()
        names = {p["id"] for p in reminders.pending_habits(db, user, local)}
    finally:
        db.close()
    assert names == {daily, wed_only, weekly_open}, names


def test_email_failure_is_counted_not_raised():
    _disable_everyone()
    email, _, _ = _user()
    os.environ["EMAIL_BACKEND"] = "smtp"
    os.environ["SMTP_HOST"] = "127.0.0.1"
    os.environ["SMTP_PORT"] = "1"
    try:
        with frozen_utc(BASE_UTC + timedelta(minutes=45)):
            stats = reminders.send_due_reminders()
        assert stats["failed"] >= 1
    finally:
        os.environ["EMAIL_BACKEND"] = "memory"


def _token_from(mail):
    import re
    return re.search(r"/unsubscribe\?token=([\w.\-]+)", mail["text"]).group(1)


def test_unsubscribe_flow_and_token_isolation():
    _disable_everyone()
    email, uid, h = _user()
    email_service.OUTBOX.clear()
    with frozen_utc(BASE_UTC + timedelta(minutes=45)):
        reminders.send_due_reminders()
    token = _token_from(_mails_for(email)[0])

    assert client.get("/unsubscribe").status_code == 200
    # an unsubscribe token is NOT a session
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    # a session token is NOT an unsubscribe token
    session_token = h["Authorization"].split()[1]
    assert client.post("/api/reminders/unsubscribe", json={"token": session_token}).status_code == 400
    assert client.post("/api/reminders/unsubscribe", json={"token": "garbage"}).status_code == 400

    r = client.post("/api/reminders/unsubscribe", json={"token": token})
    assert r.status_code == 200
    db = database.SessionLocal()
    try:
        assert db.query(User).filter(User.id == uid).first().reminders_enabled is False
        db.query(User).filter(User.id == uid).update({"reminders_enabled": True})
        db.commit()
    finally:
        db.close()
    # RFC 8058 one-click: token in the query string, form body
    r = client.post(f"/api/reminders/unsubscribe?token={token}", data={"List-Unsubscribe": "One-Click"})
    assert r.status_code == 200
    db = database.SessionLocal()
    try:
        assert db.query(User).filter(User.id == uid).first().reminders_enabled is False
    finally:
        db.close()


def test_cron_endpoint_protection():
    os.environ.pop("CRON_SECRET", None)
    assert client.post("/api/internal/send-reminders").status_code == 404   # disabled when no secret
    os.environ["CRON_SECRET"] = "s3cret-value-for-tests"
    try:
        assert client.post("/api/internal/send-reminders").status_code == 403
        assert client.post("/api/internal/send-reminders", headers={"X-Cron-Secret": "wrong"}).status_code == 403
        ok = client.post("/api/internal/send-reminders", headers={"X-Cron-Secret": "s3cret-value-for-tests"})
        assert ok.status_code == 200 and "stats" in ok.json()
    finally:
        os.environ.pop("CRON_SECRET", None)


def test_ui_and_scheduler_files_present():
    root = os.path.join(os.path.dirname(__file__), "..")
    html = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
    assert 'id="settings-reminders-toggle"' in html and 'id="settings-reminder-time"' in html
    assert os.path.exists(os.path.join(root, "scripts", "send_reminders.py"))
    wf = open(os.path.join(root, ".github", "workflows", "reminders.yml"), encoding="utf-8").read()
    assert "X-Cron-Secret" in wf and "*/15" in wf


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 10 tests passed")
