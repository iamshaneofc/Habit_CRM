"""Step 14: 'Continue with Google' (OIDC code flow + PKCE) with Google's token endpoint mocked."""
import base64
import hashlib
import os
import sys
import time
import uuid
from urllib.parse import parse_qs, urlparse

os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["EMAIL_BACKEND"] = "memory"
os.environ["APP_BASE_URL"] = "http://testserver"
os.environ["GOOGLE_CLIENT_ID"] = "test-client-id.apps.googleusercontent.com"
os.environ["GOOGLE_CLIENT_SECRET"] = "test-secret"
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import jwt
import requests
from fastapi.testclient import TestClient

import auth
import auth_tokens
import database
import google_auth
from main import app
from models import Habit, User

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"
CLIENT_ID = os.environ["GOOGLE_CLIENT_ID"]


class FakeResp:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = body or {}

    def json(self):
        return self._body


class GoogleMock:
    """Replaces requests.post inside google_auth; builds an id_token from the nonce of the attempt."""

    def __init__(self):
        self.sent = None
        self.override = {}
        self.status = 200
        self.raise_exc = None
        self.nonce = None

    def __call__(self, url, data=None, timeout=None):
        self.sent = {"url": url, "data": data}
        if self.raise_exc:
            raise self.raise_exc
        if self.status != 200:
            return FakeResp(self.status, {"error": "invalid_grant"})
        claims = {"iss": "https://accounts.google.com", "aud": CLIENT_ID, "sub": self.sub, "email": self.email,
                  "email_verified": True, "name": "Gina Google", "nonce": self.nonce, "exp": int(time.time()) + 3600}
        claims.update(self.override)
        claims = {k: v for k, v in claims.items() if v is not None}
        return FakeResp(200, {"id_token": jwt.encode(claims, "irrelevant", algorithm="HS256"), "access_token": "x"})


mock = GoogleMock()
google_auth.requests.post = mock


def _begin():
    """Starts a sign-in; returns (state, nonce, challenge)."""
    client.cookies.clear()
    r = client.get("/auth/google/login", follow_redirects=False)
    assert r.status_code == 303, r.text
    loc = urlparse(r.headers["location"])
    assert loc.netloc == "accounts.google.com"
    q = {k: v[0] for k, v in parse_qs(loc.query).items()}
    mock.nonce = q["nonce"]
    return q["state"], q["nonce"], q["code_challenge"], q, r.headers["location"]


def _login_as(email=None, sub=None, **override):
    mock.email = email or f"g_{uuid.uuid4().hex[:8]}@example.com"
    mock.sub = sub or f"sub-{uuid.uuid4().hex}"
    mock.override = override
    mock.status = 200
    mock.raise_exc = None
    state, nonce, challenge, q, url = _begin()
    r = client.get(f"/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    return r, mock.email, mock.sub


def _me():
    return client.get("/api/auth/me")


def test_disabled_when_not_configured():
    os.environ.pop("GOOGLE_CLIENT_ID")
    try:
        client.cookies.clear()
        assert client.get("/auth/google/login", follow_redirects=False).status_code == 404
        assert client.get("/auth/google/callback?code=a&state=b", follow_redirects=False).status_code == 404
        assert "google-btn" not in client.get("/login").text and "google-btn" not in client.get("/register").text
    finally:
        os.environ["GOOGLE_CLIENT_ID"] = CLIENT_ID
    assert 'id="google-btn"' in client.get("/login").text and 'id="google-btn"' in client.get("/register").text


def test_authorization_request_is_secure():
    state, nonce, challenge, q, url = _begin()
    assert q["client_id"] == CLIENT_ID and q["response_type"] == "code" and q["scope"] == "openid email profile"
    assert q["redirect_uri"] == "http://testserver/auth/google/callback"
    assert q["code_challenge_method"] == "S256" and len(state) >= 24 and len(nonce) >= 24
    assert "test-secret" not in url and "client_secret" not in url
    cookie = client.cookies.get(google_auth.STATE_COOKIE)
    saved = jwt.decode(cookie, auth.JWT_SECRET, algorithms=["HS256"])
    expected = base64.urlsafe_b64encode(hashlib.sha256(saved["cv"].encode()).digest()).rstrip(b"=").decode()
    assert challenge == expected and saved["st"] == state and saved["no"] == nonce
    s2 = _begin()
    assert s2[0] != state and s2[1] != nonce                    # fresh values for every attempt


def test_new_user_signup_flow():
    r, email, sub = _login_as()
    assert r.status_code == 303 and r.headers["location"] == "/onboarding"
    sent = mock.sent["data"]
    assert sent["grant_type"] == "authorization_code" and sent["client_secret"] == "test-secret" and sent["code_verifier"]
    me = _me().json()["user"]
    assert me["email"] == email and me["email_verified"] is True and me["full_name"] == "Gina Google"
    db = database.SessionLocal()
    try:
        u = db.query(User).filter(User.email == email).first()
        assert u.google_sub == sub and u.password_set is False
        assert db.query(Habit).filter(Habit.user_id == u.id).count() > 0
        uid = u.id
    finally:
        db.close()
    # signing in again with the same Google account goes to the dashboard, same user
    r2, _, _ = _login_as(email=email, sub=sub)
    assert r2.status_code == 303 and r2.headers["location"] == "/"
    assert _me().json()["user"]["id"] == uid
    # a password can never be used on a Google-created account
    assert client.post("/api/auth/login", json={"email": email, "password": "anything"}).status_code == 401


def test_state_cookie_and_claim_validation_failures():
    def expect_fail(code="google_failed", **override):
        r, email, _ = _login_as(**override)
        assert r.status_code == 303 and r.headers["location"] == f"/login?error={code}", (override, r.headers["location"])
        assert _me().status_code == 401, "no session may be created on failure"
        return email

    expect_fail(nonce="not-the-nonce")
    expect_fail(aud="someone-else")
    expect_fail(iss="https://evil.example")
    expect_fail(exp=int(time.time()) - 3600)
    expect_fail("google_unverified", email_verified=False)

    # bad state
    state, nonce, challenge, q, url = _begin()
    mock.email, mock.sub, mock.override = "x@example.com", "s", {}
    r = client.get("/auth/google/callback?code=abc&state=WRONG", follow_redirects=False)
    assert r.headers["location"] == "/login?error=google_failed"
    # missing cookie
    state, nonce, challenge, q, url = _begin()
    client.cookies.clear()
    r = client.get(f"/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    assert r.headers["location"] == "/login?error=google_failed"
    # forged cookie (wrong signature)
    state, nonce, challenge, q, url = _begin()
    client.cookies.clear()          # drop the genuine cookie so only the forged one is sent
    client.cookies.set(google_auth.STATE_COOKIE, jwt.encode({"st": state, "no": nonce, "cv": "v", "purpose": "google_oauth",
                                                             "exp": int(time.time()) + 600}, "attacker-key", algorithm="HS256"))
    r = client.get(f"/auth/google/callback?code=abc&state={state}", follow_redirects=False)
    assert r.headers["location"] == "/login?error=google_failed"
    # a normal session token must not be accepted as an oauth cookie
    _, _, _ = _login_as()
    token = auth.create_access_token({"sub": "1", "purpose": "something_else"})
    client.cookies.clear()
    client.cookies.set(google_auth.STATE_COOKIE, token)
    r = client.get("/auth/google/callback?code=abc&state=x", follow_redirects=False)
    assert r.headers["location"] == "/login?error=google_failed"
    # Google declines the code / network failure / user pressed "cancel"
    mock.email, mock.sub, mock.override = "y@example.com", "s2", {}
    state, nonce, challenge, q, url = _begin()
    mock.status = 400
    assert client.get(f"/auth/google/callback?code=abc&state={state}", follow_redirects=False).headers["location"] == "/login?error=google_failed"
    state, nonce, challenge, q, url = _begin()
    mock.status, mock.raise_exc = 200, requests.ConnectionError("down")
    assert client.get(f"/auth/google/callback?code=abc&state={state}", follow_redirects=False).headers["location"] == "/login?error=google_failed"
    mock.raise_exc = None
    assert client.get("/auth/google/callback?error=access_denied&state=x", follow_redirects=False).headers["location"] == "/login?error=google_failed"


def test_error_banner_rendered_and_whitelisted():
    page = client.get("/login?error=google_unverified")
    assert "not verified" in page.text and 'style="display:block;"' in page.text
    page = client.get("/login?error=<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in page.text           # unknown codes are ignored, never reflected
    assert "Google sign-in failed" in client.get("/login?error=google_failed").text


def test_callback_cannot_be_replayed():
    r, email, sub = _login_as()
    assert r.status_code == 303 and r.headers["location"] in ("/", "/onboarding")
    client.cookies.clear()
    replay = client.get("/auth/google/callback?code=abc&state=anything", follow_redirects=False)
    assert replay.headers["location"] == "/login?error=google_failed"


def test_links_existing_verified_account_and_keeps_password():
    email = f"link_{uuid.uuid4().hex[:8]}@example.com"
    client.cookies.clear()
    assert client.post("/api/auth/register", json={"email": email, "password": PW}).status_code == 200
    db = database.SessionLocal()
    try:
        db.query(User).filter(User.email == email).update({"email_verified": True})
        db.commit()
    finally:
        db.close()
    r, _, sub = _login_as(email=email)
    assert r.headers["location"] == "/"
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"email": email, "password": PW}).status_code == 200   # still works
    db = database.SessionLocal()
    try:
        assert db.query(User).filter(User.email == email).first().google_sub == sub
    finally:
        db.close()


def test_preregistered_unverified_account_is_neutralised():
    """Attacker registers victim@... with their own password; the real owner later signs in with Google."""
    email = f"victim_{uuid.uuid4().hex[:8]}@example.com"
    client.cookies.clear()
    reg = client.post("/api/auth/register", json={"email": email, "password": PW})
    attacker_token = reg.json()["token"]
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {attacker_token}"}).status_code == 200
    client.cookies.clear()

    r, _, _ = _login_as(email=email)
    assert r.headers["location"] == "/"
    me = _me().json()["user"]
    assert me["email_verified"] is True
    client.cookies.clear()
    assert client.post("/api/auth/login", json={"email": email, "password": PW}).status_code == 401        # attacker's password dead
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {attacker_token}"}).status_code == 401  # session revoked


def test_inactive_account_cannot_sign_in():
    r, email, sub = _login_as()
    db = database.SessionLocal()
    try:
        db.query(User).filter(User.email == email).update({"is_active": False})
        db.commit()
    finally:
        db.close()
    r2, _, _ = _login_as(email=email, sub=sub)
    assert r2.headers["location"] == "/login?error=google_disabled" and _me().status_code == 401


def test_google_only_accounts_must_set_a_password_before_destructive_actions():
    r, email, _ = _login_as()
    token = auth_token_for(email)
    h = {"Authorization": f"Bearer {token}"}
    cp = client.post("/api/auth/change-password", json={"current_password": "x", "new_password": "N3wStrongPass!"}, headers=h)
    assert cp.status_code == 400 and "Google" in cp.json()["detail"]
    dl = client.post("/api/account/delete", json={"password": "x", "confirm": "DELETE"}, headers=h)
    assert dl.status_code == 400 and "Forgot password" in dl.json()["detail"]
    # set a password through the normal reset flow, then deletion works
    db = database.SessionLocal()
    try:
        u = db.query(User).filter(User.email == email).first()
        raw = auth_tokens.create_token(db, u, auth_tokens.PURPOSE_RESET, __import__("datetime").timedelta(minutes=30))
    finally:
        db.close()
    assert client.post("/api/auth/reset-password", json={"token": raw, "new_password": "BrandN3wPassw0rd"}).status_code == 200
    login = client.post("/api/auth/login", json={"email": email, "password": "BrandN3wPassw0rd"})
    assert login.status_code == 200
    h = {"Authorization": f"Bearer {login.json()['token']}"}
    assert client.post("/api/account/delete", json={"password": "BrandN3wPassw0rd", "confirm": "DELETE"}, headers=h).status_code == 200


def auth_token_for(email):
    db = database.SessionLocal()
    try:
        u = db.query(User).filter(User.email == email).first()
        return auth.create_user_token(u)
    finally:
        db.close()


def test_env_docs_and_migration_present():
    root = os.path.join(os.path.dirname(__file__), "..")
    assert "GOOGLE_CLIENT_ID" in open(os.path.join(root, ".env.example"), encoding="utf-8").read()
    versions = os.listdir(os.path.join(root, "alembic", "versions"))
    assert any("step14_google" in v for v in versions)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 14 tests passed")
