"""Step 12: insights engine, /api/insights, weekly summary email."""
import contextlib
import os
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["EMAIL_BACKEND"] = "memory"
os.environ["APP_BASE_URL"] = "https://habits.example.com"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import insights as ins
import schedule

TODAY = date(2026, 6, 10)  # Wednesday
assert TODAY.weekday() == 2


def H(id_, name="Habit", stype="daily", days=None, target=None, since=date(2026, 1, 1)):
    return SimpleNamespace(id=id_, name=name, icon="🎯", schedule_type=stype, schedule_days=days,
                           weekly_target=target, activation_date=since, created_at=None)


def span(start, end):
    d = start
    while d <= end:
        yield d
        d += timedelta(days=1)


# --------------------------------------------------------------- pure engine
def test_window_stats_daily_frozen_and_activation():
    h = H(1)
    done = {TODAY - timedelta(days=i) for i in range(0, 7)}
    assert ins.window_stats(h, done, set(), TODAY - timedelta(days=6), TODAY) == (7, 7)
    # a frozen, not-done day is excluded from the denominator
    done2 = done - {TODAY - timedelta(days=3)}
    assert ins.window_stats(h, done2, set(), TODAY - timedelta(days=6), TODAY) == (6, 7)
    assert ins.window_stats(h, done2, {TODAY - timedelta(days=3)}, TODAY - timedelta(days=6), TODAY) == (6, 6)
    # habit created 2 days ago is only measured over those 3 days
    young = H(2, since=TODAY - timedelta(days=2))
    assert ins.window_stats(young, {TODAY}, set(), TODAY - timedelta(days=27), TODAY) == (1, 3)
    # created in the future relative to the window -> nothing eligible
    assert ins.window_stats(H(3, since=TODAY + timedelta(days=1)), set(), set(), TODAY - timedelta(days=6), TODAY) == (0, 0)


def test_window_stats_weekdays_and_weekly_count():
    mwf = H(1, stype="weekdays", days="0,2,4")
    monday = TODAY - timedelta(days=2)
    done = {monday, TODAY}                         # Mon + Wed done, Tue/Thu.. are rest days
    assert ins.window_stats(mwf, done, set(), monday, TODAY) == (2, 2)
    # bonus completion on a rest day counts as eligible+done
    assert ins.window_stats(mwf, done | {monday + timedelta(days=1)}, set(), monday, TODAY) == (3, 3)

    wk = H(2, stype="weekly_count", target=3)
    full_week_start = TODAY - timedelta(days=2) - timedelta(days=7)  # previous Monday
    week_days = list(span(full_week_start, full_week_start + timedelta(days=6)))
    assert ins.window_stats(wk, set(week_days[:2]), set(), full_week_start, full_week_start + timedelta(days=6)) == (2, 3)
    assert ins.window_stats(wk, set(week_days[:5]), set(), full_week_start, full_week_start + timedelta(days=6)) == (3, 3)  # capped at target
    # a frozen day lowers the weekly requirement
    assert ins.window_stats(wk, set(week_days[:2]), {week_days[6]}, full_week_start, full_week_start + timedelta(days=6)) == (2, 2)


def _all_days(h, skip_weekdays=(), start=None):
    start = start or TODAY - timedelta(days=100)
    return {d for d in span(start, TODAY) if d.weekday() not in skip_weekdays}


def test_best_and_toughest_day():
    h = H(1)
    done = _all_days(h, skip_weekdays=(1,))        # never done on Tuesdays
    r = ins.build_insights([h], {1: done}, {1: set()}, {}, {1: {"current_streak": 2}}, TODAY)
    assert r["toughest_day"]["name"] == "Tuesday" and r["toughest_day"]["rate_pct"] == 0
    assert r["best_day"]["rate_pct"] == 100 and r["best_day"]["name"] != "Tuesday"
    assert any("Tuesday is your toughest day" in line for line in r["highlights"])


def test_no_day_ranking_when_everything_is_equal_or_sparse():
    h = H(1)
    r = ins.build_insights([h], {1: _all_days(h)}, {1: set()}, {}, {1: {"current_streak": 9}}, TODAY)
    assert r["best_day"] is None and r["toughest_day"] is None      # 100% everywhere: nothing to say
    young = H(2, since=TODAY - timedelta(days=2))
    r = ins.build_insights([young], {2: {TODAY}}, {2: set()}, {}, {}, TODAY)
    assert r["best_day"] is None and r["strongest_habit"] is None and r["weakest_habit"] is None


def test_strongest_and_weakest_habit():
    a, b = H(1, "Run"), H(2, "Read")
    done_a = {TODAY - timedelta(days=i) for i in range(28)}
    done_b = {TODAY - timedelta(days=i) for i in range(0, 28, 4)}   # 7 of 28 days
    r = ins.build_insights([a, b], {1: done_a, 2: done_b}, {1: set(), 2: set()}, {}, {}, TODAY)
    assert r["strongest_habit"]["name"] == "Run" and r["strongest_habit"]["rate_pct"] == 100
    assert r["weakest_habit"]["name"] == "Read" and r["weakest_habit"]["rate_pct"] == 25
    assert any('"Read" needs attention' in line for line in r["highlights"])
    # identical habits: no "weakest" shaming
    r = ins.build_insights([a, H(3, "Twin")], {1: done_a, 3: done_a}, {1: set(), 3: set()}, {}, {}, TODAY)
    assert r["weakest_habit"] is None


def test_streaks_at_risk():
    daily = H(1, "Daily")
    rest = H(2, "OnlyMon", stype="weekdays", days="0")          # today is Wednesday: not scheduled
    weekly = H(3, "Weekly", stype="weekly_count", target=1)
    streaks = {1: {"current_streak": 5}, 2: {"current_streak": 5}, 3: {"current_streak": 4, "streak_unit": "week"}}
    done = {1: {TODAY - timedelta(days=i) for i in range(1, 6)}, 2: set(), 3: {TODAY - timedelta(days=9)}}
    r = ins.build_insights([daily, rest, weekly], done, {1: set(), 2: set(), 3: set()}, {}, streaks, TODAY)
    names = [s["name"] for s in r["streaks_at_risk"]]
    assert "Daily" in names and "Weekly" in names and "OnlyMon" not in names
    # secured today / frozen today -> not at risk
    done[1].add(TODAY)
    r = ins.build_insights([daily], done, {1: set()}, {}, streaks, TODAY)
    assert r["streaks_at_risk"] == []
    r = ins.build_insights([daily], {1: done[1] - {TODAY}}, {1: {TODAY}}, {}, streaks, TODAY)
    assert r["streaks_at_risk"] == []


def test_weekly_trend_and_delta_and_hours():
    h = H(1)
    this_monday = TODAY - timedelta(days=TODAY.weekday())
    last_monday = this_monday - timedelta(days=7)
    done = set(span(last_monday, last_monday + timedelta(days=3))) | {this_monday, this_monday + timedelta(days=1), TODAY}
    hours = {d: 2 for d in done}
    r = ins.build_insights([h], {1: done}, {1: set()}, hours, {}, TODAY)
    assert [w["week_start"] for w in r["weekly_trend"]][-2:] == [last_monday.isoformat(), this_monday.isoformat()]
    assert r["last_week"]["completed"] == 4 and r["last_week"]["eligible"] == 7 and r["last_week"]["rate_pct"] == 57
    assert r["this_week"]["completed"] == 3 and r["this_week"]["eligible"] == 3 and r["this_week"]["rate_pct"] == 100
    assert r["delta_pct"] == 43
    assert r["last_week"]["hours"] == 8
    summary_lines = ins.make_highlights(r, for_summary=True)
    assert not any("so far" in l or "Last week you completed" in l for l in summary_lines)
    assert any("Last week you completed 4 of 7" in l for l in r["highlights"])


def test_empty_state():
    r = ins.build_insights([], {}, {}, {}, {}, TODAY)
    assert r["has_data"] is False and r["highlights"] and "Log a few days" in r["highlights"][0]


# --------------------------------------------------------------- API + email
from fastapi.testclient import TestClient
import database
import email_service
import reminders
import timeutil
from main import app
from models import Habit, HabitLog, User

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"


@contextlib.contextmanager
def frozen_utc(moment):
    original = timeutil.now

    def fake_now(tz_name=None):
        return moment.astimezone(ZoneInfo(timeutil.normalize_timezone(tz_name or timeutil.get_request_timezone())))
    timeutil.now = fake_now
    try:
        yield
    finally:
        timeutil.now = original


def _user(tz="Asia/Kolkata", verified=True, summary=True):
    email = f"ins_{uuid.uuid4().hex[:10]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": PW, "timezone": tz})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    db = database.SessionLocal()
    try:
        u = db.query(User).filter(User.email == email).first()
        u.email_verified = verified
        u.weekly_summary_enabled = summary
        db.commit()
        uid = u.id
    finally:
        db.close()
    return email, uid, {"Authorization": f"Bearer {r.json()['token']}"}


def _history(uid, last_week_days, since=date(2026, 5, 1)):
    """Deactivate default habits; create one habit created long ago with `last_week_days` done in the week of 1-7 June."""
    db = database.SessionLocal()
    try:
        db.query(Habit).filter(Habit.user_id == uid).update({"is_active": False})
        h = Habit(user_id=uid, name="Summary habit", category="General", is_active=True, daily_target=1,
                  activation_date=since, created_at=datetime(2026, 5, 1))
        db.add(h)
        db.commit()
        for off in range(last_week_days):
            db.add(HabitLog(user_id=uid, habit_id=h.id, date=date(2026, 6, 1) + timedelta(days=off), completed=True, value=2))
        db.commit()
        return h.id
    finally:
        db.close()


def _disable_summaries_for_others():
    db = database.SessionLocal()
    try:
        db.query(User).update({"weekly_summary_enabled": False, "reminders_enabled": False})
        db.commit()
    finally:
        db.close()


def test_insights_endpoint_auth_and_shape():
    client.cookies.clear()
    assert client.get("/api/insights").status_code == 401
    _, _, h = _user()
    r = client.get("/api/insights", headers=h)
    assert r.status_code == 200
    d = r.json()
    for key in ("this_week", "last_week", "weekly_trend", "highlights", "streaks_at_risk", "last_30_days", "has_data"):
        assert key in d, key
    assert len(d["weekly_trend"]) == 4 and d["highlights"]
    assert d["generated_for"] == timeutil.today("Asia/Kolkata").isoformat()


def test_insights_are_scoped_to_the_user():
    _, uid1, h1 = _user()
    _, uid2, h2 = _user()
    db = database.SessionLocal()
    try:
        db.query(Habit).filter(Habit.user_id == uid2).update({"is_active": False})
        db.commit()
    finally:
        db.close()
    other = client.get("/api/insights", headers=h2).json()
    assert other["has_data"] is False and other["last_30_days"]["completions"] == 0
    assert client.get("/api/insights", headers=h1).json()["last_30_days"]["completions"] >= 0


def test_weekly_summary_sent_monday_morning_once():
    _disable_summaries_for_others()
    email, uid, _ = _user()
    _history(uid, last_week_days=5)
    monday_0830_ist = datetime(2026, 6, 8, 3, 0, tzinfo=timezone.utc)   # 08:30 in Asia/Kolkata
    assert monday_0830_ist.astimezone(ZoneInfo("Asia/Kolkata")).weekday() == 0
    email_service.OUTBOX.clear()

    with frozen_utc(monday_0830_ist - timedelta(hours=2)):               # 06:30: too early
        reminders.send_due_reminders()
    assert [m for m in email_service.OUTBOX if m["to"] == email and "week in habits" in m["subject"]] == []

    with frozen_utc(monday_0830_ist):
        stats = reminders.send_due_reminders()
        mails = [m for m in email_service.OUTBOX if m["to"] == email and "week in habits" in m["subject"]]
        assert len(mails) == 1 and stats["summaries_sent"] >= 1
        m = mails[0]
        assert "71%" in m["subject"]                                      # 5 of 7 days
        assert "5 of 7 planned check-ins" in m["text"] and "/unsubscribe?token=" in m["text"]
        assert m["headers"]["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
        reminders.send_due_reminders()                                    # same morning again
        assert len([x for x in email_service.OUTBOX if x["to"] == email and "week in habits" in x["subject"]]) == 1

    with frozen_utc(datetime(2026, 6, 9, 3, 0, tzinfo=timezone.utc)):    # Tuesday
        reminders.send_due_reminders()
    assert len([x for x in email_service.OUTBOX if x["to"] == email and "week in habits" in x["subject"]]) == 1


def test_summary_skipped_for_unverified_disabled_or_empty_week():
    _disable_summaries_for_others()
    unverified, uid1, _ = _user(verified=False)
    _history(uid1, 5)
    disabled, uid2, _ = _user(summary=False)
    _history(uid2, 5)
    quiet, uid3, _ = _user()
    _history(uid3, 0, since=date(2026, 6, 8))                            # habit created after the summarised week
    email_service.OUTBOX.clear()
    with frozen_utc(datetime(2026, 6, 8, 3, 0, tzinfo=timezone.utc)):
        reminders.send_due_reminders()
    for addr in (unverified, disabled, quiet):
        assert not [m for m in email_service.OUTBOX if m["to"] == addr and "week in habits" in m["subject"]], addr


def test_summary_and_reminder_unsubscribe_tokens_are_independent():
    import re
    _disable_summaries_for_others()
    email, uid, _ = _user()
    _history(uid, 5)
    db = database.SessionLocal()
    try:
        db.query(User).filter(User.id == uid).update({"reminders_enabled": True})
        db.commit()
    finally:
        db.close()
    email_service.OUTBOX.clear()
    with frozen_utc(datetime(2026, 6, 8, 3, 0, tzinfo=timezone.utc)):
        reminders.send_due_reminders()
    token = re.search(r"/unsubscribe\?token=([\w.\-]+)", [m for m in email_service.OUTBOX if m["to"] == email and "week in habits" in m["subject"]][0]["text"]).group(1)
    r = client.post("/api/reminders/unsubscribe", json={"token": token})
    assert r.status_code == 200 and "weekly summary" in r.json()["message"]
    db = database.SessionLocal()
    try:
        u = db.query(User).filter(User.id == uid).first()
        assert u.weekly_summary_enabled is False and u.reminders_enabled is True   # reminders untouched
    finally:
        db.close()


def test_settings_toggle_requires_verified_email():
    _, uid, h = _user(verified=False, summary=False)
    assert client.put("/api/settings", json={"weekly_summary_enabled": True}, headers=h).status_code == 403
    db = database.SessionLocal()
    try:
        db.query(User).filter(User.id == uid).update({"email_verified": True})
        db.commit()
    finally:
        db.close()
    ok = client.put("/api/settings", json={"weekly_summary_enabled": True}, headers=h)
    assert ok.status_code == 200
    assert client.get("/api/settings", headers=h).json()["settings"]["weekly_summary_enabled"] is True


def test_ui_hooks_present():
    root = os.path.join(os.path.dirname(__file__), "..")
    html = open(os.path.join(root, "templates", "index.html"), encoding="utf-8").read()
    for needle in ('id="menu-insights"', 'id="insights-modal"', 'id="insights-body"', 'id="settings-summary-toggle"'):
        assert needle in html, needle
    js = open(os.path.join(root, "static", "js", "app.js"), encoding="utf-8").read()
    assert "openInsightsModal" in js and "renderInsights" in js and "weekly_summary_enabled" in js


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 12 tests passed")
