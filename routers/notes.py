"""Notes & daily focus API."""
import timeutil
from datetime import datetime
from typing import Optional

from fastapi import Depends, HTTPException, APIRouter, Query
from sqlalchemy.orm import Session

from database import get_db
from models import User
from auth import get_current_user
import services
from schemas import NoteCreateRequest, NoteUpdateRequest

router = APIRouter()

# ========================================================
# Notes & Daily Focus API Endpoints
# ========================================================
@router.get("/api/notes")
async def list_notes_api(
    date: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    habit_id: Optional[int] = None,
    tag: Optional[str] = None,
    category: Optional[str] = None,
    search: Optional[str] = None,
    pinned: Optional[bool] = None,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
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
        limit=limit + 1,          # fetch one extra row to know whether another page exists
        offset=offset
    )
    has_more = len(notes) > limit
    notes = notes[:limit]
    meta = services.get_notes_tags_and_categories(db, user_id=user_id)
    return {
        "notes": [n.to_dict() for n in notes],
        "total": len(notes),
        "limit": limit,
        "offset": offset,
        "has_more": has_more,
        "available_tags": meta["tags"],
        "available_categories": meta["categories"]
    }

@router.post("/api/notes")
async def create_note_api(
    data: NoteCreateRequest,
    current_user: User = Depends(get_current_user),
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
        target_date = timeutil.today()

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

@router.get("/api/notes/calendar-summary")
async def get_notes_calendar_summary_api(
    year: Optional[int] = None,
    month: Optional[int] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    today = timeutil.today()
    y = year or today.year
    m = month or today.month
    summary = services.get_notes_summary_by_date(db, user_id=user_id, year=y, month=m)
    return {"year": y, "month": m, "notes_by_date": summary}

@router.get("/api/notes/{note_id}")
async def get_note_api(
    note_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    note = services.get_note_by_id(db, note_id, user_id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    return {"note": note.to_dict()}

@router.put("/api/notes/{note_id}")
async def update_note_api(
    note_id: int,
    data: NoteUpdateRequest,
    current_user: User = Depends(get_current_user),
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

@router.delete("/api/notes/{note_id}")
async def delete_note_api(
    note_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    success = services.delete_note(db, note_id, user_id)
    if not success:
        raise HTTPException(status_code=404, detail="Note not found")
    return {"success": True, "message": "Note deleted successfully"}

@router.post("/api/notes/{note_id}/pin")
async def toggle_pin_note_api(
    note_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    user_id = current_user.id if current_user else None
    note = services.toggle_note_pin(db, note_id, user_id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    return {"success": True, "is_pinned": note.is_pinned, "note": note.to_dict()}
