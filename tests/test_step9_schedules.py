"""Step 9: flexible schedules (weekdays / N-per-week) and streak freezes."""
import json
import os
import sys
import uuid
from datetime import date, timedelta

os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["EMAIL_BACKEND"] = "memory"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import schedule as sch

WED = date(2026, 11, 25)
assert WED.weekday() == 2


def d(offset):
    return WED + timedelta(days=offset)


# --------------------------------------------------------------- pure engine
def test_parse_normalize_describe():
    assert sch.parse_days("0, 2,4,9,x,2") == [0, 2, 4]
    assert sch.parse_days(None) == []
    assert sch.normalize_schedule(None) == ("daily", None, None)
    assert sch.normalize_schedule("weekdays", [4, 0, 0, 2]) == ("weekdays", "0,2,4", None)
    assert sch.normalize_schedule("weekly_count", None, 3) == ("weekly_count", None, 3)
    for bad in (("weekdays", [], None), ("weekdays", [9], None), ("weekly_count", None, 0),
                ("weekly_count", None, 8), ("weekly_count", None, None), ("monthly", None, None)):
        try:
            sch.normalize_schedule(*bad)
            assert False, f"should reject {bad}"
        except ValueError:
            pass
    assert sch.describe("daily", None, None) == "Daily"
    assert sch.describe("weekdays", "0,1,2,3,4", None) == "Weekdays"
    assert sch.describe("weekdays", "5,6", None) == "Weekends"
    assert sch.describe("weekdays", "0,2,4", None) == "Mon, Wed, Fri"
    assert sch.describe("weekly_count", None, 3) == "3x per week"
    assert sch.week_target("daily", None, None) == 7
    assert sch.week_target("weekdays", "0,2,4", None) == 3
    assert sch.week_target("weekdays", "0,2,4", None, frozen_in_week=1) == 2
    assert sch.week_target("weekly_count", None, 3, frozen_in_week=5) == 1


def test_daily_streak_matches_original_behaviour():
    r = sch.calculate_streaks({d(-2), d(-1), d(0)}, WED)
    assert (r["current_streak"], r["longest_streak"], r["total_completed"], r["streak_unit"]) == (3, 3, 3, "day")
    # today still pending: streak is kept alive by yesterday
    assert sch.calculate_streaks({d(-3), d(-2), d(-1)}, WED)["current_streak"] == 3
    # a missed day breaks it
    r = sch.calculate_streaks({d(-3), d(0)}, WED)
    assert r["current_streak"] == 1 and r["longest_streak"] == 1
    # nothing since before yesterday -> 0 current, history preserved in longest
    r = sch.calculate_streaks({d(-10), d(-9), d(-8)}, WED)
    assert r["current_streak"] == 0 and r["longest_streak"] == 3
    assert sch.calculate_streaks(set(), WED) == {"current_streak": 0, "longest_streak": 0, "total_completed": 0, "streak_unit": "day"}


def test_freeze_is_neutral():
    done = {d(-2), d(0)}
    assert sch.calculate_streaks(done, WED)["current_streak"] == 1
    r = sch.calculate_streaks(done, WED, frozen={d(-1)})
    assert r["current_streak"] == 2 and r["longest_streak"] == 2
    # freezing does not create credit by itself
    assert sch.calculate_streaks(set(), WED, frozen={d(0)})["current_streak"] == 0


def test_weekdays_schedule_skips_rest_days():
    mwf = "0,2,4"
    done = {date(2026, 11, 16), date(2026, 11, 18), date(2026, 11, 20), date(2026, 11, 23), date(2026, 11, 25)}
    r = sch.calculate_streaks(done, WED, "weekdays", mwf)
    assert r["current_streak"] == 5 and r["longest_streak"] == 5
    # missing a scheduled Friday breaks it
    broken = done - {date(2026, 11, 20)}
    r = sch.calculate_streaks(broken, WED, "weekdays", mwf)
    assert r["current_streak"] == 2 and r["longest_streak"] == 2
    # ... unless that Friday was frozen
    r = sch.calculate_streaks(broken, WED, "weekdays", mwf, frozen={date(2026, 11, 20)})
    assert r["current_streak"] == 4
    # a bonus completion on a rest day still counts
    r = sch.calculate_streaks(done | {date(2026, 11, 24)}, WED, "weekdays", mwf)
    assert r["current_streak"] == 6
    # today scheduled but pending does not break
    r = sch.calculate_streaks(done - {WED}, WED, "weekdays", mwf)
    assert r["current_streak"] == 4


def test_weekly_count_streaks_in_weeks():
    w1, w2, w3 = date(2026, 11, 9), date(2026, 11, 16), date(2026, 11, 23)
    done = {w1, w1 + timedelta(1), w1 + timedelta(3),
            w2, w2 + timedelta(2), w2 + timedelta(4),
            w3}
    r = sch.calculate_streaks(done, WED, "weekly_count", None, 3)
    assert r["streak_unit"] == "week"
    assert r["current_streak"] == 2 and r["longest_streak"] == 2  # current week still pending
    done.add(w3 + timedelta(1)); done.add(w3 + timedelta(2))
    assert sch.calculate_streaks(done, WED, "weekly_count", None, 3)["current_streak"] == 3
    # a failed middle week breaks the chain
    missed = (done - {w2 + timedelta(4)})
    r = sch.calculate_streaks(missed, WED, "weekly_count", None, 3)
    assert r["current_streak"] == 1 and r["longest_streak"] == 1
    # a frozen day lowers that week's requirement
    r = sch.calculate_streaks(missed, WED, "weekly_count", None, 3, frozen={w2 + timedelta(5)})
    assert r["current_streak"] == 3


# --------------------------------------------------------------- API
from fastapi.testclient import TestClient
import database
import services
import timeutil
from main import app
from models import HabitLog, StreakFreeze, User, Habit

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"


def _register():
    email = f"sched_{uuid.uuid4().hex[:10]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["user"]["id"]


def _habit(h, **extra):
    body = {"name": f"Sched {uuid.uuid4().hex[:5]}", "daily_target": 1, **extra}
    r = client.post("/api/habits", json=body, headers=h)
    return r


def test_create_update_and_validate_schedules():
    h, _ = _register()
    r = _habit(h)
    assert r.status_code == 200 and r.json()["habit"]["schedule_type"] == "daily"
    r = _habit(h, schedule_type="weekdays", schedule_days=[0, 2, 4])
    hb = r.json()["habit"]
    assert hb["schedule_days"] == [0, 2, 4] and hb["schedule_label"] == "Mon, Wed, Fri"
    r = _habit(h, schedule_type="weekly_count", weekly_target=3)
    assert r.json()["habit"]["schedule_label"] == "3x per week"
    for bad in ({"schedule_type": "weekdays", "schedule_days": []},
                {"schedule_type": "weekly_count", "weekly_target": 9},
                {"schedule_type": "yearly"}):
        assert _habit(h, **bad).status_code == 422, bad
    # update an existing habit
    upd = client.put(f"/api/habits/{hb['id']}", json={"schedule_type": "weekly_count", "weekly_target": 5}, headers=h)
    assert upd.status_code == 200 and upd.json()["habit"]["weekly_target"] == 5
    assert upd.json()["habit"]["schedule_days"] == []
    back = client.put(f"/api/habits/{hb['id']}", json={"schedule_type": "daily"}, headers=h)
    assert back.json()["habit"]["schedule_label"] == "Daily"
    # editing without touching the schedule keeps it
    keep = client.put(f"/api/habits/{hb['id']}", json={"name": "Renamed"}, headers=h)
    assert keep.json()["habit"]["schedule_type"] == "daily"


def _same_month_dates(n):
    """n valid freeze dates (within -7..+7 days) that fall in the same calendar month."""
    today = timeutil.today()
    window = [today + timedelta(days=i) for i in range(-7, 8)]
    for month in {x.month for x in window}:
        group = [x for x in window if x.month == month]
        if len(group) >= n:
            return group[:n]
    raise AssertionError("no month group")


def test_freeze_rules_and_streak_effect():
    h, uid = _register()
    hid = _habit(h).json()["habit"]["id"]
    today = timeutil.today()

    # build: done today-3, today-2, (gap today-1), done today
    db = database.SessionLocal()
    try:
        for off in (-3, -2, 0):
            db.add(HabitLog(user_id=uid, habit_id=hid, date=today + timedelta(days=off), completed=True, value=1))
        db.commit()
        assert services.calculate_habit_streak(hid, db, user_id=uid)["current_streak"] == 1
    finally:
        db.close()

    r = client.post(f"/api/habits/{hid}/freeze", json={"date": (today - timedelta(days=1)).isoformat()}, headers=h)
    assert r.status_code == 200 and r.json()["current_streak"] == 4 - 1 + 0 or r.json()["current_streak"] == 3, r.text
    again = client.post(f"/api/habits/{hid}/freeze", json={"date": (today - timedelta(days=1)).isoformat()}, headers=h)
    assert again.json().get("already_frozen") is True

    listing = client.get(f"/api/habits/{hid}/freezes", headers=h).json()
    assert (today - timedelta(days=1)).isoformat() in listing["dates"] and listing["monthly_limit"] == 2

    # unfreezing restores the break
    assert client.delete(f"/api/habits/{hid}/freeze/{(today - timedelta(days=1)).isoformat()}", headers=h).json()["removed"] is True
    db = database.SessionLocal()
    try:
        assert services.calculate_habit_streak(hid, db, user_id=uid)["current_streak"] == 1
    finally:
        db.close()


def test_freeze_monthly_limit_window_and_ownership():
    h, uid = _register()
    hid = _habit(h).json()["habit"]["id"]
    three = _same_month_dates(3)
    # keep clear of any completed day
    codes = [client.post(f"/api/habits/{hid}/freeze", json={"date": x.isoformat()}, headers=h).status_code for x in three]
    assert codes == [200, 200, 409], codes

    today = timeutil.today()
    far = (today - timedelta(days=30)).isoformat()
    assert client.post(f"/api/habits/{hid}/freeze", json={"date": far}, headers=h).status_code == 400
    assert client.post(f"/api/habits/{hid}/freeze", json={"date": "garbage"}, headers=h).status_code == 400

    # completed days cannot be frozen
    hid2 = _habit(h).json()["habit"]["id"]
    db = database.SessionLocal()
    try:
        db.add(HabitLog(user_id=uid, habit_id=hid2, date=today, completed=True, value=1))
        db.commit()
    finally:
        db.close()
    assert client.post(f"/api/habits/{hid2}/freeze", json={"date": today.isoformat()}, headers=h).status_code == 400

    # another user cannot touch it
    h_other, _ = _register()
    assert client.post(f"/api/habits/{hid}/freeze", json={"date": today.isoformat()}, headers=h_other).status_code == 404
    assert client.get(f"/api/habits/{hid}/freezes", headers=h_other).status_code == 404
    client.cookies.clear()
    assert client.post(f"/api/habits/{hid}/freeze", json={"date": today.isoformat()}).status_code == 401


def test_weekly_grid_reflects_schedule():
    h, uid = _register()
    hid = _habit(h, schedule_type="weekdays", schedule_days=[0, 2, 4]).json()["habit"]["id"]
    db = database.SessionLocal()
    try:
        grid = services.get_weekly_grid(db, timeutil.today(), user_id=uid)
        row = [r for r in grid["habit_rows"] if r["habit"].id == hid][0]
        assert row["week_target"] == 3 and row["schedule_label"] == "Mon, Wed, Fri"
        flags = [day["is_scheduled"] for day in row["days"]]
        assert flags == [True, False, True, False, True, False, False]
        assert 0 <= row["completion_pct"] <= 100
        # default habits stay on the original 7-day denominator
        default_row = [r for r in grid["habit_rows"] if r["habit"].id != hid][0]
        assert default_row["week_target"] == 7 and default_row["schedule_label"] == "Daily"
    finally:
        db.close()


def test_week_completion_uses_schedule_denominator():
    h, uid = _register()
    hid = _habit(h, schedule_type="weekdays", schedule_days=[0, 1, 2, 3, 4, 5, 6][:3]).json()["habit"]["id"]
    today = timeutil.today()
    monday = today - timedelta(days=today.weekday())
    db = database.SessionLocal()
    try:
        # complete every scheduled day (Mon/Tue/Wed) that is not in the future
        for off in range(3):
            day = monday + timedelta(days=off)
            if day <= today:
                db.add(HabitLog(user_id=uid, habit_id=hid, date=day, completed=True, value=1))
        db.commit()
        grid = services.get_weekly_grid(db, today, user_id=uid)
        row = [r for r in grid["habit_rows"] if r["habit"].id == hid][0]
        done = row["week_completed"]
        assert row["completion_pct"] == min(100, round(done / 3 * 100))
    finally:
        db.close()


def test_dashboard_renders_badge_and_rest_days():
    h, _ = _register()
    _habit(h, schedule_type="weekdays", schedule_days=[0, 2, 4])
    page = client.get("/", headers=h).text
    assert 'class="schedule-badge"' in page and "Mon, Wed, Fri" in page
    assert " rest-day" in page
    assert 'id="form-habit-schedule"' in page and 'id="freeze-wrap"' in page and "window.HABIT_CACHE" in page
    css = open(os.path.join(os.path.dirname(__file__), "..", "static", "css", "style.css"), encoding="utf-8").read()
    assert ".rest-day" in css and ".schedule-badge" in css


def test_export_import_keeps_schedule():
    h, _ = _register()
    _habit(h, name="Gym MWF", schedule_type="weekdays", schedule_days=[0, 2, 4])
    backup = client.get("/api/settings/export", headers=h).json()
    gym = [x for x in backup["habits"] if x["name"] == "Gym MWF"][0]
    assert gym["schedule_type"] == "weekdays" and gym["schedule_days"] == [0, 2, 4]
    h2, _ = _register()
    r = client.post("/api/settings/import", content=json.dumps(backup), headers={**h2, "Content-Type": "application/json"})
    assert r.status_code == 200
    mine = [x for x in client.get("/api/habits", headers=h2).json() if x["name"] == "Gym MWF"][0]
    assert mine["schedule_type"] == "weekdays" and mine["schedule_days"] == [0, 2, 4]


def test_account_deletion_removes_freezes():
    h, uid = _register()
    hid = _habit(h).json()["habit"]["id"]
    client.post(f"/api/habits/{hid}/freeze", json={"date": timeutil.today().isoformat()}, headers=h)
    r = client.post("/api/account/delete", json={"password": PW, "confirm": "DELETE"}, headers=h)
    assert r.status_code == 200
    db = database.SessionLocal()
    try:
        assert db.query(StreakFreeze).filter(StreakFreeze.user_id == uid).count() == 0
    finally:
        db.close()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 9 tests passed")
