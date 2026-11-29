import os
from datetime import date, datetime
from typing import Optional, List, Union, Any, Dict
from contextlib import asynccontextmanager

from fastapi import FastAPI, Depends, Request, HTTPException, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field, field_validator, model_validator
import re
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

import logging
from config import config
config.validate_production()
import database
from database import Base, get_db, check_and_stabilize_db
from models import Habit, HabitLog, User, Note
import auth
from auth import get_current_user, get_current_user_optional, SESSION_COOKIE_NAME, check_rate_limit
from seed_data import seed_default_habits
import services
from catalog import CATALOG_CATEGORIES, DOMAIN_CATALOG

from observability import setup_logging, init_sentry, RequestLoggingMiddleware
setup_logging()
init_sentry()
logger = logging.getLogger("habit_crm")

# Setup database on startup
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Verify and stabilize connection before creating tables
    try:
        ok, status = check_and_stabilize_db()
        if not ok:
            logger.warning("Database connection failed on startup: %s", status)
        else:
            try:
                # Ensure tables exist and any columns added since the DB was created are present
                Base.metadata.create_all(bind=database.engine)
                database.upgrade_schema(database.engine)
                # Seed default 10 habits if table is empty
                db = database.SessionLocal()
                try:
                    seed_default_habits(db, force=False, seed_sample_logs=True)
                finally:
                    db.close()
            except Exception as e:
                logger.exception("Database initialization failed: %s", e)
    except Exception as e:
        logger.exception("Lifespan database setup encountered an error: %s", e)
    yield

from starlette.middleware import Middleware
from starlette.types import ASGIApp, Scope, Receive, Send

# ASGI middleware to normalize paths when deployed with Vercel rewrites (e.g., /api/index.py/login -> /login)
class VercelPathNormalizer:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope.get("type") in ("http", "websocket"):
            path = scope.get("path", "/")
            for prefix in ("/api/index.py", "/api/index"):
                if path.startswith(prefix):
                    new_path = path[len(prefix):]
                    scope["path"] = new_path if new_path.startswith("/") else ("/" + new_path)
                    break
        await self.app(scope, receive, send)

app = FastAPI(
    title="Habit CRM - Habit Tracking System",
    description="Python Habit Tracker with AWS RDS support, interactive weekly Monday-Sunday tracking and analytics",
    version="1.0.0",
    lifespan=lifespan,
    middleware=[Middleware(VercelPathNormalizer), Middleware(RequestLoggingMiddleware)]
)

# CORS Middleware (Supports Vercel / external frontends connecting to Render)
# Only explicitly configured origins (CORS_ORIGINS env) may make credentialed cross-origin calls.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# CSRF defence: state-changing requests must come from this site (or an allowed CORS origin).
# Browsers always attach Origin to cross-site POST/PUT/PATCH/DELETE, so a mismatch is a forged request.
# Non-browser clients (curl, API clients, tests) send no Origin and are unaffected; they do not
# ride on ambient cookies the way a browser does.
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

@app.middleware("http")
async def csrf_origin_check(request: Request, call_next):
    if request.method in _UNSAFE_METHODS:
        origin = request.headers.get("origin")
        if origin:
            from urllib.parse import urlparse
            origin_host = urlparse(origin).netloc.lower()
            allowed_hosts = {request.headers.get("host", "").lower(),
                             request.headers.get("x-forwarded-host", "").lower()}
            if origin_host not in allowed_hosts and origin not in config.CORS_ORIGINS:
                return JSONResponse(status_code=403, content={"detail": "Cross-site request blocked."})
        elif request.headers.get("sec-fetch-site", "").lower() == "cross-site":
            return JSONResponse(status_code=403, content={"detail": "Cross-site request blocked."})
    return await call_next(request)

# Security Headers Middleware
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response

# Auth forms show `detail` directly, so give them a readable string instead of pydantic's error list.
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler

@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    if request.url.path.startswith("/api/auth/"):
        first = exc.errors()[0] if exc.errors() else {}
        message = str(first.get("msg", "Invalid input.")).removeprefix("Value error, ")
        return JSONResponse(status_code=422, content={"detail": message})
    return await request_validation_exception_handler(request, exc)

# Global exception handler: full diagnostics in development, generic message in production.
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    import traceback
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    if config.is_production():
        return JSONResponse(status_code=500, content={"error": "Internal server error"})
    return JSONResponse(
        status_code=500,
        content={
            "error": str(exc),
            "type": type(exc).__name__,
            "traceback": traceback.format_exc().splitlines()
        }
    )

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")

# Ensure directories exist
try:
    os.makedirs(os.path.join(STATIC_DIR, "css"), exist_ok=True)
    os.makedirs(os.path.join(STATIC_DIR, "js"), exist_ok=True)
    os.makedirs(TEMPLATES_DIR, exist_ok=True)
except OSError:
    pass

if os.path.exists(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
templates = Jinja2Templates(directory=TEMPLATES_DIR if os.path.exists(TEMPLATES_DIR) else "templates")

def render_template(request: Request, name: str, context: Optional[dict] = None, status_code: int = 200) -> HTMLResponse:
    ctx = context or {}
    ctx["request"] = request
    try:
        return templates.TemplateResponse(request=request, name=name, context=ctx, status_code=status_code)
    except TypeError:
        return templates.TemplateResponse(name, ctx, status_code=status_code)

# ========================================================
# Pydantic Schemas for API Requests
# ========================================================
class LoginRequest(BaseModel):
    email: str
    password: str

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, v: str) -> str:
        clean = v.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", clean):
            raise ValueError("Invalid email format.")
        return clean

class RegisterRequest(BaseModel):
    email: str
    password: str = Field(..., min_length=1, max_length=256)
    full_name: Optional[str] = None

    @model_validator(mode="after")
    def validate_password_policy(self):
        problem = auth.validate_password_strength(self.password, self.email)
        if problem:
            raise ValueError(problem)
        return self

    @field_validator("email")
    @classmethod
    def validate_email_format(cls, v: str) -> str:
        clean = v.strip().lower()
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", clean):
            raise ValueError("Invalid email format.")
        return clean

class ToggleRequest(BaseModel):
    habit_id: int
    date: str  # YYYY-MM-DD
    notes: Optional[str] = None
    value: Optional[int] = None

class SelectedDomainItem(BaseModel):
    name: str
    category: str
    icon: Optional[str] = "🎯"
    color: Optional[str] = "#10b981"
    subtopics: List[str] = Field(default_factory=list)

class OnboardingCompleteRequest(BaseModel):
    display_name: str
    profession: Optional[str] = None
    bio: Optional[str] = None
    domains: List[SelectedDomainItem] = Field(..., min_length=1, max_length=10)

class HabitLogNoteRequest(BaseModel):
    habit_id: int
    date: str  # YYYY-MM-DD
    notes: Optional[str] = Field(None, max_length=255)

class HabitCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    category: str = Field("General", max_length=50)
    description: Optional[str] = Field(None, max_length=255)
    icon: Optional[str] = Field("🎯", max_length=10)
    color: Optional[str] = Field("#10b981", max_length=20)
    daily_target: Optional[int] = Field(1, ge=1, le=100)
    display_order: Optional[int] = 0

class HabitUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    category: Optional[str] = Field(None, max_length=50)
    description: Optional[str] = Field(None, max_length=255)
    icon: Optional[str] = Field(None, max_length=10)
    color: Optional[str] = Field(None, max_length=20)
    daily_target: Optional[int] = Field(None, ge=1, le=100)
    is_active: Optional[bool] = None
    display_order: Optional[int] = None

class NoteCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    content: Optional[str] = ""
    date: Optional[str] = None  # YYYY-MM-DD
    habit_id: Optional[int] = None
    tag: Optional[str] = None
    category: Optional[str] = "General"
    is_pinned: Optional[bool] = False

class NoteUpdateRequest(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    content: Optional[str] = None
    date: Optional[str] = None  # YYYY-MM-DD
    habit_id: Optional[int] = None
    tag: Optional[str] = None
    category: Optional[str] = None
    is_pinned: Optional[bool] = None

class SettingsUpdateRequest(BaseModel):
    display_name: Optional[str] = Field(None, max_length=100)
    profession: Optional[str] = Field(None, max_length=100)
    bio: Optional[str] = Field(None, max_length=255)
    timezone: Optional[str] = Field(None, max_length=50)
    daily_hour_target: Optional[Union[int, float]] = Field(None, ge=1, le=24)
    theme_preference: Optional[str] = Field(None, max_length=20)
    notifications_enabled: Optional[bool] = None

class WeeklyGoalsUpdateRequest(BaseModel):
    goals: Optional[List[Any]] = None
    weekly_goals: Optional[List[Any]] = None

# ========================================================
# Web Pages
# ========================================================
@app.get("/health/live")
async def health_live():
    """Liveness probe: the process is up (no dependencies checked)."""
    return {"status": "alive"}

@app.get("/health")
async def health_check():
    """Readiness probe: verifies the database is reachable. Returns 503 if it is not."""
    from sqlalchemy import text
    try:
        with database.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Health check: database unreachable")
        return JSONResponse(status_code=503, content={"status": "unhealthy", "database": "unreachable"})
    return {"status": "healthy", "service": "Focus OS", "version": app.version, "database": "ok"}

@app.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, current_user: Optional[User] = Depends(get_current_user_optional)):
    if current_user:
        return RedirectResponse(url="/", status_code=303)
    return render_template(request, "login.html")

@app.get("/register", response_class=HTMLResponse)
async def register_page(request: Request, current_user: Optional[User] = Depends(get_current_user_optional)):
    if current_user:
        return RedirectResponse(url="/", status_code=303)
    return render_template(request, "register.html")

@app.get("/logout")
async def logout_redirect():
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE_NAME)
    return response

@app.get("/onboarding", response_class=HTMLResponse)
async def onboarding_page(
    request: Request,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """Interactive 4-step onboarding wizard for Focus OS."""
    if not current_user:
        return RedirectResponse(url="/login", status_code=303)
    return render_template(request, "onboarding.html", {
        "current_user": current_user,
        "categories": CATALOG_CATEGORIES,
        "domains": DOMAIN_CATALOG
    })

@app.get("/monthly", response_class=HTMLResponse)
async def monthly_page(
    request: Request,
    year: Optional[int] = None,
    month: Optional[int] = None,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """Dedicated Monthly Tracker Page with calendar grid, breakdown, and monthly analytics."""
    if not current_user:
        return RedirectResponse(url="/login", status_code=303)

    today = date.today()
    y = year or today.year
    m = month or today.month

    # Auto-seed default habits for fresh user accounts
    user_habit_count = db.query(Habit).filter(Habit.user_id == current_user.id).count()
    if user_habit_count == 0:
        seed_default_habits(db, force=False, seed_sample_logs=True, user_id=current_user.id)

    monthly_data = services.get_monthly_tracker_data(db, user_id=current_user.id, year=y, month=m)

    prev_m = 12 if m == 1 else m - 1
    prev_y = y - 1 if m == 1 else y
    next_m = 1 if m == 12 else m + 1
    next_y = y + 1 if m == 12 else y

    months_list = [
        {"num": i, "name": datetime(2000, i, 1).strftime("%B"), "is_selected": i == m}
        for i in range(1, 13)
    ]
    years_list = list(range(today.year - 2, today.year + 3))

    return render_template(request, "monthly.html", {
        "current_user": current_user,
        "data": monthly_data,
        "current_year": y,
        "current_month": m,
        "month_name": datetime(2000, m, 1).strftime("%B"),
        "prev_year": prev_y,
        "prev_month": prev_m,
        "next_year": next_y,
        "next_month": next_m,
        "months_list": months_list,
        "years_list": years_list,
        "today_str": today.isoformat(),
        "today_display_str": today.strftime("%a, %b %d, %Y")
    })

@app.get("/notes", response_class=HTMLResponse)
async def notes_page(
    request: Request,
    date: Optional[str] = None,
    tag: Optional[str] = None,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """Dedicated Focus Notes & Reflection Page with date filtering and task domain tagging."""
    user_id = current_user.id if current_user else None
    today = datetime.now().date()

    parsed_date = None
    if date:
        try:
            parsed_date = datetime.strptime(date, "%Y-%m-%d").date()
        except ValueError:
            pass

    notes = services.get_notes(db, user_id=user_id, note_date=parsed_date, tag=tag, limit=200)
    meta = services.get_notes_tags_and_categories(db, user_id=user_id)

    # Get user's active habits for the tag-to-task dropdown
    habit_query = db.query(Habit).filter(Habit.is_active == True)
    if user_id is not None:
        habit_query = habit_query.filter(Habit.user_id == user_id)
    else:
        habit_query = habit_query.filter(Habit.user_id.is_(None))
    habits = habit_query.order_by(Habit.display_order).all()

    return render_template(request, "notes.html", {
        "current_user": current_user,
        "notes": [n.to_dict() for n in notes],
        "habits": [h.to_dict() for h in habits],
        "tags": meta["tags"],
        "categories": meta["categories"],
        "selected_date": date or "",
        "selected_tag": tag or "",
        "today_str": today.isoformat(),
        "today_display_str": today.strftime("%a, %b %d, %Y")
    })

@app.get("/", response_class=HTMLResponse)
async def dashboard_page(
    request: Request,
    week_date: Optional[str] = None,
    month: Optional[int] = None,
    year: Optional[int] = None,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """
    Main Habit Tracking Dashboard.
    Requires authentication; redirects unauthenticated visitors to /login.
    """
    if not current_user:
        return RedirectResponse(url="/login", status_code=303)

    today = date.today()
    target_dt = today

    if week_date:
        try:
            target_dt = date.fromisoformat(week_date)
        except ValueError:
            target_dt = today
    elif month and year:
        # Jump to first week of requested month
        try:
            target_dt = date(year, month, 1)
        except ValueError:
            target_dt = today

    current_year = target_dt.year
    current_month = target_dt.month

    # Auto-seed default habits for fresh user accounts
    user_habit_count = db.query(Habit).filter(Habit.user_id == current_user.id).count()
    if user_habit_count == 0:
        seed_default_habits(db, force=False, seed_sample_logs=True, user_id=current_user.id)

    grid = services.get_weekly_grid(db, target_dt, user_id=current_user.id)
    monthly_stats = services.get_monthly_summary(db, current_year, current_month, user_id=current_user.id)
    heatmap_data = services.get_heatmap_data(db, user_id=current_user.id, num_weeks=32)
    db_info = config.get_display_info()

    # List of months for filter dropdown
    months_list = [
        {"num": i, "name": datetime(2000, i, 1).strftime("%B"), "is_selected": i == current_month}
        for i in range(1, 13)
    ]
    current_calendar_year = today.year
    years_list = list(range(current_calendar_year - 2, current_calendar_year + 3))

    return render_template(request, "index.html", {
        "current_user": current_user,
        "grid": grid,
        "monthly_stats": monthly_stats,
        "heatmap_data": heatmap_data,
        "db_info": db_info,
        "today_str": today.isoformat(),
        "selected_month": current_month,
        "selected_year": current_year,
        "months_list": months_list,
        "years_list": years_list,
        "today_display_str": today.strftime("%a, %b %d, %Y")
    })

# ========================================================
# REST API Endpoints: Authentication
# ========================================================
@app.post("/api/auth/register")
async def register_api(request: Request, payload: RegisterRequest, db: Session = Depends(get_db)):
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
        is_active=True
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    # Seed initial default habits for the new user
    seed_default_habits(db, force=False, seed_sample_logs=True, user_id=user.id)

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

@app.post("/api/auth/login")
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

@app.post("/api/auth/logout")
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

@app.post("/api/auth/logout-all")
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

@app.post("/api/auth/change-password")
async def change_password_api(request: Request, payload: ChangePasswordRequest,
                              current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Changes the password, revokes all other sessions and keeps this one signed in."""
    check_rate_limit(request, action="change_password", max_attempts=10, window_seconds=60,
                     identifier=f"user:{current_user.id}")
    if current_user.email == "demo@habitcrm.com":
        raise HTTPException(status_code=403, detail="The demo account's password cannot be changed.")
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

@app.get("/api/auth/me")
async def get_me(current_user: User = Depends(get_current_user)):
    """Returns details for the currently authenticated user."""
    return {"success": True, "user": current_user.to_dict()}

@app.post("/api/auth/demo-login")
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

@app.get("/demo-login")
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

@app.post("/api/auth/reset-demo")
async def reset_demo_api(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Resets the demo account's sample logs and streaks back to the pristine showcase state."""
    if current_user.email != "demo@habitcrm.com":
        raise HTTPException(status_code=403, detail="Reset is only available for demo account.")
    from seed_data import ensure_demo_user_seeded
    ensure_demo_user_seeded(db, force_refresh_logs=True)
    return JSONResponse({"success": True, "message": "Demo data reset successfully to pristine state."})

# ========================================================
# REST API Endpoints: Habits
# ========================================================
@app.post("/api/habits/toggle")
async def toggle_habit_day(
    payload: ToggleRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Toggles completion tick for a user's habit on a specific date.
    Returns the new state, streak count, and daily completion % for instant UI update.
    Rejects future-date checkmark toggling.
    """
    try:
        log_date = date.fromisoformat(payload.date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    today = date.today()
    if log_date > today:
        raise HTTPException(status_code=400, detail="Future dates cannot be marked complete.")

    habit = db.query(Habit).filter(Habit.id == payload.habit_id, Habit.user_id == current_user.id).first()
    if not habit:
        raise HTTPException(status_code=404, detail="Habit not found")

    log = db.query(HabitLog).filter(
        HabitLog.habit_id == payload.habit_id,
        HabitLog.user_id == current_user.id,
        HabitLog.date == log_date
    ).first()

    if payload.value is not None:
        new_state = payload.value > 0
        new_val = payload.value
    else:
        new_state = not log.completed if log else True
        new_val = (habit.daily_target or 1) if new_state else 0

    if log:
        log.completed = new_state
        log.value = new_val
        if payload.notes is not None:
            log.notes = payload.notes.strip() if payload.notes else None
    else:
        log = HabitLog(
            user_id=current_user.id,
            habit_id=payload.habit_id,
            date=log_date,
            completed=new_state,
            value=new_val,
            notes=payload.notes.strip() if payload.notes else None
        )
        db.add(log)

    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        # Handle concurrent / duplicate toggle safely
        log = db.query(HabitLog).filter(
            HabitLog.habit_id == payload.habit_id,
            HabitLog.user_id == current_user.id,
            HabitLog.date == log_date
        ).first()
        if log:
            if payload.value is not None:
                new_state = payload.value > 0
                new_val = payload.value
            else:
                new_state = not log.completed
                new_val = (habit.daily_target or 1) if new_state else 0
            log.completed = new_state
            log.value = new_val
            if payload.notes is not None:
                log.notes = payload.notes.strip() if payload.notes else None
            db.commit()

    streak_info = services.calculate_habit_streak(payload.habit_id, db, user_id=current_user.id)
    
    # Calculate updated overall week completion for current_user
    monday, sunday = services.get_week_range(log_date)
    week_logs_count = db.query(HabitLog).filter(
        HabitLog.user_id == current_user.id,
        HabitLog.date >= monday,
        HabitLog.date <= sunday,
        HabitLog.completed == True
    ).count()

    total_active_habits = db.query(Habit).filter(Habit.user_id == current_user.id, Habit.is_active == True).count()
    overall_week_pct = round((week_logs_count / (total_active_habits * 7)) * 100) if total_active_habits > 0 else 0

    return {
        "success": True,
        "habit_id": payload.habit_id,
        "date": payload.date,
        "completed": new_state,
        "value": log.value if log else 0,
        "notes": log.notes if log else None,
        "current_streak": streak_info["current_streak"],
        "longest_streak": streak_info["longest_streak"],
        "overall_week_pct": overall_week_pct
    }

@app.post("/api/habits/notes")
async def save_habit_log_notes(
    payload: HabitLogNoteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Attach or update a personal note on a habit log."""
    try:
        log_date = date.fromisoformat(payload.date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    if log_date > date.today():
        raise HTTPException(status_code=400, detail="Cannot attach notes to future dates.")

    habit = db.query(Habit).filter(Habit.id == payload.habit_id, Habit.user_id == current_user.id).first()
    if not habit:
        raise HTTPException(status_code=404, detail="Habit not found")

    log = db.query(HabitLog).filter(
        HabitLog.habit_id == payload.habit_id,
        HabitLog.user_id == current_user.id,
        HabitLog.date == log_date
    ).first()

    if not log:
        log = HabitLog(
            user_id=current_user.id,
            habit_id=payload.habit_id,
            date=log_date,
            completed=False,
            value=0,
            notes=payload.notes.strip() if payload.notes else None
        )
        db.add(log)
    else:
        log.notes = payload.notes.strip() if payload.notes else None

    try:
        db.commit()
        db.refresh(log)
    except IntegrityError:
        db.rollback()
        log = db.query(HabitLog).filter(
            HabitLog.habit_id == payload.habit_id,
            HabitLog.user_id == current_user.id,
            HabitLog.date == log_date
        ).first()
        if log:
            log.notes = payload.notes.strip() if payload.notes else None
            db.commit()
            db.refresh(log)

    return {"success": True, "log": log.to_dict()}

@app.get("/api/habits")
async def get_habits(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Fetch all habits for the authenticated user."""
    habits = db.query(Habit).filter(Habit.user_id == current_user.id).order_by(Habit.display_order.asc(), Habit.id.asc()).all()
    return [h.to_dict() for h in habits]

@app.post("/api/habits")
async def create_habit(
    payload: HabitCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Add a new custom habit for the authenticated user."""
    desc = payload.description.strip() if payload.description else None
    habit = Habit(
        user_id=current_user.id,
        name=payload.name.strip(),
        category=payload.category.strip() or "General",
        description=desc,
        subtopics=desc,
        icon=payload.icon or "🎯",
        color=payload.color or "#10b981",
        daily_target=payload.daily_target or 1,
        display_order=payload.display_order or 0,
        activation_date=date.today(),
        is_active=True
    )
    db.add(habit)
    db.commit()
    db.refresh(habit)
    return {"success": True, "habit": habit.to_dict()}

@app.put("/api/habits/{habit_id}")
async def update_habit(
    habit_id: int,
    payload: HabitUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Change / customize an existing habit belonging to the user."""
    habit = db.query(Habit).filter(Habit.id == habit_id, Habit.user_id == current_user.id).first()
    if not habit:
        raise HTTPException(status_code=404, detail="Habit not found")

    if payload.name is not None:
        habit.name = payload.name.strip()
    if payload.category is not None:
        habit.category = payload.category.strip()
    if payload.description is not None:
        habit.description = payload.description.strip() if payload.description else None
        habit.subtopics = habit.description
    if payload.icon is not None:
        habit.icon = payload.icon
    if payload.color is not None:
        habit.color = payload.color
    if payload.daily_target is not None:
        habit.daily_target = payload.daily_target
    if payload.is_active is not None:
        habit.is_active = payload.is_active
    if payload.display_order is not None:
        habit.display_order = payload.display_order

    db.commit()
    db.refresh(habit)
    return {"success": True, "habit": habit.to_dict()}

@app.get("/api/habits/archived")
async def get_archived_habits(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Fetch all archived (soft-deleted) habits for the authenticated user."""
    habits = db.query(Habit).filter(
        Habit.user_id == current_user.id,
        Habit.is_active == False
    ).order_by(Habit.id.desc()).all()
    return [h.to_dict() for h in habits]

@app.post("/api/habits/{habit_id}/archive")
async def archive_habit(
    habit_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Soft-delete / archive a habit for the user, preserving historical logs."""
    habit = db.query(Habit).filter(Habit.id == habit_id, Habit.user_id == current_user.id).first()
    if not habit:
        raise HTTPException(status_code=404, detail="Habit not found")
    habit.is_active = False
    db.commit()
    return {"success": True, "message": f"Habit '{habit.name}' archived", "habit": habit.to_dict()}

@app.post("/api/habits/{habit_id}/restore")
async def restore_habit(
    habit_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Restore an archived habit back to active tracking."""
    habit = db.query(Habit).filter(Habit.id == habit_id, Habit.user_id == current_user.id).first()
    if not habit:
        raise HTTPException(status_code=404, detail="Habit not found")
    habit.is_active = True
    db.commit()
    return {"success": True, "message": f"Habit '{habit.name}' restored", "habit": habit.to_dict()}

@app.delete("/api/habits/{habit_id}")
async def delete_habit(
    habit_id: int,
    permanent: bool = False,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Archive habit (soft delete, preserving logs) by default.
    Permanent hard deletion with log cascade requires permanent=True query parameter.
    """
    habit = db.query(Habit).filter(Habit.id == habit_id, Habit.user_id == current_user.id).first()
    if not habit:
        raise HTTPException(status_code=404, detail="Habit not found")

    if permanent:
        db.delete(habit)
        db.commit()
        return {"success": True, "message": f"Habit '{habit.name}' permanently deleted"}
    else:
        habit.is_active = False
        db.commit()
        return {"success": True, "message": f"Habit '{habit.name}' archived"}

@app.post("/api/habits/reset-defaults")
async def reset_default_habits(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Reset to the original 10 default habits for the authenticated user only."""
    seed_default_habits(db, force=True, seed_sample_logs=True, user_id=current_user.id)
    return {"success": True, "message": "Reset to 10 default habits successfully"}

@app.get("/api/charts/weekly-data")
async def get_weekly_chart_data(
    week_date: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Returns day-by-day Monday through Sunday completion data for Chart.js for the authenticated user."""
    target_dt = date.fromisoformat(week_date) if week_date else date.today()
    grid = services.get_weekly_grid(db, target_dt, user_id=current_user.id)
    return {
        "labels": [d["day_name"] for d in grid["daily_chart_data"]],
        "completed": [d["completed_count"] for d in grid["daily_chart_data"]],
        "percentages": [d["percentage"] for d in grid["daily_chart_data"]],
        "total_habits": grid["habits_count"]
    }

@app.get("/api/charts/category-data")
async def get_category_chart_data(
    year: Optional[int] = None,
    month: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Returns category breakdown and completion totals for Chart.js for the authenticated user."""
    today = date.today()
    y = year or today.year
    m = month or today.month
    monthly_stats = services.get_monthly_summary(db, y, m, user_id=current_user.id)
    return {
        "categories": monthly_stats["category_distribution"],
        "month_name": monthly_stats["month_name"],
        "year": y,
        "total_completions": monthly_stats["total_completions"],
        "completion_rate_pct": monthly_stats["completion_rate_pct"]
    }

@app.get("/api/database/status")
async def database_status():
    """Returns database configuration and connectivity status securely."""
    is_connected = False
    try:
        from sqlalchemy import text
        with database.engine.connect() as conn:
            conn.execute(text("SELECT 1;"))
            is_connected = True
    except Exception:
        is_connected = False

    return {
        "status": "connected" if is_connected else "disconnected",
        "info": config.get_display_info(),
        "is_fallback": getattr(config, "_active_fallback", False)
    }

# ========================================================
# REST API Endpoints: Focus OS Onboarding & Analytics
# ========================================================
@app.get("/api/catalog")
async def get_catalog_api():
    """Returns the full 44-domain catalog across 5 categories with subtopics."""
    return {
        "categories": CATALOG_CATEGORIES,
        "domains": DOMAIN_CATALOG
    }

@app.post("/api/onboarding/complete")
async def complete_onboarding_api(
    payload: OnboardingCompleteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Saves user onboarding profile, configures custom habits from selected domains (max 10)
    and subtopics (max 5 per habit), and activates personal CRM.
    """
    current_user.display_name = payload.display_name.strip()
    if payload.profession:
        current_user.profession = payload.profession.strip()
    if payload.bio:
        current_user.bio = payload.bio.strip()
    current_user.onboarding_completed = True
    current_user.tracking_start_date = date.today()

    # Clear prior default habits and logs for fresh personalized start
    db.query(HabitLog).filter(HabitLog.user_id == current_user.id).delete(synchronize_session=False)
    db.query(Habit).filter(Habit.user_id == current_user.id).delete(synchronize_session=False)

    for idx, domain_item in enumerate(payload.domains[:10]):
        chosen_subtopics = domain_item.subtopics[:5]
        subtopics_str = ", ".join(chosen_subtopics) if chosen_subtopics else domain_item.category
        h = Habit(
            user_id=current_user.id,
            name=domain_item.name.strip(),
            category=domain_item.category.strip() or "General",
            description=subtopics_str,
            subtopics=subtopics_str,
            icon=domain_item.icon or "🎯",
            color=domain_item.color or "#10b981",
            daily_target=1,
            display_order=idx,
            activation_date=date.today(),
            is_active=True
        )
        db.add(h)

    db.commit()
    db.refresh(current_user)

    return {
        "success": True,
        "message": "Focus OS profile and habits activated!",
        "redirect": "/"
    }

@app.get("/api/analytics/heatmap")
async def get_heatmap_api(
    weeks: int = 52,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Returns GitHub-style consistency heatmap data with real completions and hours."""
    data = services.get_heatmap_data(db, user_id=current_user.id, num_weeks=weeks)
    return data

@app.get("/api/analytics/monthly")
async def get_monthly_analytics_api(
    year: Optional[int] = None,
    month: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Returns comprehensive monthly analytics data for the authenticated user."""
    today = date.today()
    y = year or today.year
    m = month or today.month
    return services.get_monthly_tracker_data(db, user_id=current_user.id, year=y, month=m)

# ========================================================
# Notes & Daily Focus API Endpoints
# ========================================================
@app.get("/api/notes")
async def list_notes_api(
    date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    habit_id: Optional[int] = None,
    tag: Optional[str] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    pinned: Optional[bool] = None,
    limit: int = 100,
    offset: int = 0,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    parsed_date = None
    if date:
        try:
            parsed_date = datetime.strptime(date, "%Y-%m-%d").date()
        except ValueError:
            pass

    parsed_start = None
    if start_date:
        try:
            parsed_start = datetime.strptime(start_date, "%Y-%m-%d").date()
        except ValueError:
            pass

    parsed_end = None
    if end_date:
        try:
            parsed_end = datetime.strptime(end_date, "%Y-%m-%d").date()
        except ValueError:
            pass

    notes = services.get_notes(
        db,
        user_id=user_id,
        note_date=parsed_date,
        start_date=parsed_start,
        end_date=parsed_end,
        habit_id=habit_id,
        tag=tag,
        category=category,
        search=search,
        is_pinned=pinned,
        limit=limit,
        offset=offset
    )
    meta = services.get_notes_tags_and_categories(db, user_id=user_id)
    return {
        "notes": [n.to_dict() for n in notes],
        "total": len(notes),
        "available_tags": meta["tags"],
        "available_categories": meta["categories"]
    }

@app.post("/api/notes")
async def create_note_api(
    data: NoteCreateRequest,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    target_date = None
    if data.date:
        try:
            target_date = datetime.strptime(data.date, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")
    else:
        target_date = date.today()

    note = services.create_note(
        db,
        user_id=user_id,
        title=data.title,
        content=data.content or "",
        note_date=target_date,
        habit_id=data.habit_id,
        tag=data.tag,
        category=data.category or "General",
        is_pinned=bool(data.is_pinned)
    )
    return {"success": True, "note": note.to_dict()}

@app.get("/api/notes/calendar-summary")
async def get_notes_calendar_summary_api(
    year: Optional[int] = None,
    month: Optional[int] = None,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    today = date.today()
    y = year or today.year
    m = month or today.month
    summary = services.get_notes_summary_by_date(db, user_id=user_id, year=y, month=m)
    return {"year": y, "month": m, "notes_by_date": summary}

@app.get("/api/notes/{note_id}")
async def get_note_api(
    note_id: int,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    note = services.get_note_by_id(db, note_id, user_id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    return {"note": note.to_dict()}

@app.put("/api/notes/{note_id}")
async def update_note_api(
    note_id: int,
    data: NoteUpdateRequest,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    parsed_date = None
    if data.date:
        try:
            parsed_date = datetime.strptime(data.date, "%Y-%m-%d").date()
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format. Use YYYY-MM-DD.")

    note = services.update_note(
        db,
        note_id=note_id,
        user_id=user_id,
        title=data.title,
        content=data.content,
        note_date=parsed_date,
        habit_id=data.habit_id,
        tag=data.tag,
        category=data.category,
        is_pinned=data.is_pinned
    )
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    return {"success": True, "note": note.to_dict()}

@app.delete("/api/notes/{note_id}")
async def delete_note_api(
    note_id: int,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    success = services.delete_note(db, note_id, user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Note not found")
    return {"success": True, "message": "Note deleted successfully"}

@app.post("/api/notes/{note_id}/pin")
async def toggle_pin_note_api(
    note_id: int,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    note = services.toggle_note_pin(db, note_id, user_id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    return {"success": True, "is_pinned": note.is_pinned, "note": note.to_dict()}

# ========================================================
# User Settings & Notifications API Endpoints
# ========================================================
@app.get("/api/settings")
async def get_settings_api(
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    settings = services.get_user_settings(db, user_id=user_id)
    return {"success": True, "settings": settings}

@app.put("/api/settings")
async def update_settings_api(
    data: SettingsUpdateRequest,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    updated = services.update_user_settings(
        db,
        user_id=user_id,
        display_name=data.display_name,
        profession=data.profession,
        bio=data.bio,
        timezone_str=data.timezone,
        daily_hour_target=data.daily_hour_target,
        theme_preference=data.theme_preference,
        notifications_enabled=data.notifications_enabled
    )
    return {"success": True, "settings": updated}

@app.get("/api/settings/weekly-goals")
async def get_weekly_goals_api(
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    goals = services.get_weekly_goals(db, user_id=user_id)
    return {"success": True, "goals": goals, "weekly_goals": goals}

@app.put("/api/settings/weekly-goals")
async def update_weekly_goals_api(
    data: WeeklyGoalsUpdateRequest,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    goals_list = data.weekly_goals if data.weekly_goals is not None else (data.goals or [])
    goals = services.update_weekly_goals(db, user_id=user_id, goals=goals_list)
    return {"success": True, "goals": goals, "weekly_goals": goals, "message": "Weekly goals updated successfully"}

@app.get("/api/settings/export")
async def export_data_api(
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    export_payload = services.export_user_data(db, user_id=user_id)
    return JSONResponse(
        content=export_payload,
        headers={"Content-Disposition": f"attachment; filename=focus-os-export-{date.today().isoformat()}.json"}
    )

@app.get("/api/notifications")
async def get_notifications_api(
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    data = services.get_user_notifications(db, user_id=user_id)
    return data

@app.post("/api/notifications/clear")
async def clear_notifications_api():
    return {"success": True, "message": "All notifications marked as read"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=config.APP_HOST, port=config.APP_PORT, reload=True)

