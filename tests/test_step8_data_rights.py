"""Step 8: export (JSON/CSV), import (merge), account deletion, legal pages."""
import csv
import io
import json
import os
import sys
import uuid

os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["EMAIL_BACKEND"] = "memory"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
import database
import timeutil
from main import app
from models import AuthToken, Habit, HabitLog, Note, User

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"


def _register():
    email = f"data_{uuid.uuid4().hex[:10]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return email, {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["user"]["id"]


def _seed(h):
    """Creates a habit with two logs and a note, returns the habit id."""
    hid = client.post("/api/habits", json={"name": "=Zq9 cmd|' calc'!A1", "daily_target": 1}, headers=h).json()
    hid = (hid.get("habit") or hid)["id"]
    today = timeutil.today().isoformat()
    assert client.post("/api/habits/toggle", json={"habit_id": hid, "date": today}, headers=h).status_code == 200
    assert client.post("/api/notes", json={"title": "My note", "content": "Body", "date": today, "habit_id": hid}, headers=h).status_code in (200, 201)
    return hid


def test_json_export_is_complete_and_scoped_to_user():
    _, h, _ = _register()
    _seed(h)
    _, h2, _ = _register()
    data = client.get("/api/settings/export", headers=h).json()
    assert data["export_version"].startswith("1.")
    assert any("Zq9" in x["name"] for x in data["habits"])
    assert len(data["habit_logs"]) >= 1 and len(data["notes"]) >= 1
    other = client.get("/api/settings/export", headers=h2).json()
    assert not any("Zq9" in x["name"] for x in other["habits"])


def test_csv_export_and_formula_injection_is_neutralised():
    _, h, _ = _register()
    _seed(h)
    r = client.get("/api/settings/export?format=csv", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.text)))
    assert rows[0] == ["date", "habit", "category", "completed", "value", "notes"]
    habit_cell = [row[1] for row in rows[1:] if "Zq9" in row[1]][0]
    assert habit_cell.startswith("'="), habit_cell  # not executable in a spreadsheet
    client.cookies.clear()
    assert client.get("/api/settings/export?format=csv").status_code == 401
    assert client.get("/api/settings/export?format=xml", headers=h).status_code == 400


def test_import_round_trip_into_new_account_and_idempotency():
    _, h, _ = _register()
    _seed(h)
    backup = client.get("/api/settings/export", headers=h).json()

    _, h2, uid2 = _register()
    n_habits_before = len(client.get("/api/settings/export", headers=h2).json()["habits"])
    r = client.post("/api/settings/import", content=json.dumps(backup), headers={**h2, "Content-Type": "application/json"})
    assert r.status_code == 200, r.text
    s = r.json()["summary"]
    assert s["habits_added"] >= 1 and s["logs_added"] >= 1 and s["notes_added"] >= 1
    after = client.get("/api/settings/export", headers=h2).json()
    assert len(after["habits"]) == n_habits_before + s["habits_added"]
    note = [n for n in after["notes"] if n["title"] == "My note"][0]
    assert note["habit_name"] is not None  # note re-linked to the imported habit

    # importing the same file again adds nothing
    again = client.post("/api/settings/import", content=json.dumps(backup), headers={**h2, "Content-Type": "application/json"}).json()["summary"]
    assert again["habits_added"] == 0 and again["logs_added"] == 0 and again["notes_added"] == 0
    assert again["habits_matched"] >= 1


def test_import_never_overwrites_existing_logs_or_touches_other_users():
    _, h, uid = _register()
    hid = _seed(h)
    backup = client.get("/api/settings/export", headers=h).json()
    # tamper: flip completion and point everything at someone else's ids
    for log in backup["habit_logs"]:
        log["completed"] = False
        log["user_id"] = 999999
    for habit in backup["habits"]:
        habit["user_id"] = 999999
    r = client.post("/api/settings/import", content=json.dumps(backup), headers={**h, "Content-Type": "application/json"})
    assert r.status_code == 200
    db = database.SessionLocal()
    try:
        log = db.query(HabitLog).filter(HabitLog.habit_id == hid).first()
        assert log.completed is True and log.user_id == uid
        assert db.query(Habit).filter(Habit.user_id == 999999).count() == 0
    finally:
        db.close()


def test_import_validation_errors_and_atomicity():
    _, h, uid = _register()
    hdr = {**h, "Content-Type": "application/json"}
    assert client.post("/api/settings/import", content=b"not json", headers=hdr).status_code == 400
    assert client.post("/api/settings/import", content=json.dumps({"hello": 1}), headers=hdr).status_code == 400
    assert client.post("/api/settings/import", content=json.dumps([1, 2]), headers=hdr).status_code == 400
    bad = {"export_version": "1.0.0", "habits": [{"id": 1, "name": "Will be rolled back"}],
           "habit_logs": [{"habit_id": 1, "date": "not-a-date"}]}
    r = client.post("/api/settings/import", content=json.dumps(bad), headers=hdr)
    assert r.status_code == 400 and "date" in r.json()["detail"]
    db = database.SessionLocal()
    try:
        assert db.query(Habit).filter(Habit.user_id == uid, Habit.name == "Will be rolled back").count() == 0
    finally:
        db.close()
    too_big = b"x" * (10 * 1024 * 1024 + 1)
    assert client.post("/api/settings/import", content=too_big, headers=hdr).status_code in (400, 413)
    assert client.post("/api/settings/import", content=b"{}").status_code == 401


def test_import_blocked_for_demo_account():
    client.cookies.clear()
    r = client.post("/api/auth/demo-login")
    token = r.json()["token"]
    client.cookies.clear()
    r = client.post("/api/settings/import", content=json.dumps({"export_version": "1.0.0"}),
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    assert r.status_code == 403


def test_account_deletion_flow():
    email, h, uid = _register()
    _seed(h)
    assert client.post("/api/account/delete", json={"password": PW, "confirm": "delete"}, headers=h).status_code == 400
    assert client.post("/api/account/delete", json={"password": "wrong", "confirm": "DELETE"}, headers=h).status_code == 400
    client.cookies.clear()
    assert client.post("/api/account/delete", json={"password": PW, "confirm": "DELETE"}).status_code == 401

    r = client.post("/api/account/delete", json={"password": PW, "confirm": "DELETE"}, headers=h)
    assert r.status_code == 200 and r.json()["success"] is True
    db = database.SessionLocal()
    try:
        assert db.query(User).filter(User.id == uid).count() == 0
        assert db.query(Habit).filter(Habit.user_id == uid).count() == 0
        assert db.query(HabitLog).filter(HabitLog.user_id == uid).count() == 0
        assert db.query(Note).filter(Note.user_id == uid).count() == 0
        assert db.query(AuthToken).filter(AuthToken.user_id == uid).count() == 0
    finally:
        db.close()
    client.cookies.clear()
    assert client.get("/api/auth/me", headers=h).status_code == 401  # token no longer valid
    assert client.post("/api/auth/login", json={"email": email, "password": PW}).status_code == 401


def test_deleting_one_account_leaves_others_intact():
    _, h1, uid1 = _register()
    _, h2, uid2 = _register()
    _seed(h2)
    client.post("/api/account/delete", json={"password": PW, "confirm": "DELETE"}, headers=h1)
    db = database.SessionLocal()
    try:
        assert db.query(Habit).filter(Habit.user_id == uid2).count() >= 1
        assert db.query(User).filter(User.id == uid2).count() == 1
    finally:
        db.close()


def test_demo_account_cannot_be_deleted():
    client.cookies.clear()
    token = client.post("/api/auth/demo-login").json()["token"]
    client.cookies.clear()
    r = client.post("/api/account/delete", json={"password": "demo123", "confirm": "DELETE"},
                    headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 403


def test_legal_pages_and_links():
    client.cookies.clear()
    for path, needle in (("/privacy", "Privacy Policy"), ("/terms", "Terms of Service")):
        r = client.get(path)
        assert r.status_code == 200 and needle in r.text and "mailto:" in r.text
    assert "/terms" in client.get("/register").text and "/privacy" in client.get("/register").text
    assert "/privacy" in client.get("/login").text
    _, h, _ = _register()
    page = client.get("/", headers=h).text
    assert 'id="btn-delete-account"' in page and 'id="import-file-input"' in page and 'id="delete-account-modal"' in page


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 8 tests passed")
