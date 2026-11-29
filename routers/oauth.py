"""'Continue with Google' endpoints."""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

import auth
import email_service
import google_auth
from auth import SESSION_COOKIE_NAME, check_rate_limit
from config import config
from database import get_db
from seed_data import seed_default_habits

logger = logging.getLogger("habit_crm.google")
router = APIRouter()


def _base_url(request: Request) -> str:
    return email_service.get_base_url(request)   # APP_BASE_URL (required in production)


def _fail(code: str) -> RedirectResponse:
    response = RedirectResponse(url=f"/login?error={code}", status_code=303)
    response.delete_cookie(google_auth.STATE_COOKIE)
    return response


@router.get("/auth/google/login", include_in_schema=False)
async def google_login(request: Request):
    if not google_auth.is_configured():
        raise HTTPException(status_code=404, detail="Not found")
    check_rate_limit(request, action="google_login", max_attempts=20, window_seconds=60)
    try:
        base = _base_url(request)
    except RuntimeError:
        logger.error("Google sign-in unavailable: APP_BASE_URL is not configured")
        return _fail("google_failed")
    url, cookie = google_auth.start(base)
    response = RedirectResponse(url=url, status_code=303)
    response.set_cookie(google_auth.STATE_COOKIE, cookie, max_age=google_auth.STATE_TTL_SECONDS, httponly=True,
                        samesite="lax", secure=config.is_production())
    return response


@router.get("/auth/google/callback", include_in_schema=False)
async def google_callback(request: Request, code: str = "", state: str = "", error: str = "",
                          db: Session = Depends(get_db)):
    if not google_auth.is_configured():
        raise HTTPException(status_code=404, detail="Not found")
    check_rate_limit(request, action="google_callback", max_attempts=20, window_seconds=60)
    if error or not code:
        return _fail("google_failed")
    try:
        claims = google_auth.fetch_claims(code, state, request.cookies.get(google_auth.STATE_COOKIE), _base_url(request))
        user, created = google_auth.find_or_create_user(db, claims)
    except google_auth.GoogleAuthError as exc:
        logger.warning("Google sign-in rejected: %s", exc)
        return _fail(exc.code)
    except RuntimeError:
        logger.error("Google sign-in unavailable: APP_BASE_URL is not configured")
        return _fail("google_failed")

    if created:
        seed_default_habits(db, force=False, seed_sample_logs=True, user_id=user.id)
    response = RedirectResponse(url="/onboarding" if created else "/", status_code=303)
    response.delete_cookie(google_auth.STATE_COOKIE)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=auth.create_user_token(user),
        httponly=True,
        samesite="lax",
        secure=config.is_production(),
        max_age=7 * 24 * 3600,
    )
    return response
