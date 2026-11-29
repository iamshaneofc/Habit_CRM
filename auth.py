"""
Authentication & Session Management Service for Habit CRM
"""
import os
from datetime import datetime, timedelta, timezone
from typing import Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

import logging

import database
import timeutil
from config import config
from database import get_db
from models import User, RateLimitEvent

logger = logging.getLogger("habit_crm.auth")

# JWT Settings
JWT_SECRET = config.SECRET_KEY
JWT_ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_DAYS = 7
SESSION_COOKIE_NAME = "habit_crm_session"

security = HTTPBearer(auto_error=False)

def hash_password(password: str) -> str:
    """Hashes a password with bcrypt and a unique salt."""
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verifies a plain password against the stored bcrypt hash."""
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), hashed_password.encode("utf-8"))
    except Exception:
        return False

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Creates a signed JWT token with an expiration time."""
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (expires_delta or timedelta(days=ACCESS_TOKEN_EXPIRE_DAYS))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, JWT_SECRET, algorithm=JWT_ALGORITHM)

def create_user_token(user: User, expires_delta: Optional[timedelta] = None) -> str:
    """Issues a session token bound to the user's current token_version (enables revocation)."""
    return create_access_token(
        {"sub": str(user.id), "email": user.email, "tv": int(user.token_version or 0)},
        expires_delta,
    )

def create_purpose_token(user: User, purpose: str, days: int = 30) -> str:
    """Signed, expiring token for one specific purpose (e.g. unsubscribe). Not usable as a session."""
    return create_access_token({"sub": str(user.id), "purpose": purpose}, timedelta(days=days))

def verify_purpose_token(token: str, purpose: str) -> Optional[int]:
    """Returns the user id if `token` is a valid, unexpired token for `purpose`, else None."""
    payload = decode_access_token(token or "")
    if not payload or payload.get("purpose") != purpose:
        return None
    try:
        return int(payload.get("sub"))
    except (TypeError, ValueError):
        return None

def decode_access_token(token: str) -> Optional[dict]:
    """Decodes and validates a signed JWT token."""
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return payload
    except (jwt.PyJWTError, Exception):
        return None

def extract_token(request: Request, auth_header: Optional[HTTPAuthorizationCredentials] = None) -> Optional[str]:
    """Extracts JWT token from Authorization header or HTTP-only session cookie."""
    if auth_header and auth_header.credentials:
        return auth_header.credentials
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token
    return None

async def get_current_user_optional(
    request: Request,
    auth_header: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db)
) -> Optional[User]:
    """Returns the authenticated user or None if unauthenticated."""
    token = extract_token(request, auth_header)
    if not token:
        return None

    payload = decode_access_token(token)
    if not payload or "sub" not in payload or "purpose" in payload:
        return None  # purpose tokens (unsubscribe links, ...) are never valid sessions

    user_id = payload.get("sub")
    try:
        user_id = int(user_id)
    except (ValueError, TypeError):
        return None

    user = db.query(User).filter(User.id == user_id, User.is_active == True).first()
    if user is None:
        return None
    # Revocation: tokens issued before the last token_version bump are rejected.
    # Tokens without a "tv" claim are treated as version 0.
    try:
        token_version = int(payload.get("tv", 0))
    except (ValueError, TypeError):
        return None
    if token_version != int(user.token_version or 0):
        return None
    # Bind the user's timezone so every "today" computed during this request is theirs.
    # (This dependency is async so the ContextVar is set in the request's own context.)
    timeutil.set_request_timezone(user.timezone)
    return user

async def get_current_user(
    request: Request,
    auth_header: Optional[HTTPAuthorizationCredentials] = Depends(security),
    db: Session = Depends(get_db)
) -> User:
    """FastAPI dependency: Enforces that the request has a valid authenticated user."""
    user = await get_current_user_optional(request, auth_header, db)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Please sign in.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user

def get_verified_user(user: User = Depends(get_current_user)) -> User:
    """FastAPI dependency for features that need a confirmed email address (e.g. reminders)."""
    if not user.email_verified:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Please verify your email address first.")
    return user

# ========================================================
# Password policy
# ========================================================
MIN_PASSWORD_LENGTH = 8
MAX_PASSWORD_BYTES = 72  # bcrypt silently truncates / rejects anything longer
_COMMON_PASSWORDS = {
    "password", "password1", "password12", "password123", "12345678", "123456789", "1234567890",
    "qwerty123", "qwertyuiop", "iloveyou", "11111111", "abc12345", "welcome1", "letmein123",
    "admin123", "football1", "baseball1", "monkey123", "dragon123", "changeme",
}

def validate_password_strength(password: str, email: Optional[str] = None) -> Optional[str]:
    """Returns a human-readable problem description, or None if the password is acceptable."""
    if len(password) < MIN_PASSWORD_LENGTH:
        return f"Password must be at least {MIN_PASSWORD_LENGTH} characters long."
    if len(password.encode("utf-8")) > MAX_PASSWORD_BYTES:
        return f"Password must be at most {MAX_PASSWORD_BYTES} bytes long."
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        return "Password must contain at least one letter and one number."
    lowered = password.lower()
    if lowered in _COMMON_PASSWORDS:
        return "That password is too common. Please choose a less predictable one."
    if email and lowered == email.lower().strip():
        return "Password must not be the same as your email address."
    return None

# ========================================================
# Account lockout (per account, complements the per-IP rate limit)
# ========================================================
MAX_FAILED_LOGINS = 5
LOCKOUT_MINUTES = 15

def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)

def ensure_not_locked(user: User) -> None:
    """Raises 429 if the account is temporarily locked."""
    if user.locked_until and user.locked_until > _utcnow_naive():
        minutes = max(1, int((user.locked_until - _utcnow_naive()).total_seconds() // 60) + 1)
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed sign-in attempts. Try again in about {minutes} minute(s) or reset your password.",
        )

def record_failed_login(db: Session, user: User) -> None:
    user.failed_login_count = int(user.failed_login_count or 0) + 1
    if user.failed_login_count >= MAX_FAILED_LOGINS:
        user.locked_until = _utcnow_naive() + timedelta(minutes=LOCKOUT_MINUTES)
        user.failed_login_count = 0
    db.commit()

def record_successful_login(db: Session, user: User) -> None:
    if user.failed_login_count or user.locked_until:
        user.failed_login_count = 0
        user.locked_until = None
        db.commit()

# ========================================================
# Rate limiting for abuse prevention (stored in the database)
# ========================================================
def get_client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"

def check_rate_limit(request: Request, action: str = "auth", max_attempts: int = 15,
                     window_seconds: int = 60, identifier: Optional[str] = None):
    """
    Enforces rate limiting (per client IP unless `identifier` is given) for sensitive endpoints.
    Counters live in the `rate_limit_events` table, so they survive restarts and are shared by all
    workers/instances. Raises HTTPException(429) when exceeded. Fails open (and logs) if the
    database is unavailable, so a DB blip cannot lock everybody out.
    Set RATE_LIMIT_DISABLED=1 to turn limiting off (used by the automated test runner only).
    """
    if os.getenv("RATE_LIMIT_DISABLED") == "1":
        return
    ident = (identifier or get_client_ip(request))[:120]
    now = _utcnow_naive()
    cutoff = now - timedelta(seconds=window_seconds)
    db = database.SessionLocal()
    try:
        db.query(RateLimitEvent).filter(
            RateLimitEvent.action == action,
            RateLimitEvent.identifier == ident,
            RateLimitEvent.created_at < cutoff,
        ).delete(synchronize_session=False)
        count = db.query(RateLimitEvent).filter(
            RateLimitEvent.action == action,
            RateLimitEvent.identifier == ident,
            RateLimitEvent.created_at >= cutoff,
        ).count()
        if count >= max_attempts:
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many {action} attempts. Please wait a minute before trying again."
            )
        db.add(RateLimitEvent(action=action, identifier=ident, created_at=now))
        db.commit()
    except HTTPException:
        raise
    except Exception:
        db.rollback()
        logger.exception("Rate limiter unavailable; allowing request")
    finally:
        db.close()
