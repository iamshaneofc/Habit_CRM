"""Reminder endpoints: one-click unsubscribe and the scheduler trigger."""
import hmac
import logging
import os

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

import auth
import email_service
import reminders
from auth import check_rate_limit
from database import get_db
from models import User

logger = logging.getLogger("habit_crm.reminders")
router = APIRouter()


@router.post("/api/reminders/unsubscribe")
async def unsubscribe_api(request: Request, db: Session = Depends(get_db)):
    """
    Turns reminders off using the signed token from the email footer. The token may be sent in the
    JSON body (our unsubscribe page) or the query string (RFC 8058 one-click, used by mail clients).
    """
    check_rate_limit(request, action="unsubscribe", max_attempts=20, window_seconds=60)
    token = request.query_params.get("token")
    if not token:
        try:
            body = await request.json()
            token = body.get("token") if isinstance(body, dict) else None
        except Exception:
            token = None
    invalid = HTTPException(status_code=400, detail="This unsubscribe link is invalid or has expired. Turn the emails off in Settings instead.")
    user_id = auth.verify_purpose_token(token or "", reminders.UNSUBSCRIBE_PURPOSE)
    if user_id:
        user = db.query(User).filter(User.id == user_id).first()
        if user is None:
            raise invalid
        if user.reminders_enabled:
            user.reminders_enabled = False
            db.commit()
        return {"success": True, "message": "You will no longer receive habit reminder emails."}
    user_id = auth.verify_purpose_token(token or "", reminders.UNSUBSCRIBE_SUMMARY_PURPOSE)
    user = db.query(User).filter(User.id == user_id).first() if user_id else None
    if user is None:
        raise invalid
    if user.weekly_summary_enabled:
        user.weekly_summary_enabled = False
        db.commit()
    return {"success": True, "message": "You will no longer receive the weekly summary email."}


@router.post("/api/internal/send-reminders")
def send_reminders_api(request: Request):
    """
    Scheduler hook (GitHub Actions, cron, uptime services). Protected by the CRON_SECRET environment
    variable sent in the X-Cron-Secret header; disabled entirely when CRON_SECRET is not set.
    """
    secret = os.getenv("CRON_SECRET", "")
    if not secret:
        raise HTTPException(status_code=404, detail="Not found")
    check_rate_limit(request, action="cron_trigger", max_attempts=30, window_seconds=60)
    supplied = request.headers.get("x-cron-secret", "")
    if not hmac.compare_digest(supplied.encode("utf-8"), secret.encode("utf-8")):
        raise HTTPException(status_code=403, detail="Forbidden")
    try:
        base_url = email_service.get_base_url(request)
    except RuntimeError:
        logger.error("Reminder run aborted: APP_BASE_URL is not configured")
        raise HTTPException(status_code=500, detail="APP_BASE_URL is not configured")
    return {"success": True, "stats": reminders.send_due_reminders(base_url=base_url)}
