"""User settings, weekly goals, export and notifications API."""
from datetime import date
from typing import Optional

from fastapi import Depends, APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from database import get_db
from models import User
from auth import get_current_user_optional
import services
from schemas import SettingsUpdateRequest, WeeklyGoalsUpdateRequest

router = APIRouter()

# ========================================================
# User Settings & Notifications API Endpoints
# ========================================================
@router.get("/api/settings")
async def get_settings_api(
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    settings = services.get_user_settings(db, user_id=user_id)
    return {"success": True, "settings": settings}

@router.put("/api/settings")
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

@router.get("/api/settings/weekly-goals")
async def get_weekly_goals_api(
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    goals = services.get_weekly_goals(db, user_id=user_id)
    return {"success": True, "goals": goals, "weekly_goals": goals}

@router.put("/api/settings/weekly-goals")
async def update_weekly_goals_api(
    data: WeeklyGoalsUpdateRequest,
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    goals_list = data.weekly_goals if data.weekly_goals is not None else (data.goals or [])
    goals = services.update_weekly_goals(db, user_id=user_id, goals=goals_list)
    return {"success": True, "goals": goals, "weekly_goals": goals, "message": "Weekly goals updated successfully"}

@router.get("/api/settings/export")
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

@router.get("/api/notifications")
async def get_notifications_api(
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    data = services.get_user_notifications(db, user_id=user_id)
    return data

@router.post("/api/notifications/clear")
async def clear_notifications_api():
    return {"success": True, "message": "All notifications marked as read"}
