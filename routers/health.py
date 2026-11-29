"""Liveness / readiness probes."""
import logging
from fastapi import Request, APIRouter
from fastapi.responses import JSONResponse

import database

logger = logging.getLogger("habit_crm")
router = APIRouter()

@router.get("/health/live")
async def health_live():
    """Liveness probe: the process is up (no dependencies checked)."""
    return {"status": "alive"}

@router.get("/health")
async def health_check(request: Request):
    """Readiness probe: verifies the database is reachable. Returns 503 if it is not."""
    from sqlalchemy import text
    try:
        with database.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        logger.exception("Health check: database unreachable")
        return JSONResponse(status_code=503, content={"status": "unhealthy", "database": "unreachable"})
    return {"status": "healthy", "service": "Focus OS", "version": request.app.version, "database": "ok"}
