"""Step 6: email verification."""
import os
import re
import sys
import uuid

os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["EMAIL_BACKEND"] = "memory"
os.environ["APP_BASE_URL"] = "https://habits.example.com"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
import database
import email_service
from main import app
from models import User

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"


def _register():
    email_service.OUTBOX.clear()
    email = f"verify_{uuid.uuid4().hex[:10]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    client.cookies.clear()  # authenticate explicitly with the bearer token instead of the cookie jar
    return email, r.json()


def _token_from_outbox():
    msg = email_service.OUTBOX[-1]
    m = re.search(r"/verify-email\?token=([\w-]+)", msg["text"])
    assert m, msg["text"]
    return m.group(1)


def test_registration_sends_verification_email_and_starts_unverified():
    email, body = _register()
    assert body["user"]["email_verified"] is False
    assert len(email_service.OUTBOX) == 1 and email_service.OUTBOX[0]["to"] == email
    assert "Confirm" in email_service.OUTBOX[0]["subject"]


def test_verify_flow_and_single_use():
    email, body = _register()
    token = _token_from_outbox()
    # GET of the emailed URL must not consume the token (link scanners prefetch it)
    assert client.get(f"/verify-email?token={token}").status_code == 200
    ok = client.post("/api/auth/verify-email", json={"token": token})
    assert ok.status_code == 200, ok.text
    me = client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['token']}"})
    assert me.json()["user"]["email_verified"] is True
    assert client.post("/api/auth/verify-email", json={"token": token}).status_code == 400
    db = database.SessionLocal()
    try:
        assert db.query(User).filter(User.email == email).first().email_verified_at is not None
    finally:
        db.close()


def test_invalid_token_rejected():
    assert client.post("/api/auth/verify-email", json={"token": "nope"}).status_code == 400


def test_reset_token_cannot_verify_email():
    email, _ = _register()
    email_service.OUTBOX.clear()
    client.post("/api/auth/forgot-password", json={"email": email})
    m = re.search(r"reset-password\?token=([\w-]+)", email_service.OUTBOX[-1]["text"])
    assert client.post("/api/auth/verify-email", json={"token": m.group(1)}).status_code == 400


def test_resend_requires_auth_and_issues_new_link():
    assert client.post("/api/auth/resend-verification").status_code == 401
    email, body = _register()
    first = _token_from_outbox()
    email_service.OUTBOX.clear()
    h = {"Authorization": f"Bearer {body['token']}"}
    r = client.post("/api/auth/resend-verification", headers=h)
    assert r.status_code == 200 and len(email_service.OUTBOX) == 1
    second = _token_from_outbox()
    assert first != second
    assert client.post("/api/auth/verify-email", json={"token": first}).status_code == 400  # superseded
    assert client.post("/api/auth/verify-email", json={"token": second}).status_code == 200
    # once verified, resend is a no-op
    email_service.OUTBOX.clear()
    again = client.post("/api/auth/resend-verification", headers=h)
    assert again.status_code == 200 and "already" in again.json()["message"] and email_service.OUTBOX == []


def test_registration_survives_email_failure():
    os.environ["EMAIL_BACKEND"] = "smtp"
    os.environ["SMTP_HOST"] = "127.0.0.1"
    os.environ["SMTP_PORT"] = "1"  # nothing listens here
    try:
        r = client.post("/api/auth/register", json={"email": f"nomail_{uuid.uuid4().hex[:8]}@example.com", "password": PW})
        assert r.status_code == 200
    finally:
        os.environ["EMAIL_BACKEND"] = "memory"


def test_dashboard_banner_only_for_unverified_users():
    client.cookies.clear()
    email, body = _register()
    page = client.get("/", headers={"Authorization": f"Bearer {body['token']}"})
    assert page.status_code == 200 and 'id="verify-banner"' in page.text
    client.post("/api/auth/verify-email", json={"token": _token_from_outbox()})
    page = client.get("/", headers={"Authorization": f"Bearer {body['token']}"})
    assert 'id="verify-banner"' not in page.text
    # demo account is always verified
    client.cookies.clear()
    client.post("/api/auth/demo-login")
    assert 'id="verify-banner"' not in client.get("/").text
    client.cookies.clear()


def test_verified_user_dependency():
    import auth
    from fastapi import HTTPException
    class U:
        email_verified = False
    try:
        auth.get_verified_user(U())
        assert False
    except HTTPException as e:
        assert e.status_code == 403
    class V:
        email_verified = True
    assert auth.get_verified_user(V()).email_verified


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 6 tests passed")
