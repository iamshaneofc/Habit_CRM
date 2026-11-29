"""Domain catalog, onboarding and analytics endpoints."""
import timeutil
from typing import Optional

from fastapi import Depends, APIRouter
from sqlalchemy.orm import Session

from database import get_db
from models import Habit, HabitLog, User
from auth import get_current_user
import services
from catalog import CATALOG_CATEGORIES, DOMAIN_CATALOG
from schemas import OnboardingCompleteRequest

router = APIRouter()

# ========================================================
# REST API Endpoints: Focus OS Onboarding & Analytics
# ========================================================
@router.get("/api/catalog")
async def get_catalog_api():
    """Returns the full 44-domain catalog across 5 categories with subtopics."""
    return {
        "categories": CATALOG_CATEGORIES,
        "domains": DOMAIN_CATALOG
    }

@router.post("/api/onboarding/complete")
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
    current_user.tracking_start_date = timeutil.today()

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
            activation_date=timeutil.today(),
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

@router.get("/api/analytics/heatmap")
async def get_heatmap_api(
    weeks: int = 52,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Returns GitHub-style consistency heatmap data with real completions and hours."""
    data = services.get_heatmap_data(db, user_id=current_user.id, num_weeks=weeks)
    return data

@router.get("/api/analytics/monthly")
async def get_monthly_analytics_api(
    year: Optional[int] = None,
    month: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Returns comprehensive monthly analytics data for the authenticated user."""
    today = timeutil.today()
    y = year or today.year
    m = month or today.month
    return services.get_monthly_tracker_data(db, user_id=current_user.id, year=y, month=m)
