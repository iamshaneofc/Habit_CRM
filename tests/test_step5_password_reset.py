"""Step 5: password reset flow + email service."""
import os
import re
import sys
import uuid
from datetime import timedelta

os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["EMAIL_BACKEND"] = "memory"
os.environ["APP_BASE_URL"] = "https://habits.example.com"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
import auth
import auth_tokens
import database
import email_service
from main import app
from models import AuthToken, User

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"


def _user():
    email = f"reset_{uuid.uuid4().hex[:10]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return email, r.json()["token"]


def _request_link(email):
    email_service.OUTBOX.clear()
    r = client.post("/api/auth/forgot-password", json={"email": email})
    assert r.status_code == 200
    if not email_service.OUTBOX:
        return None, r
    msg = email_service.OUTBOX[-1]
    m = re.search(r"https://habits\.example\.com/reset-password\?token=([\w-]+)", msg["text"])
    assert m, msg["text"]
    return m.group(1), r


def test_pages_render():
    assert client.get("/forgot-password").status_code == 200
    r = client.get("/reset-password")
    assert r.status_code == 200 and "New" in r.text
    assert "Forgot password?" in client.get("/login").text


def test_forgot_password_response_is_identical_for_unknown_email():
    email, _ = _user()
    _, known = _request_link(email)
    _, unknown = _request_link("nobody_here@example.com")
    assert known.json() == unknown.json()
    assert email_service.OUTBOX == []  # nothing sent to an unknown address


def test_full_reset_flow_and_single_use():
    email, old_token = _user()
    token, _ = _request_link(email)
    assert token
    assert email_service.OUTBOX[-1]["to"] == email
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 200

    new_pw = "Br4ndNewPassw0rd"
    r = client.post("/api/auth/reset-password", json={"token": token, "new_password": new_pw})
    assert r.status_code == 200, r.text
    # old sessions revoked, old password rejected, new password works
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": PW}).status_code == 401
    assert client.post("/api/auth/login", json={"email": email, "password": new_pw}).status_code == 200
    # the link only works once
    again = client.post("/api/auth/reset-password", json={"token": token, "new_password": "An0therPassw0rd"})
    assert again.status_code == 400


def test_weak_password_does_not_burn_token():
    email, _ = _user()
    token, _ = _request_link(email)
    weak = client.post("/api/auth/reset-password", json={"token": token, "new_password": "weak"})
    assert weak.status_code == 422 and isinstance(weak.json()["detail"], str)
    ok = client.post("/api/auth/reset-password", json={"token": token, "new_password": "Str0ngerPassw0rd"})
    assert ok.status_code == 200


def test_invalid_and_expired_tokens_rejected():
    assert client.post("/api/auth/reset-password", json={"token": "bogus", "new_password": PW}).status_code == 400
    email, _ = _user()
    token, _ = _request_link(email)
    db = database.SessionLocal()
    try:
        row = db.query(AuthToken).filter(AuthToken.token_hash == auth_tokens._hash(token)).first()
        row.expires_at = row.expires_at - timedelta(hours=2)
        db.commit()
    finally:
        db.close()
    r = client.post("/api/auth/reset-password", json={"token": token, "new_password": "Str0ngerPassw0rd"})
    assert r.status_code == 400


def test_new_request_invalidates_previous_link():
    email, _ = _user()
    first, _ = _request_link(email)
    second, _ = _request_link(email)
    assert first != second
    assert client.post("/api/auth/reset-password", json={"token": first, "new_password": "Str0ngerPassw0rd"}).status_code == 400
    assert client.post("/api/auth/reset-password", json={"token": second, "new_password": "Str0ngerPassw0rd"}).status_code == 200


def test_token_is_stored_hashed():
    email, _ = _user()
    token, _ = _request_link(email)
    db = database.SessionLocal()
    try:
        hashes = [t.token_hash for t in db.query(AuthToken).all()]
    finally:
        db.close()
    assert token not in hashes and auth_tokens._hash(token) in hashes


def test_reset_unlocks_locked_account():
    email, _ = _user()
    db = database.SessionLocal()
    try:
        u = db.query(User).filter(User.email == email).first()
        u.failed_login_count = 3
        u.locked_until = auth._utcnow_naive() + timedelta(minutes=10)
        db.commit()
    finally:
        db.close()
    token, _ = _request_link(email)
    assert client.post("/api/auth/reset-password", json={"token": token, "new_password": "Str0ngerPassw0rd"}).status_code == 200
    assert client.post("/api/auth/login", json={"email": email, "password": "Str0ngerPassw0rd"}).status_code == 200


def test_demo_account_cannot_be_reset():
    email_service.OUTBOX.clear()
    client.post("/api/auth/demo-login")
    client.cookies.clear()
    client.post("/api/auth/forgot-password", json={"email": "demo@habitcrm.com"})
    assert email_service.OUTBOX == []


def test_forgot_password_is_rate_limited_per_address():
    os.environ["RATE_LIMIT_DISABLED"] = "0"
    try:
        db = database.SessionLocal()
        from models import RateLimitEvent
        db.query(RateLimitEvent).delete()
        db.commit()
        db.close()
        codes = [client.post("/api/auth/forgot-password", json={"email": "spam_target@example.com"}).status_code for _ in range(5)]
        assert codes[:3] == [200, 200, 200] and 429 in codes[3:]
    finally:
        os.environ["RATE_LIMIT_DISABLED"] = "1"


def test_production_requires_base_url():
    os.environ.pop("APP_BASE_URL")
    try:
        class Req:
            base_url = "http://evil.example/"
        from config import DatabaseConfig as config
        original = config.APP_ENV
        config.APP_ENV = "production"
        try:
            email_service.get_base_url(Req())
            assert False, "must refuse Host-derived URL in production"
        except RuntimeError:
            pass
        finally:
            config.APP_ENV = original
        assert email_service.get_base_url(Req()) == "http://evil.example"  # fine in development
    finally:
        os.environ["APP_BASE_URL"] = "https://habits.example.com"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 5 tests passed")
