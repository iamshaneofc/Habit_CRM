"""Habit CRUD, completion toggling, archival and chart data endpoints."""
import timeutil
from datetime import date
from typing import Optional

from fastapi import Depends, HTTPException, APIRouter
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from config import config
import database
from database import get_db
from models import Habit, HabitLog, User
from auth import get_current_user
from seed_data import seed_default_habits
import services
from schemas import ToggleRequest, HabitLogNoteRequest, HabitCreateRequest, HabitUpdateRequest

router = APIRouter()

# ========================================================
# REST API Endpoints: Habits
# ========================================================
@router.post("/api/habits/toggle")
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

    today = timeutil.today()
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

@router.post("/api/habits/notes")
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

    if log_date > timeutil.today():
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

@router.get("/api/habits")
async def get_habits(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Fetch all habits for the authenticated user."""
    habits = db.query(Habit).filter(Habit.user_id == current_user.id).order_by(Habit.display_order.asc(), Habit.id.asc()).all()
    return [h.to_dict() for h in habits]

@router.post("/api/habits")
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
        activation_date=timeutil.today(),
        is_active=True
    )
    db.add(habit)
    db.commit()
    db.refresh(habit)
    return {"success": True, "habit": habit.to_dict()}

@router.put("/api/habits/{habit_id}")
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

@router.get("/api/habits/archived")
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

@router.post("/api/habits/{habit_id}/archive")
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

@router.post("/api/habits/{habit_id}/restore")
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

@router.delete("/api/habits/{habit_id}")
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

@router.post("/api/habits/reset-defaults")
async def reset_default_habits(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Reset to the original 10 default habits for the authenticated user only."""
    seed_default_habits(db, force=True, seed_sample_logs=True, user_id=current_user.id)
    return {"success": True, "message": "Reset to 10 default habits successfully"}

@router.get("/api/charts/weekly-data")
async def get_weekly_chart_data(
    week_date: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Returns day-by-day Monday through Sunday completion data for Chart.js for the authenticated user."""
    target_dt = date.fromisoformat(week_date) if week_date else timeutil.today()
    grid = services.get_weekly_grid(db, target_dt, user_id=current_user.id)
    return {
        "labels": [d["day_name"] for d in grid["daily_chart_data"]],
        "completed": [d["completed_count"] for d in grid["daily_chart_data"]],
        "percentages": [d["percentage"] for d in grid["daily_chart_data"]],
        "total_habits": grid["habits_count"]
    }

@router.get("/api/charts/category-data")
async def get_category_chart_data(
    year: Optional[int] = None,
    month: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Returns category breakdown and completion totals for Chart.js for the authenticated user."""
    today = timeutil.today()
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

@router.get("/api/database/status")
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
