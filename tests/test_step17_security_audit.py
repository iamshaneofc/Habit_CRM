"""Step 17: security audit regression tests (XSS, headers, cookies, route authorisation sweep)."""
import os
import re
import shutil
import subprocess
import sys
import uuid

os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["EMAIL_BACKEND"] = "memory"
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from fastapi.testclient import TestClient

import database
import timeutil
from main import app

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"
EVIL_NAME = "x');alert(1);//<img src=x onerror=alert(2)>"


def _auth():
    r = client.post("/api/auth/register", json={"email": f"audit_{uuid.uuid4().hex[:10]}@example.com", "password": PW})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _inline_handlers(html):
    return re.findall(r'\son[a-z]+="([^"]*)"', html)


# ------------------------------------------------------------------ XSS
def test_client_side_html_builders_escape_hostile_data():
    node = shutil.which("node")
    if not node:
        print("SKIP: node not installed")
        return
    r = subprocess.run([node, os.path.join(ROOT, "tests", "js_escape_test.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "JS escaping tests passed" in r.stdout


def test_server_rendered_pages_neutralise_hostile_habit_and_note_text():
    h = _auth()
    created = client.post("/api/habits", json={"name": EVIL_NAME, "category": "<script>alert(3)</script>", "daily_target": 1}, headers=h)
    assert created.status_code == 200, created.text
    hid = created.json()["habit"]["id"]
    today = timeutil.today().isoformat()
    assert client.post("/api/habits/toggle", json={"habit_id": hid, "date": today, "value": 2}, headers=h).status_code == 200
    assert client.post("/api/habits/notes", json={"habit_id": hid, "date": today, "notes": "<img src=x onerror=alert(4)>"}, headers=h).status_code == 200
    assert client.post("/api/notes", json={"title": "<img src=x onerror=alert(5)>", "content": "<script>alert(6)</script>",
                                           "date": today, "habit_id": hid}, headers=h).status_code in (200, 201)

    for path in ("/", "/notes", "/monthly"):
        html = client.get(path, headers=h).text
        assert "<img src=x onerror" not in html, path
        assert "<script>alert(" not in html, path
        for handler in _inline_handlers(html):
            assert "alert(" not in handler, f"{path}: hostile text reached an inline handler: {handler[:120]}"
    dash = client.get("/", headers=h).text
    assert 'data-habit-name="x&#39;);alert(1);//&lt;img' in dash         # lives in an escaped attribute, not in JS
    # JSON embedded in <script> (habit cache) must not be able to close the script tag
    cache = re.search(r"window\.HABIT_CACHE = (.*?);\s*window\.USER_TZ", dash, flags=re.S).group(1)
    assert "</script" not in cache.lower() and "<img" not in cache


def test_imported_backup_cannot_smuggle_markup_into_pages():
    h = _auth()
    backup = {"export_version": "1.0.0",
              "habits": [{"id": 1, "name": EVIL_NAME, "category": "<b onmouseover=alert(7)>x</b>", "icon": "<svg onload=alert(8)>", "color": "red;background:url(javascript:alert(9))"}],
              "habit_logs": [], "notes": [{"title": "<img src=x onerror=alert(10)>", "content": "<script>alert(11)</script>", "date": "2026-01-01"}]}
    import json
    r = client.post("/api/settings/import", content=json.dumps(backup), headers={**h, "Content-Type": "application/json"})
    assert r.status_code == 200, r.text
    imported = [x for x in client.get("/api/habits", headers=h).json() if "alert(1)" in x["name"]][0]
    assert re.fullmatch(r"#[0-9a-fA-F]{1,8}", imported["color"]), imported["color"]      # CSS injection refused at import
    for path in ("/", "/notes"):
        html = client.get(path, headers=h).text
        assert "<img src=x onerror" not in html and "<svg onload" not in html and "<b onmouseover" not in html, path
        assert "background:url(javascript" not in html, path


# ------------------------------------------------------------------ headers & cookies
def test_security_headers_present():
    r = client.get("/login")
    csp = r.headers["content-security-policy"]
    for directive in ("frame-ancestors 'none'", "base-uri 'self'", "object-src 'none'", "form-action 'self'"):
        assert directive in csp, directive
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"
    assert "camera=()" in r.headers["permissions-policy"]
    assert "strict-origin" in r.headers["referrer-policy"]
    assert "strict-transport-security" not in r.headers        # only meaningful (and only sent) over HTTPS in production


def _run_production(code):
    db_file = os.path.join(ROOT, "tests", "_audit_prod.db")
    if os.path.exists(db_file):
        os.remove(db_file)          # always start from an empty database
    env = dict(os.environ)
    env.update({"APP_ENV": "production", "SECRET_KEY": "x" * 40, "DB_TYPE": "sqlite", "DATABASE_URL": "", "SUPABASE_URL": "",
                "SQLITE_DB_PATH": os.path.join(ROOT, "tests", "_audit_prod.db"), "RATE_LIMIT_DISABLED": "1",
                "EMAIL_BACKEND": "memory", "APP_BASE_URL": "https://habits.example.com"})
    return subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, r'{ROOT}'); {code}"],
                          capture_output=True, text=True, env=env, cwd=ROOT)


def test_production_hardening_hsts_cookie_flags_and_no_public_api_docs():
    code = (
        "import main, database\n"
        "from fastapi.testclient import TestClient\n"
        "database.check_and_stabilize_db(); database.upgrade_schema()\n"
        "c = TestClient(main.app, base_url='https://habits.example.com')\n"
        "r = c.get('/login')\n"
        "assert 'max-age=31536000' in r.headers['strict-transport-security'], r.headers\n"
        "reg = c.post('/api/auth/register', json={'email': 'prod_audit@example.com', 'password': 'Str0ngPassw0rd!'})\n"
        "assert reg.status_code == 200, reg.text\n"
        "cookie = reg.headers['set-cookie'].lower()\n"
        "assert 'httponly' in cookie and 'secure' in cookie and 'samesite=lax' in cookie, cookie\n"
        "for p in ('/docs', '/redoc', '/openapi.json'):\n"
        "    assert c.get(p).status_code == 404, p\n"
        "print('OK')\n"
    )
    r = _run_production(code)
    assert "OK" in r.stdout, r.stdout + r.stderr


# ------------------------------------------------------------------ authorisation sweep
PUBLIC_PREFIXES = ("/static",)
PUBLIC_EXACT = {
    "/", "/login", "/register", "/logout", "/privacy", "/terms", "/offline", "/forgot-password", "/reset-password",
    "/verify-email", "/unsubscribe", "/health", "/health/live", "/manifest.webmanifest", "/sw.js", "/robots.txt",
    "/sitemap.xml", "/demo-login", "/auth/google/login", "/auth/google/callback", "/api/catalog",
    "/api/auth/register", "/api/auth/login", "/api/auth/logout", "/api/auth/demo-login", "/api/auth/forgot-password",
    "/api/auth/reset-password", "/api/auth/verify-email", "/api/reminders/unsubscribe", "/api/internal/send-reminders",
    # interactive API docs: served in development only (see test_production_hardening_*)
    "/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect",
}


def _all_routes():
    """(method, path) for every API/page route. Uses the OpenAPI schema because newer FastAPI versions wrap
    included routers lazily, so app.routes is no longer a flat list."""
    for path, ops in app.openapi()["paths"].items():
        for method in ops:
            if method.upper() in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                yield method.upper(), path


def test_every_non_public_route_rejects_anonymous_requests():
    client.cookies.clear()
    checked = 0
    offenders = []
    for method, path in _all_routes():
        if path in PUBLIC_EXACT or path.startswith(PUBLIC_PREFIXES):
            continue
        concrete = re.sub(r"\{[^}]+\}", "1", path)
        resp = client.request(method, concrete, json={} if method in ("POST", "PUT", "PATCH") else None, follow_redirects=False)
        checked += 1
        if resp.status_code in (200, 201, 202, 204):
            offenders.append((method, path, resp.status_code))
    assert checked > 30, checked
    assert not offenders, f"routes reachable without authentication: {offenders}"


def test_cross_origin_state_changes_are_blocked_everywhere():
    h = _auth()
    for method, path in (("POST", "/api/habits"), ("POST", "/api/settings/import"), ("POST", "/api/account/delete"),
                         ("PUT", "/api/settings"), ("POST", "/api/auth/logout-all")):
        r = client.request(method, path, json={}, headers={**h, "Origin": "https://evil.example"})
        assert r.status_code == 403, (method, path, r.status_code)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 17 security-audit tests passed")
