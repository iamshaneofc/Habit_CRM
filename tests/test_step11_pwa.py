"""Step 11: installable PWA (manifest, icons, service worker, offline page, offline check-in queue)."""
import json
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
from main import app

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"


def _auth():
    r = client.post("/api/auth/register", json={"email": f"pwa_{uuid.uuid4().hex[:10]}@example.com", "password": PW})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def test_manifest_is_installable():
    r = client.get("/manifest.webmanifest")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/manifest+json")
    m = r.json()
    for field in ("name", "short_name", "start_url", "scope", "display", "background_color", "theme_color", "icons"):
        assert m.get(field), field
    assert m["display"] in ("standalone", "fullscreen", "minimal-ui")
    sizes = {(i["sizes"], i.get("purpose", "any")) for i in m["icons"]}
    assert ("192x192", "any") in sizes and ("512x512", "any") in sizes and ("512x512", "maskable") in sizes
    for icon in m["icons"]:
        assert client.get(icon["src"]).status_code == 200, icon["src"]
    for shortcut in m.get("shortcuts", []):
        assert shortcut["url"].startswith("/")


def test_icons_have_declared_dimensions():
    from PIL import Image
    for name, expected in (("icon-192.png", (192, 192)), ("icon-512.png", (512, 512)),
                           ("icon-maskable-512.png", (512, 512)), ("apple-touch-icon.png", (180, 180)),
                           ("favicon-32.png", (32, 32))):
        with Image.open(os.path.join(ROOT, "static", "icons", name)) as im:
            assert im.size == expected, (name, im.size)


def test_service_worker_served_from_root_with_safe_headers():
    r = client.get("/sw.js")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/javascript")
    assert r.headers["service-worker-allowed"] == "/"
    assert "no-cache" in r.headers["cache-control"]
    assert "addEventListener(\"fetch\"" in r.text


def test_service_worker_precache_list_is_all_reachable():
    src = client.get("/sw.js").text
    block = re.search(r"const PRECACHE = \[(.*?)\];", src, flags=re.S).group(1)
    urls = re.findall(r'"([^"]+)"', block)
    assert "/offline" in urls and len(urls) >= 6
    for url in urls:
        # an unreachable URL would make cache.addAll() reject and the whole install fail
        assert client.get(url).status_code == 200, url


def test_service_worker_never_caches_user_data():
    src = client.get("/sw.js").text
    assert 'url.pathname.startsWith("/api/")' in src          # API passthrough
    assert "response.redirected" in src                         # never cache a redirect-to-login page
    for path in ("/api/auth/logout", "/logout", "/api/auth/login", "/api/account/delete"):
        assert f'"{path}"' in src                               # session changes wipe the page cache
    assert "CLEAR_PAGES" in src


def test_offline_page_is_public():
    client.cookies.clear()
    r = client.get("/offline")
    assert r.status_code == 200 and "offline" in r.text.lower()


def test_pages_link_manifest_and_pwa_script():
    h = _auth()
    pages = {"/": client.get("/", headers=h), "/notes": client.get("/notes", headers=h),
             "/monthly": client.get("/monthly", headers=h), "/login": client.get("/login"),
             "/register": client.get("/register")}
    for path, resp in pages.items():
        assert resp.status_code == 200, path
        assert 'rel="manifest" href="/manifest.webmanifest"' in resp.text, path
        assert "/static/js/pwa.js" in resp.text, path
        assert 'name="theme-color"' in resp.text and "apple-touch-icon" in resp.text, path


def test_app_js_routes_checkins_through_offline_queue():
    js = open(os.path.join(ROOT, "static", "js", "app.js"), encoding="utf-8").read()
    assert js.count("postCheckinWithOffline(") >= 3          # definition + the two call sites
    assert "Saved offline" in js


def test_js_files_are_syntactically_valid_and_queue_logic_works():
    node = shutil.which("node")
    if not node:
        print("SKIP: node not installed")
        return
    for f in ("static/sw.js", "static/js/pwa.js", "static/js/app.js"):
        r = subprocess.run([node, "--check", os.path.join(ROOT, f)], capture_output=True, text=True)
        assert r.returncode == 0, f"{f}: {r.stderr}"
    r = subprocess.run([node, os.path.join(ROOT, "tests", "pwa_queue_test.js")], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PWA queue tests passed" in r.stdout


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 11 tests passed")
