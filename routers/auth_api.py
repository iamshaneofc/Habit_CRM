"""Authentication API: register, login, logout, sessions, demo account."""
from datetime import timedelta

import timeutil

from fastapi import BackgroundTasks, Depends, Request, HTTPException, APIRouter
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from config import config
from database import get_db
from models import User
import auth
from auth import get_current_user, SESSION_COOKIE_NAME, check_rate_limit
from seed_data import seed_default_habits
import auth_tokens
import email_service
from schemas import LoginRequest, RegisterRequest, ForgotPasswordRequest, ResetPasswordRequest, VerifyEmailRequest

router = APIRouter()

# ========================================================
# REST API Endpoints: Authentication
# ========================================================
VERIFY_TOKEN_TTL = timedelta(hours=48)

def _send_verification_email(to: str, link: str) -> None:
    email_service.send_verification_email(to, link, int(VERIFY_TOKEN_TTL.total_seconds() // 3600))

def _queue_verification_email(request: Request, db: Session, user: User, background: BackgroundTasks) -> bool:
    """Creates a verification token and queues the email. Never raises (registration must not fail on email problems)."""
    try:
        raw = auth_tokens.create_token(db, user, auth_tokens.PURPOSE_VERIFY, VERIFY_TOKEN_TTL)
        link = f"{email_service.get_base_url(request)}/verify-email?token={raw}"
        background.add_task(_send_verification_email, user.email, link)
        return True
    except Exception:
        import logging
        logging.getLogger("habit_crm").exception("Could not queue verification email for user %s", user.id)
        return False

@router.post("/api/auth/register")
async def register_api(request: Request, payload: RegisterRequest, background: BackgroundTasks,
                       db: Session = Depends(get_db)):
    """Registers a new user account with rate limit protection."""
    check_rate_limit(request, action="register", max_attempts=10, window_seconds=60)

    clean_email = payload.email.lower().strip()
    existing = db.query(User).filter(User.email == clean_email).first()
    if existing:
        raise HTTPException(status_code=400, detail="An account with this email already exists.")

    user = User(
        email=clean_email,
        hashed_password=auth.hash_password(payload.password),
        full_name=payload.full_name.strip() if payload.full_name else None,
        timezone=timeutil.normalize_timezone(payload.timezone),
        is_active=True
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # Seed initial default habits for the new user
    seed_default_habits(db, force=False, seed_sample_logs=True, user_id=user.id)

    _queue_verification_email(request, db, user, background)

    token = auth.create_user_token(user)
    response = JSONResponse({
        "success": True,
        "message": "Account created successfully.",
        "token": token,
        "user": user.to_dict()
    })
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=config.is_production(),
        max_age=7 * 24 * 3600
    )
    return response

@router.post("/api/auth/login")
async def login_api(request: Request, payload: LoginRequest, db: Session = Depends(get_db)):
    """Authenticates a user and issues an HTTP-only session cookie and JWT with brute-force rate limit protection."""
    check_rate_limit(request, action="login", max_attempts=15, window_seconds=60)

    clean_email = payload.email.lower().strip()
    user = db.query(User).filter(User.email == clean_email).first()
    if user:
        auth.ensure_not_locked(user)
    if not user or not auth.verify_password(payload.password, user.hashed_password):
        if user:
            auth.record_failed_login(db, user)
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="Account is deactivated.")
    auth.record_successful_login(db, user)

    token = auth.create_user_token(user)
    response = JSONResponse({
        "success": True,
        "message": "Signed in successfully.",
        "token": token,
        "user": user.to_dict()
    })
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=config.is_production(),
        max_age=7 * 24 * 3600
    )
    return response

@router.post("/api/auth/logout")
async def logout_api():
    """Clears the session cookie."""
    response = JSONResponse({"success": True, "message": "Signed out successfully."})
    response.delete_cookie(SESSION_COOKIE_NAME)
    return response

def _set_session_cookie(response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=config.is_production(),
        max_age=7 * 24 * 3600
    )

@router.post("/api/auth/logout-all")
async def logout_all_api(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Signs the user out on every device by revoking all previously issued tokens."""
    current_user.token_version = int(current_user.token_version or 0) + 1
    db.commit()
    response = JSONResponse({"success": True, "message": "Signed out on all devices."})
    response.delete_cookie(SESSION_COOKIE_NAME)
    return response

class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=1, max_length=256)

@router.post("/api/auth/change-password")
async def change_password_api(request: Request, payload: ChangePasswordRequest,
                              current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Changes the password, revokes all other sessions and keeps this one signed in."""
    check_rate_limit(request, action="change_password", max_attempts=10, window_seconds=60,
                     identifier=f"user:{current_user.id}")
    if current_user.email == "demo@habitcrm.com":
        raise HTTPException(status_code=403, detail="The demo account's password cannot be changed.")
    if not current_user.password_set:
        raise HTTPException(status_code=400, detail="Your account signs in with Google. Use 'Forgot password' on the sign-in page to set a password.")
    if not auth.verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")
    problem = auth.validate_password_strength(payload.new_password, current_user.email)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    current_user.hashed_password = auth.hash_password(payload.new_password)
    current_user.token_version = int(current_user.token_version or 0) + 1
    db.commit()
    token = auth.create_user_token(current_user)
    response = JSONResponse({"success": True, "message": "Password updated. Other devices were signed out.", "token": token})
    _set_session_cookie(response, token)
    return response

@router.get("/api/auth/me")
async def get_me(current_user: User = Depends(get_current_user)):
    """Returns details for the currently authenticated user."""
    return {"success": True, "user": current_user.to_dict()}

@router.post("/api/auth/demo-login")
async def demo_login_api(request: Request, db: Session = Depends(get_db)):
    """
    Authenticates into the rich showcase demo account with full features.
    Issues an HTTP-only session cookie and JWT.
    """
    check_rate_limit(request, action="demo_login", max_attempts=30, window_seconds=60)
    from seed_data import ensure_demo_user_seeded
    demo_user = ensure_demo_user_seeded(db)

    token = auth.create_user_token(demo_user)
    response = JSONResponse({
        "success": True,
        "message": "Demo mode activated with full account features.",
        "token": token,
        "user": demo_user.to_dict()
    })
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=config.is_production(),
        max_age=7 * 24 * 3600
    )
    return response

@router.get("/demo-login")
async def demo_login_get(request: Request, db: Session = Depends(get_db)):
    """Direct URL access to instantly activate demo session and redirect to dashboard."""
    from seed_data import ensure_demo_user_seeded
    demo_user = ensure_demo_user_seeded(db)
    token = auth.create_user_token(demo_user)
    response = RedirectResponse(url="/", status_code=303)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=config.is_production(),
        max_age=7 * 24 * 3600
    )
    return response

@router.post("/api/auth/reset-demo")
async def reset_demo_api(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Resets the demo account's sample logs and streaks back to the pristine showcase state."""
    if current_user.email != "demo@habitcrm.com":
        raise HTTPException(status_code=403, detail="Reset is only available for demo account.")
    from seed_data import ensure_demo_user_seeded
    ensure_demo_user_seeded(db, force_refresh_logs=True)
    return JSONResponse({"success": True, "message": "Demo data reset successfully to pristine state."})

# ========================================================
# Password reset
# ========================================================
RESET_TOKEN_TTL = timedelta(minutes=30)
GENERIC_FORGOT_MESSAGE = "If an account exists for that email, a password reset link has been sent."
DEMO_EMAIL = "demo@habitcrm.com"

def _send_reset_email(to: str, link: str) -> None:
    email_service.send_password_reset_email(to, link, int(RESET_TOKEN_TTL.total_seconds() // 60))

@router.post("/api/auth/forgot-password")
async def forgot_password_api(request: Request, payload: ForgotPasswordRequest,
                              background: BackgroundTasks, db: Session = Depends(get_db)):
    """
    Emails a single-use reset link. Always answers with the same message so the endpoint cannot be
    used to discover which emails are registered. Limited per IP and per target address.
    """
    clean_email = payload.email.lower().strip()
    check_rate_limit(request, action="forgot_password", max_attempts=5, window_seconds=60)
    check_rate_limit(request, action="forgot_password_email", max_attempts=3, window_seconds=3600,
                     identifier=clean_email)

    user = db.query(User).filter(User.email == clean_email, User.is_active == True).first()  # noqa: E712
    if user and user.email != DEMO_EMAIL:
        raw = auth_tokens.create_token(db, user, auth_tokens.PURPOSE_RESET, RESET_TOKEN_TTL)
        try:
            link = f"{email_service.get_base_url(request)}/reset-password?token={raw}"
            background.add_task(_send_reset_email, user.email, link)
        except RuntimeError:
            # Misconfiguration (no APP_BASE_URL in production): log it, keep the response generic.
            import logging
            logging.getLogger("habit_crm").error("Password reset requested but APP_BASE_URL is not configured")
    return {"success": True, "message": GENERIC_FORGOT_MESSAGE}

@router.post("/api/auth/reset-password")
async def reset_password_api(request: Request, payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    """Sets a new password using a valid reset token, and signs out every existing session."""
    check_rate_limit(request, action="reset_password", max_attempts=10, window_seconds=60)
    invalid_link = HTTPException(status_code=400, detail="This reset link is invalid or has expired. Please request a new one.")
    candidate = auth_tokens.peek_token(db, payload.token, auth_tokens.PURPOSE_RESET)
    if candidate is None:
        raise invalid_link
    # Validate the password before consuming the token, so a weak-password typo does not burn the link.
    problem = auth.validate_password_strength(payload.new_password, candidate.email)
    if problem:
        raise HTTPException(status_code=422, detail=problem)
    user = auth_tokens.consume_token(db, payload.token, auth_tokens.PURPOSE_RESET)
    if user is None:
        raise invalid_link

    user.hashed_password = auth.hash_password(payload.new_password)
    user.password_set = True
    user.token_version = int(user.token_version or 0) + 1
    user.failed_login_count = 0
    user.locked_until = None
    db.commit()
    return {"success": True, "message": "Password updated. You can now sign in with your new password."}

# ========================================================
# Email verification
# ========================================================
@router.post("/api/auth/verify-email")
async def verify_email_api(request: Request, payload: VerifyEmailRequest, db: Session = Depends(get_db)):
    """Confirms an email address from the emailed link. Works whether or not the user is signed in."""
    check_rate_limit(request, action="verify_email", max_attempts=20, window_seconds=60)
    user = auth_tokens.consume_token(db, payload.token, auth_tokens.PURPOSE_VERIFY)
    if user is None:
        raise HTTPException(status_code=400, detail="This verification link is invalid or has expired. Sign in and request a new one.")
    if not user.email_verified:
        user.email_verified = True
        user.email_verified_at = auth._utcnow_naive()
        db.commit()
    return {"success": True, "message": "Email confirmed. Thank you!"}

@router.post("/api/auth/resend-verification")
async def resend_verification_api(request: Request, background: BackgroundTasks,
                                  current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Sends a fresh verification link to the signed-in user (max 3 per hour)."""
    check_rate_limit(request, action="resend_verification", max_attempts=3, window_seconds=3600,
                     identifier=f"user:{current_user.id}")
    if current_user.email_verified:
        return {"success": True, "message": "Your email is already verified."}
    if not _queue_verification_email(request, db, current_user, background):
        raise HTTPException(status_code=503, detail="Email delivery is not configured right now. Please try again later.")
    return {"success": True, "message": "Verification email sent. Check your inbox."}
