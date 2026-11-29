"""Account lifecycle: permanent deletion (right to erasure)."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

import auth
import data_portability
from auth import SESSION_COOKIE_NAME, check_rate_limit, get_current_user
from database import get_db
from models import User
from schemas import DeleteAccountRequest

router = APIRouter()

DEMO_EMAIL = "demo@habitcrm.com"


@router.post("/api/account/delete")
async def delete_account_api(request: Request, payload: DeleteAccountRequest,
                             current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """
    Permanently deletes the signed-in account and all its data.
    Requires the current password and the literal confirmation text "DELETE".
    """
    check_rate_limit(request, action="delete_account", max_attempts=5, window_seconds=300,
                     identifier=f"user:{current_user.id}")
    if current_user.email == DEMO_EMAIL:
        raise HTTPException(status_code=403, detail="The shared demo account cannot be deleted.")
    if payload.confirm.strip() != "DELETE":
        raise HTTPException(status_code=400, detail='Type DELETE (in capitals) to confirm.')
    if not current_user.password_set:
        raise HTTPException(
            status_code=400,
            detail="Your account signs in with Google and has no password yet. Use 'Forgot password' on the sign-in "
                   "page to set one, then delete your account.")
    if not auth.verify_password(payload.password, current_user.hashed_password):
        raise HTTPException(status_code=400, detail="Password is incorrect.")

    data_portability.delete_account(db, current_user)
    response = JSONResponse({"success": True, "message": "Your account and all its data have been permanently deleted."})
    response.delete_cookie(SESSION_COOKIE_NAME)
    return response
