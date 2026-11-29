import os
from contextlib import asynccontextmanager


from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

import logging
from config import config
config.validate_production()
import database
from database import Base, check_and_stabilize_db
from seed_data import seed_default_habits
from observability import setup_logging, init_sentry, RequestLoggingMiddleware

setup_logging()
init_sentry()
logger = logging.getLogger("habit_crm")

# Setup database on startup
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Verify and stabilize connection before creating tables
    try:
        ok, status = check_and_stabilize_db()
        if not ok:
            logger.warning("Database connection failed on startup: %s", status)
        else:
            try:
                # Ensure tables exist and any columns added since the DB was created are present
                Base.metadata.create_all(bind=database.engine)
                database.upgrade_schema(database.engine)
                # Seed default 10 habits if table is empty
                db = database.SessionLocal()
                try:
                    seed_default_habits(db, force=False, seed_sample_logs=True)
                finally:
                    db.close()
            except Exception as e:
                logger.exception("Database initialization failed: %s", e)
    except Exception as e:
        logger.exception("Lifespan database setup encountered an error: %s", e)
    yield

from starlette.middleware import Middleware
from starlette.types import ASGIApp, Scope, Receive, Send

# ASGI middleware to normalize paths when deployed with Vercel rewrites (e.g., /api/index.py/login -> /login)
class VercelPathNormalizer:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope.get("type") in ("http", "websocket"):
            path = scope.get("path", "/")
            for prefix in ("/api/index.py", "/api/index"):
                if path.startswith(prefix):
                    new_path = path[len(prefix):]
                    scope["path"] = new_path if new_path.startswith("/") else ("/" + new_path)
                    break
        await self.app(scope, receive, send)

app = FastAPI(
    title="Habit CRM - Habit Tracking System",
    description="Python Habit Tracker with AWS RDS support, interactive weekly Monday-Sunday tracking and analytics",
    version="1.0.0",
    lifespan=lifespan,
    middleware=[Middleware(VercelPathNormalizer), Middleware(RequestLoggingMiddleware)]
)

# CORS Middleware (Supports Vercel / external frontends connecting to Render)
# Only explicitly configured origins (CORS_ORIGINS env) may make credentialed cross-origin calls.
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# CSRF defence: state-changing requests must come from this site (or an allowed CORS origin).
# Browsers always attach Origin to cross-site POST/PUT/PATCH/DELETE, so a mismatch is a forged request.
# Non-browser clients (curl, API clients, tests) send no Origin and are unaffected; they do not
# ride on ambient cookies the way a browser does.
_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

@app.middleware("http")
async def csrf_origin_check(request: Request, call_next):
    if request.method in _UNSAFE_METHODS:
        origin = request.headers.get("origin")
        if origin:
            from urllib.parse import urlparse
            origin_host = urlparse(origin).netloc.lower()
            allowed_hosts = {request.headers.get("host", "").lower(),
                             request.headers.get("x-forwarded-host", "").lower()}
            if origin_host not in allowed_hosts and origin not in config.CORS_ORIGINS:
                return JSONResponse(status_code=403, content={"detail": "Cross-site request blocked."})
        elif request.headers.get("sec-fetch-site", "").lower() == "cross-site":
            return JSONResponse(status_code=403, content={"detail": "Cross-site request blocked."})
    return await call_next(request)

# Security Headers Middleware
@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response

# Auth forms show `detail` directly, so give them a readable string instead of pydantic's error list.

@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    if request.url.path.startswith("/api/auth/"):
        first = exc.errors()[0] if exc.errors() else {}
        message = str(first.get("msg", "Invalid input.")).removeprefix("Value error, ")
        return JSONResponse(status_code=422, content={"detail": message})
    return await request_validation_exception_handler(request, exc)

# Global exception handler: full diagnostics in development, generic message in production.
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    import traceback
    logger.exception("Unhandled error on %s %s", request.method, request.url.path)
    if config.is_production():
        return JSONResponse(status_code=500, content={"error": "Internal server error"})
    return JSONResponse(
        status_code=500,
        content={
            "error": str(exc),
            "type": type(exc).__name__,
            "traceback": traceback.format_exc().splitlines()
        }
    )

from web import STATIC_DIR
from routers import health, pages, auth_api, account, habits, onboarding, notes, settings, reminders_api, pwa, insights_api

if os.path.exists(STATIC_DIR):
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# Route order matters only within a router; the routers themselves have disjoint paths.
for _module in (health, pages, auth_api, account, habits, onboarding, notes, settings, reminders_api, pwa, insights_api):
    app.include_router(_module.router)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host=config.APP_HOST, port=config.APP_PORT, reload=True)
