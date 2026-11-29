"""Personal habit insights."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

import insights
import timeutil
from auth import get_current_user
from database import get_db
from models import User

router = APIRouter()


@router.get("/api/insights")
async def get_insights(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Best/toughest day, strongest/weakest habit, weekly trend and streaks at risk (in the user's timezone)."""
    return insights.compute_for_user(db, current_user, timeutil.today())
