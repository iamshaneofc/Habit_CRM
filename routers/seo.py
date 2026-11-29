"""robots.txt and sitemap.xml for the public pages."""
from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse, Response

import email_service

router = APIRouter()

PUBLIC_PATHS = ["/", "/login", "/register", "/privacy", "/terms"]
PRIVATE_PATHS = ["/api/", "/onboarding", "/monthly", "/notes", "/reset-password", "/verify-email",
                 "/unsubscribe", "/demo-login", "/logout", "/offline"]


def _base(request: Request):
    try:
        return email_service.get_base_url(request)
    except RuntimeError:
        return None  # production without APP_BASE_URL: do not trust the Host header


@router.get("/robots.txt", include_in_schema=False)
async def robots(request: Request):
    lines = ["User-agent: *", "Allow: /"] + [f"Disallow: {p}" for p in PRIVATE_PATHS]
    base = _base(request)
    if base:
        lines.append(f"Sitemap: {base}/sitemap.xml")
    return PlainTextResponse("\n".join(lines) + "\n")


@router.get("/sitemap.xml", include_in_schema=False)
async def sitemap(request: Request):
    base = _base(request)
    if not base:
        return Response(status_code=404)
    urls = "".join(f"<url><loc>{base}{p}</loc></url>" for p in PUBLIC_PATHS)
    xml = f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>'
    return Response(content=xml, media_type="application/xml")
