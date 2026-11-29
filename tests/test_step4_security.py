"""Step 4: persistent rate limiting, lockout, password policy, CSRF origin check, token revocation."""
import os
import sys
import uuid

os.environ["RATE_LIMIT_DISABLED"] = "0"  # this suite exercises the limiter itself
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
import auth
import database
from main import app
from models import User, RateLimitEvent

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)

PW = "Str0ngPassw0rd!"


def _reset_limits():
    db = database.SessionLocal()
    try:
        db.query(RateLimitEvent).delete()
        db.commit()
    finally:
        db.close()


def _email():
    return f"sec_{uuid.uuid4().hex[:10]}@example.com"


def _register(email=None, password=PW):
    _reset_limits()
    email = email or _email()
    r = client.post("/api/auth/register", json={"email": email, "password": password})
    return email, r


def test_password_policy():
    assert auth.validate_password_strength("short1") is not None
    assert auth.validate_password_strength("onlyletters") is not None
    assert auth.validate_password_strength("12345678") is not None
    assert auth.validate_password_strength("password123") is not None
    assert auth.validate_password_strength("a1" * 40) is not None  # > 72 bytes
    assert auth.validate_password_strength("me@example.com1", "me@example.com1") is not None
    assert auth.validate_password_strength(PW) is None


def test_register_rejects_weak_password_with_readable_message():
    _, r = _register(password="weakpass")
    assert r.status_code == 422
    assert isinstance(r.json()["detail"], str) and "number" in r.json()["detail"].lower()


def test_rate_limit_is_stored_in_database():
    client.cookies.clear()
    _reset_limits()
    for _ in range(3):
        client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "x"})
    db = database.SessionLocal()
    try:
        assert db.query(RateLimitEvent).filter(RateLimitEvent.action == "login").count() >= 3
    finally:
        db.close()


def test_rate_limit_blocks_and_expires():
    class Req:
        client = type("C", (), {"host": "10.9.9.9"})()
    for _ in range(3):
        auth.check_rate_limit(Req(), action="unit", max_attempts=3, window_seconds=60)
    try:
        auth.check_rate_limit(Req(), action="unit", max_attempts=3, window_seconds=60)
        assert False, "should have been rate limited"
    except Exception as e:
        assert getattr(e, "status_code", None) == 429
    # a different client is unaffected
    class Other:
        client = type("C", (), {"host": "10.9.9.10"})()
    auth.check_rate_limit(Other(), action="unit", max_attempts=3, window_seconds=60)
    # the window slides: with a 0s window nothing is counted any more
    auth.check_rate_limit(Req(), action="unit", max_attempts=1, window_seconds=0)


def test_account_lockout_after_repeated_failures():
    client.cookies.clear()
    email, r = _register()
    assert r.status_code == 200
    client.cookies.clear()
    _reset_limits()
    for _ in range(auth.MAX_FAILED_LOGINS):
        bad = client.post("/api/auth/login", json={"email": email, "password": "WrongPassw0rd!"})
        assert bad.status_code == 401
    locked = client.post("/api/auth/login", json={"email": email, "password": PW})
    assert locked.status_code == 429 and "Too many failed" in locked.json()["detail"]
    # unlock manually and confirm a correct password works and resets the counter
    db = database.SessionLocal()
    try:
        u = db.query(User).filter(User.email == email).first()
        u.locked_until = None
        db.commit()
    finally:
        db.close()
    ok = client.post("/api/auth/login", json={"email": email, "password": PW})
    assert ok.status_code == 200


def test_logout_all_revokes_tokens():
    client.cookies.clear()
    email, r = _register()
    old_token = r.json()["token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 200
    r2 = client.post("/api/auth/logout-all", headers={"Authorization": f"Bearer {old_token}"})
    assert r2.status_code == 200
    client.cookies.clear()
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401
    # logging in again yields a working token
    login = client.post("/api/auth/login", json={"email": email, "password": PW})
    assert login.status_code == 200
    client.cookies.clear()
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {login.json()['token']}"}).status_code == 200


def test_change_password_revokes_other_sessions():
    client.cookies.clear()
    email, r = _register()
    other_device = r.json()["token"]
    h = {"Authorization": f"Bearer {other_device}"}
    bad = client.post("/api/auth/change-password", headers=h, json={"current_password": "nope", "new_password": "N3wStrongPass!"})
    assert bad.status_code == 400
    weak = client.post("/api/auth/change-password", headers=h, json={"current_password": PW, "new_password": "weak"})
    assert weak.status_code == 422
    ok = client.post("/api/auth/change-password", headers=h, json={"current_password": PW, "new_password": "N3wStrongPass!"})
    assert ok.status_code == 200
    new_token = ok.json()["token"]
    client.cookies.clear()
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {other_device}"}).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_token}"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": "N3wStrongPass!"}).status_code == 200


def test_legacy_tokens_without_version_still_work_until_revoked():
    client.cookies.clear()
    email, r = _register()
    db = database.SessionLocal()
    try:
        uid = db.query(User).filter(User.email == email).first().id
    finally:
        db.close()
    legacy = auth.create_access_token({"sub": str(uid), "email": email})
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {legacy}"}).status_code == 200


def test_cross_site_requests_are_blocked():
    client.cookies.clear()
    _reset_limits()
    bad = client.post("/api/auth/login", json={"email": "a@b.co", "password": "x"}, headers={"Origin": "https://evil.example"})
    assert bad.status_code == 403
    same = client.post("/api/auth/login", json={"email": "a@b.co", "password": "x"}, headers={"Origin": "http://testserver"})
    assert same.status_code in (401, 429)
    fetch = client.post("/api/auth/login", json={"email": "a@b.co", "password": "x"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert fetch.status_code == 403
    # GET requests are never blocked by the origin check
    assert client.get("/health/live", headers={"Origin": "https://evil.example"}).status_code == 200


def test_sync_missing_columns_adds_columns_to_old_schema():
    from sqlalchemy import create_engine, text, inspect
    eng = create_engine("sqlite://")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(255) NOT NULL, hashed_password VARCHAR(255) NOT NULL)"))
        c.execute(text("INSERT INTO users (id, email, hashed_password) VALUES (1, 'old@example.com', 'x')"))
    added = database.sync_missing_columns(eng)
    assert "users.token_version" in added and "users.failed_login_count" in added
    cols = {c["name"] for c in inspect(eng).get_columns("users")}
    assert {"token_version", "failed_login_count", "locked_until"} <= cols
    with eng.connect() as c:
        assert c.execute(text("SELECT token_version FROM users WHERE id=1")).scalar() == 0
        assert inspect(eng).has_table("rate_limit_events")
    assert database.sync_missing_columns(eng) == []  # idempotent


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 4 tests passed")
