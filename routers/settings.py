"""User settings, weekly goals, export and notifications API."""
import timeutil
from typing import Optional

from fastapi import Depends, APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy.orm import Session

from database import get_db
from models import User
from auth import get_current_user, get_current_user_optional, check_rate_limit
import data_portability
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
    if (data.reminders_enabled or data.weekly_summary_enabled) and current_user is not None and not current_user.email_verified:
        raise HTTPException(status_code=403, detail="Please verify your email address before enabling email reminders or summaries.")
    updated = services.update_user_settings(
        db,
        user_id=user_id,
        display_name=data.display_name,
        profession=data.profession,
        bio=data.bio,
        timezone_str=data.timezone,
        daily_hour_target=data.daily_hour_target,
        theme_preference=data.theme_preference,
        notifications_enabled=data.notifications_enabled,
        reminders_enabled=data.reminders_enabled,
        reminder_time=data.reminder_time,
        weekly_summary_enabled=data.weekly_summary_enabled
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
    format: str = "json",
    current_user: Optional[User] = Depends(get_current_user_optional),
    db: Session = Depends(get_db)
):
    """Exports the user's data: `?format=json` (complete backup, default) or `?format=csv` (habit logs)."""
    stamp = timeutil.today().isoformat()
    if format.lower() == "csv":
        if current_user is None:
            raise HTTPException(status_code=401, detail="Authentication required. Please sign in.")
        return Response(
            content=data_portability.export_logs_csv(db, current_user),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f"attachment; filename=habit-logs-{stamp}.csv"},
        )
    if format.lower() != "json":
        raise HTTPException(status_code=400, detail="format must be 'json' or 'csv'")
    user_id = current_user.id if current_user else None
    export_payload = services.export_user_data(db, user_id=user_id)
    return JSONResponse(
        content=export_payload,
        headers={"Content-Disposition": f"attachment; filename=focus-os-export-{stamp}.json"}
    )

@router.post("/api/settings/import")
async def import_data_api(request: Request, current_user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    """Merges a JSON backup (as produced by Export) into the signed-in account. Never overwrites existing logs."""
    check_rate_limit(request, action="import", max_attempts=5, window_seconds=300,
                     identifier=f"user:{current_user.id}")
    if current_user.email == "demo@habitcrm.com":
        raise HTTPException(status_code=403, detail="Import is disabled on the shared demo account.")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > data_portability.MAX_IMPORT_BYTES:
        raise HTTPException(status_code=413, detail="File is too large (limit 10 MB).")
    raw = await request.body()
    try:
        data = data_portability.parse_import_bytes(raw)
        summary = data_portability.import_user_data(db, current_user, data)
    except data_portability.ImportError_ as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"success": True, "summary": summary}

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
