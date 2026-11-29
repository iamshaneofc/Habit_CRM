"""
"Continue with Google" (OpenID Connect authorization-code flow with PKCE).

Enabled only when GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are set. Security properties:
  * `state` (CSRF) and `nonce` (replay) are bound to the browser by a short-lived, signed, HTTP-only cookie
  * PKCE (S256) protects the authorization code
  * the ID token is read from Google's token endpoint over verified TLS (the OIDC-sanctioned case where the
    signature check can be skipped); issuer, audience, expiry, nonce and verified-email claims are all enforced
  * an existing *unverified* password account with the same email is neutralised (password rotated, sessions revoked)
    before it is linked, so an attacker who pre-registered a victim's email cannot keep access
"""
import base64
import hashlib
import hmac
import logging
import os
import secrets
import time
from typing import Dict, Optional, Tuple
from urllib.parse import urlencode

import jwt
import requests
from sqlalchemy.orm import Session

import auth
from config import config
from models import User

logger = logging.getLogger("habit_crm.google")

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
ISSUERS = ("https://accounts.google.com", "accounts.google.com")
STATE_COOKIE = "habit_crm_oauth"
STATE_TTL_SECONDS = 600
ERROR_CODES = {"google_failed": "Google sign-in failed. Please try again.",
               "google_unverified": "Your Google email address is not verified, so we can't use it to sign you in.",
               "google_disabled": "This account has been deactivated."}


class GoogleAuthError(Exception):
    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = code


def is_configured() -> bool:
    return bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET"))


def redirect_uri(base_url: str) -> str:
    return f"{base_url.rstrip('/')}/auth/google/callback"


def _pkce_pair() -> Tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def start(base_url: str) -> Tuple[str, str]:
    """Returns (authorization_url, signed_cookie_value) for a new sign-in attempt."""
    state, nonce = secrets.token_urlsafe(24), secrets.token_urlsafe(24)
    verifier, challenge = _pkce_pair()
    params = {
        "client_id": os.environ["GOOGLE_CLIENT_ID"],
        "redirect_uri": redirect_uri(base_url),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    cookie = jwt.encode({"st": state, "no": nonce, "cv": verifier, "purpose": "google_oauth",
                         "exp": int(time.time()) + STATE_TTL_SECONDS}, config.SECRET_KEY, algorithm="HS256")
    return f"{AUTH_URL}?{urlencode(params)}", cookie


def _read_cookie(cookie_value: Optional[str]) -> Dict:
    try:
        data = jwt.decode(cookie_value or "", config.SECRET_KEY, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise GoogleAuthError("google_failed", "missing or expired oauth cookie")
    if data.get("purpose") != "google_oauth":
        raise GoogleAuthError("google_failed", "wrong cookie purpose")
    return data


def fetch_claims(code: str, state: str, cookie_value: Optional[str], base_url: str) -> Dict:
    """Validates state, exchanges the code and returns the verified ID-token claims."""
    saved = _read_cookie(cookie_value)
    if not state or not hmac.compare_digest(state.encode(), saved["st"].encode()):
        raise GoogleAuthError("google_failed", "state mismatch")
    try:
        resp = requests.post(TOKEN_URL, data={
            "code": code,
            "client_id": os.environ["GOOGLE_CLIENT_ID"],
            "client_secret": os.environ["GOOGLE_CLIENT_SECRET"],
            "redirect_uri": redirect_uri(base_url),
            "grant_type": "authorization_code",
            "code_verifier": saved["cv"],
        }, timeout=10)
    except requests.RequestException as exc:
        raise GoogleAuthError("google_failed", f"token request failed: {type(exc).__name__}")
    if resp.status_code != 200:
        raise GoogleAuthError("google_failed", f"token endpoint returned {resp.status_code}")
    try:
        id_token = resp.json()["id_token"]
        # Signature check intentionally skipped: token came straight from Google over verified TLS (OIDC Core 3.1.3.7).
        claims = jwt.decode(id_token, options={"verify_signature": False, "verify_exp": False, "verify_aud": False})
    except Exception:
        raise GoogleAuthError("google_failed", "unreadable id_token")

    now = time.time()
    if claims.get("iss") not in ISSUERS:
        raise GoogleAuthError("google_failed", "bad issuer")
    aud = claims.get("aud")
    if os.environ["GOOGLE_CLIENT_ID"] not in (aud if isinstance(aud, list) else [aud]):
        raise GoogleAuthError("google_failed", "bad audience")
    if float(claims.get("exp", 0)) < now - 30:
        raise GoogleAuthError("google_failed", "expired id_token")
    if not hmac.compare_digest(str(claims.get("nonce", "")).encode(), saved["no"].encode()):
        raise GoogleAuthError("google_failed", "nonce mismatch")
    if not claims.get("sub") or not claims.get("email"):
        raise GoogleAuthError("google_failed", "missing sub/email")
    if claims.get("email_verified") not in (True, "true"):
        raise GoogleAuthError("google_unverified", "email not verified by Google")
    return claims


def find_or_create_user(db: Session, claims: Dict) -> Tuple[User, bool]:
    """Returns (user, created). Links by Google `sub`, else by verified email, else creates an account."""
    sub = str(claims["sub"])
    email = str(claims["email"]).lower().strip()

    user = db.query(User).filter(User.google_sub == sub).first()
    if user:
        return _ensure_active(user), False

    user = db.query(User).filter(User.email == email).first()
    if user:
        _ensure_active(user)
        if not user.email_verified:
            # Someone may have pre-registered this address with a password only they know. Google has proved the
            # real owner controls it, so lock out whatever credentials existed before linking.
            user.hashed_password = auth.hash_password(secrets.token_urlsafe(32))
            user.password_set = False
            user.token_version = int(user.token_version or 0) + 1
            user.email_verified = True
            user.email_verified_at = auth._utcnow_naive()
        user.google_sub = sub
        db.commit()
        return user, False

    user = User(
        email=email,
        hashed_password=auth.hash_password(secrets.token_urlsafe(32)),  # unusable until the user sets one via "forgot password"
        password_set=False,
        full_name=(claims.get("name") or "").strip()[:100] or None,
        google_sub=sub,
        email_verified=True,
        email_verified_at=auth._utcnow_naive(),
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user, True


def _ensure_active(user: User) -> User:
    if not user.is_active:
        raise GoogleAuthError("google_disabled", "inactive account")
    return user
