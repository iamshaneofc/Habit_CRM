"""HTML pages (dashboard, monthly, notes, login, register, onboarding)."""
import os
import timeutil
import google_auth
from datetime import date, datetime
from typing import Optional

from fastapi import Depends, Request, APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.orm import Session

from config import config
from database import get_db
from models import Habit, User
from auth import get_current_user_optional, SESSION_COOKIE_NAME
from seed_data import seed_default_habits
import services
from catalog import CATALOG_CATEGORIES, DOMAIN_CATALOG, STARTER_PACKS
from web import render_template

router = APIRouter()

def _google_context(request: Request) -> dict:
    code = request.query_params.get("error", "")
    return {"google_enabled": google_auth.is_configured(),
            "auth_error": google_auth.ERROR_CODES.get(code)}

@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, current_user: Optional[User] = Depends(get_current_user_optional)):
    if current_user:
        return RedirectResponse(url="/", status_code=303)
    return render_template(request, "login.html", _google_context(request))

@router.get("/register", response_class=HTMLResponse)
async def register_page(request: Request, current_user: Optional[User] = Depends(get_current_user_optional)):
    if current_user:
        return RedirectResponse(url="/", status_code=303)
    return render_template(request, "register.html", _google_context(request))

@router.get("/forgot-password", response_class=HTMLResponse)
async def forgot_password_page(request: Request):
    return render_template(request, "forgot_password.html")

@router.get("/reset-password", response_class=HTMLResponse)
async def reset_password_page(request: Request):
    return render_template(request, "reset_password.html")

@router.get("/verify-email", response_class=HTMLResponse)
async def verify_email_page(request: Request):
    # The token is only consumed by the POST made from this page, so link scanners that
    # prefetch the emailed URL cannot burn it.
    return render_template(request, "verify_email.html")

LEGAL_LAST_UPDATED = "29 November 2026"

def _legal_context() -> dict:
    return {"last_updated": LEGAL_LAST_UPDATED,
            "contact_email": os.getenv("CONTACT_EMAIL", "support@example.com")}

@router.get("/privacy", response_class=HTMLResponse)
async def privacy_page(request: Request):
    return render_template(request, "privacy.html", _legal_context())

@router.get("/terms", response_class=HTMLResponse)
async def terms_page(request: Request):
    return render_template(request, "terms.html", _legal_context())

@router.get("/unsubscribe", response_class=HTMLResponse)
async def unsubscribe_page(request: Request):
    # State changes only on the POST made from this page, so mail scanners prefetching the link are harmless.
    return render_template(request, "unsubscribe.html")

@router.get("/logout")
async def logout_redirect():
    response = RedirectResponse(url="/login", status_code=303)
    response.delete_cookie(SESSION_COOKIE_NAME)
    return response

@router.get("/onboarding", response_class=HTMLResponse)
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
        "domains": DOMAIN_CATALOG,
        "packs": STARTER_PACKS
    })

@router.get("/monthly", response_class=HTMLResponse)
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

    today = timeutil.today()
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

@router.get("/notes", response_class=HTMLResponse)
async def notes_page(
    request: Request,
    date: Optional[str] = None,
    tag: Optional[str] = None,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """Dedicated Focus Notes & Reflection Page with date filtering and task domain tagging."""
    if not current_user:
        return RedirectResponse(url="/login", status_code=303)
    user_id = current_user.id
    today = timeutil.today()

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

@router.get("/", response_class=HTMLResponse)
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
        # Public landing page for visitors (signed-in users get their dashboard).
        return render_template(request, "landing.html", {"base_url": os.getenv("APP_BASE_URL", "").strip().rstrip("/")})

    today = timeutil.today()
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
    # Only brand-new accounts that never finished onboarding get starter data; users who removed all
    # their habits on purpose see the empty state instead of having defaults re-created.
    user_habit_count = db.query(Habit).filter(Habit.user_id == current_user.id).count()
    if user_habit_count == 0 and not current_user.onboarding_completed:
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
