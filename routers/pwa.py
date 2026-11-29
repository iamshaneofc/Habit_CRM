"""PWA endpoints: service worker (must live at the site root for full scope), manifest and offline page."""
import os

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, HTMLResponse

from web import STATIC_DIR, render_template

router = APIRouter()


@router.get("/sw.js", include_in_schema=False)
async def service_worker():
    return FileResponse(
        os.path.join(STATIC_DIR, "sw.js"),
        media_type="application/javascript",
        headers={"Cache-Control": "no-cache", "Service-Worker-Allowed": "/"},
    )


@router.get("/manifest.webmanifest", include_in_schema=False)
async def manifest():
    return FileResponse(
        os.path.join(STATIC_DIR, "manifest.webmanifest"),
        media_type="application/manifest+json",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/offline", response_class=HTMLResponse, include_in_schema=False)
async def offline_page(request: Request):
    return render_template(request, "offline.html")
