"""Step 13: landing page, SEO files, starter packs, empty & error states."""
import json
import os
import re
import subprocess
import sys
import uuid
import xml.etree.ElementTree as ET

os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["EMAIL_BACKEND"] = "memory"
os.environ["APP_BASE_URL"] = "https://habits.example.com"
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from fastapi.testclient import TestClient
import database
from catalog import DOMAIN_CATALOG, STARTER_PACKS
from main import app
from models import Habit, HabitLog, User

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"
BROWSER = {"Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}


def _user(onboarded=False):
    email = f"land_{uuid.uuid4().hex[:10]}@example.com"
    r = client.post("/api/auth/register", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    db = database.SessionLocal()
    try:
        u = db.query(User).filter(User.email == email).first()
        u.onboarding_completed = onboarded
        db.commit()
        uid = u.id
    finally:
        db.close()
    return uid, {"Authorization": f"Bearer {r.json()['token']}"}


# ------------------------------------------------------------------ landing + SEO
def test_landing_for_signed_out_visitors():
    client.cookies.clear()
    r = client.get("/")
    assert r.status_code == 200
    html = r.text
    assert "<title>Habit CRM" in html and 'lang="en"' in html and 'name="viewport"' in html
    assert html.count("<h1") == 1                                    # one H1 for SEO / a11y
    for needle in ('href="/register"', 'href="/demo-login"', 'href="/login"', 'href="/privacy"', 'href="/terms"',
                   'id="features"', 'id="how"', 'id="faq"', 'class="skip-link"'):
        assert needle in html, needle
    assert 'name="description"' in html and 'property="og:title"' in html
    assert '<link rel="canonical" href="https://habits.example.com/">' in html
    ld = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, flags=re.S).group(1)
    assert json.loads(ld)["@type"] == "SoftwareApplication"
    assert client.get("/static/css/landing.css").status_code == 200
    # no third-party scripts
    assert [s for s in re.findall(r'<script[^>]+src="([^"]+)"', html) if s.startswith("http")] == []


def test_signed_in_users_see_the_dashboard_not_the_landing_page():
    _, h = _user()
    page = client.get("/", headers=h).text
    assert 'class="lp-hero"' not in page and 'id="settings-modal"' in page


def test_private_pages_still_redirect():
    client.cookies.clear()
    for path in ("/monthly", "/notes", "/onboarding"):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"] == "/login", path


def test_robots_and_sitemap():
    r = client.get("/robots.txt")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    assert "Disallow: /api/" in r.text and "Sitemap: https://habits.example.com/sitemap.xml" in r.text
    s = client.get("/sitemap.xml")
    assert s.status_code == 200 and "xml" in s.headers["content-type"]
    ns = {"s": "http://www.sitemaps.org/schemas/sitemap/0.9"}
    locs = [e.text for e in ET.fromstring(s.text).findall("s:url/s:loc", ns)]
    assert "https://habits.example.com/" in locs and "https://habits.example.com/privacy" in locs
    assert not any("/api/" in l or "/notes" in l for l in locs)


def test_sitemap_refuses_to_trust_host_header_in_production():
    code = (
        "import main\n"
        "from fastapi.testclient import TestClient\n"
        "c = TestClient(main.app)\n"
        "assert c.get('/sitemap.xml').status_code == 404\n"
        "r = c.get('/robots.txt'); assert r.status_code == 200 and 'Sitemap:' not in r.text\n"
        "print('OK')\n"
    )
    env = {k: v for k, v in os.environ.items() if k not in ("APP_BASE_URL",)}
    env.update({"APP_ENV": "production", "SECRET_KEY": "x" * 40, "APP_BASE_URL": "", "DB_TYPE": "sqlite",
                "SQLITE_DB_PATH": os.path.join(ROOT, "tests", "_seo_test.db"), "DATABASE_URL": "", "SUPABASE_URL": ""})
    r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, r'{ROOT}'); {code}"],
                       capture_output=True, text=True, env=env, cwd=ROOT)
    assert "OK" in r.stdout, r.stdout + r.stderr


# ------------------------------------------------------------------ starter packs
def test_starter_packs_reference_real_domains():
    ids = {d["id"] for d in DOMAIN_CATALOG}
    pack_ids = [p["id"] for p in STARTER_PACKS]
    assert len(pack_ids) == len(set(pack_ids)) >= 4
    for p in STARTER_PACKS:
        assert p["name"] and p["tagline"] and p["icon"]
        assert 3 <= len(p["domain_ids"]) <= 10
        assert len(p["domain_ids"]) == len(set(p["domain_ids"])), p["id"]
        assert set(p["domain_ids"]) <= ids, (p["id"], set(p["domain_ids"]) - ids)


def test_onboarding_renders_packs_and_a_pack_can_be_activated():
    uid, h = _user()
    page = client.get("/onboarding", headers=h)
    assert page.status_code == 200
    for p in STARTER_PACKS:
        assert f'data-pack-id="{p["id"]}"' in page.text
    assert "applyStarterPack" in page.text

    pack = STARTER_PACKS[0]
    by_id = {d["id"]: d for d in DOMAIN_CATALOG}
    payload = {"display_name": "Pack User", "domains": [
        {"name": by_id[i]["name"], "category": by_id[i]["category"], "icon": by_id[i]["icon"],
         "color": by_id[i]["color"], "subtopics": by_id[i]["subtopics"][:3]} for i in pack["domain_ids"]]}
    r = client.post("/api/onboarding/complete", json=payload, headers=h)
    assert r.status_code == 200, r.text
    db = database.SessionLocal()
    try:
        names = {x.name for x in db.query(Habit).filter(Habit.user_id == uid)}
    finally:
        db.close()
    assert names == {by_id[i]["name"] for i in pack["domain_ids"]}


# ------------------------------------------------------------------ empty state
def test_empty_state_is_shown_and_defaults_are_not_recreated_after_onboarding():
    uid, h = _user(onboarded=True)
    db = database.SessionLocal()
    try:
        db.query(HabitLog).filter(HabitLog.user_id == uid).delete()   # SQLite does not enforce FK cascades
        db.query(Habit).filter(Habit.user_id == uid).delete()
        db.commit()
    finally:
        db.close()
    page = client.get("/", headers=h)
    assert page.status_code == 200
    assert 'id="empty-habits-state"' in page.text and "Pick a starter pack" in page.text and "openHabitModal()" in page.text
    db = database.SessionLocal()
    try:
        assert db.query(Habit).filter(Habit.user_id == uid).count() == 0   # not silently re-seeded
    finally:
        db.close()


def test_fresh_account_without_onboarding_still_gets_starter_data():
    uid, h = _user(onboarded=False)
    db = database.SessionLocal()
    try:
        db.query(HabitLog).filter(HabitLog.user_id == uid).delete()   # SQLite does not enforce FK cascades
        db.query(Habit).filter(Habit.user_id == uid).delete()
        db.commit()
    finally:
        db.close()
    page = client.get("/", headers=h)
    assert 'id="empty-habits-state"' not in page.text
    db = database.SessionLocal()
    try:
        assert db.query(Habit).filter(Habit.user_id == uid).count() > 0
    finally:
        db.close()


# ------------------------------------------------------------------ error states
def test_html_error_pages_for_browsers_json_for_apis():
    client.cookies.clear()
    html = client.get("/definitely-not-a-page", headers=BROWSER)
    assert html.status_code == 404 and "text/html" in html.headers["content-type"]
    assert "Page not found" in html.text and 'href="/"' in html.text
    js = client.get("/definitely-not-a-page")                              # default Accept: */*
    assert js.status_code == 404 and js.json() == {"detail": "Not Found"}
    api = client.get("/api/auth/me", headers=BROWSER)                      # API paths always stay JSON
    assert api.status_code == 401 and api.json()["detail"]
    post = client.post("/definitely-not-a-page", headers=BROWSER)         # only GET navigations get pages
    assert post.status_code in (404, 405) and "application/json" in post.headers["content-type"]


def test_production_500_is_a_friendly_page_without_details():
    code = (
        "import main\n"
        "from fastapi.testclient import TestClient\n"
        "@main.app.get('/_boom')\n"
        "def boom(): raise ValueError('secret-detail')\n"
        "c = TestClient(main.app, raise_server_exceptions=False)\n"
        "r = c.get('/_boom', headers={'Accept': 'text/html'})\n"
        "assert r.status_code == 500 and 'text/html' in r.headers['content-type'], r.text\n"
        "assert 'Something went wrong' in r.text and 'secret-detail' not in r.text and 'Traceback' not in r.text\n"
        "r = c.get('/_boom')\n"
        "assert r.status_code == 500 and r.json() == {'error': 'Internal server error'}\n"
        "print('OK')\n"
    )
    env = dict(os.environ)
    env.update({"APP_ENV": "production", "SECRET_KEY": "x" * 40, "DB_TYPE": "sqlite", "DATABASE_URL": "", "SUPABASE_URL": "",
                "SQLITE_DB_PATH": os.path.join(ROOT, "tests", "_err_test.db")})
    r = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, r'{ROOT}'); {code}"],
                       capture_output=True, text=True, env=env, cwd=ROOT)
    assert "OK" in r.stdout, r.stdout + r.stderr


def test_anonymous_visitors_cannot_touch_shared_data():
    """Notes/settings used to fall back to a shared 'unowned' bucket for signed-out requests."""
    client.cookies.clear()
    checks = [
        ("GET", "/api/notes", None), ("POST", "/api/notes", {"title": "x", "content": "y", "date": "2026-01-01"}),
        ("GET", "/api/notes/calendar-summary", None), ("PUT", "/api/notes/1", {"title": "x"}), ("DELETE", "/api/notes/1", None),
        ("POST", "/api/notes/1/pin", None),
        ("GET", "/api/settings", None), ("PUT", "/api/settings", {"display_name": "hacked"}),
        ("GET", "/api/settings/weekly-goals", None), ("PUT", "/api/settings/weekly-goals", {"goals": ["x"]}),
        ("GET", "/api/settings/export", None), ("GET", "/api/notifications", None),
    ]
    for method, path, body in checks:
        r = client.request(method, path, json=body) if body is not None else client.request(method, path)
        assert r.status_code == 401, f"{method} {path} -> {r.status_code}"
    r = client.get("/notes", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"


def test_auth_pages_show_friendly_network_errors():
    for name in ("login", "register", "forgot_password", "reset_password"):
        html = open(os.path.join(ROOT, "templates", f"{name}.html"), encoding="utf-8").read()
        assert "Can't reach the server" in html, name


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 13 tests passed")
