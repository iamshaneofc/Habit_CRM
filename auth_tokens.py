"""
One-time, expiring tokens for password reset and email verification.

Only a SHA-256 hash is stored, so a database leak does not expose usable links.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from models import AuthToken, User

PURPOSE_RESET = "password_reset"
PURPOSE_VERIFY = "email_verify"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def create_token(db: Session, user: User, purpose: str, ttl: timedelta) -> str:
    """Creates a token (invalidating older unused ones of the same purpose) and returns the raw value."""
    now = _now()
    db.query(AuthToken).filter(
        AuthToken.user_id == user.id, AuthToken.purpose == purpose, AuthToken.used_at.is_(None)
    ).update({"used_at": now}, synchronize_session=False)
    raw = secrets.token_urlsafe(32)
    db.add(AuthToken(user_id=user.id, purpose=purpose, token_hash=_hash(raw), expires_at=now + ttl, created_at=now))
    db.commit()
    return raw


def peek_token(db: Session, raw: str, purpose: str) -> Optional[User]:
    """Returns the token's user if the token is currently valid, without using it up."""
    if not raw or len(raw) > 200:
        return None
    row = db.query(AuthToken).filter(AuthToken.token_hash == _hash(raw), AuthToken.purpose == purpose).first()
    if row is None or row.used_at is not None or row.expires_at < _now():
        return None
    return db.query(User).filter(User.id == row.user_id, User.is_active == True).first()  # noqa: E712


def consume_token(db: Session, raw: str, purpose: str) -> Optional[User]:
    """Atomically marks a valid token as used and returns its user, or None if invalid/expired/used."""
    if not raw or len(raw) > 200:
        return None
    now = _now()
    row = db.query(AuthToken).filter(AuthToken.token_hash == _hash(raw), AuthToken.purpose == purpose).first()
    if row is None or row.used_at is not None or row.expires_at < now:
        return None
    # Conditional UPDATE guarantees single use even under concurrent requests.
    claimed = db.query(AuthToken).filter(AuthToken.id == row.id, AuthToken.used_at.is_(None)).update(
        {"used_at": now}, synchronize_session=False
    )
    db.commit()
    if claimed != 1:
        return None
    return db.query(User).filter(User.id == row.user_id, User.is_active == True).first()  # noqa: E712
