"""Shared template rendering helpers."""
import hashlib
import os
from typing import Optional

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE_DIR, "static")
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")

# Ensure directories exist
try:
    os.makedirs(os.path.join(STATIC_DIR, "css"), exist_ok=True)
    os.makedirs(os.path.join(STATIC_DIR, "js"), exist_ok=True)
    os.makedirs(TEMPLATES_DIR, exist_ok=True)
except OSError:
    pass

templates = Jinja2Templates(directory=TEMPLATES_DIR if os.path.exists(TEMPLATES_DIR) else "templates")


_ASSET_CACHE = {}


def asset(path: str) -> str:
    """URL for a file under /static with a content hash (?v=...) so browsers can cache it forever
    and still pick up changes the moment the file changes."""
    full = os.path.join(STATIC_DIR, path)
    try:
        mtime = os.path.getmtime(full)
    except OSError:
        return f"/static/{path}"
    cached = _ASSET_CACHE.get(path)
    if cached and cached[0] == mtime:
        return cached[1]
    with open(full, "rb") as fh:
        digest = hashlib.sha1(fh.read()).hexdigest()[:10]
    url = f"/static/{path}?v={digest}"
    _ASSET_CACHE[path] = (mtime, url)
    return url


templates.env.globals["asset"] = asset


class CachedStaticFiles(StaticFiles):
    """Static files with sensible caching: hashed URLs (?v=) are immutable for a year, others revalidate."""

    def file_response(self, full_path, stat_result, scope, status_code=200):
        response = super().file_response(full_path, stat_result, scope, status_code)
        if b"v=" in scope.get("query_string", b""):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            response.headers["Cache-Control"] = "public, no-cache"
        return response


def render_template(request: Request, name: str, context: Optional[dict] = None, status_code: int = 200) -> HTMLResponse:
    ctx = context or {}
    ctx["request"] = request
    try:
        return templates.TemplateResponse(request=request, name=name, context=ctx, status_code=status_code)
    except TypeError:
        return templates.TemplateResponse(name, ctx, status_code=status_code)
