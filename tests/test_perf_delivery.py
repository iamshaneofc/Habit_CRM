"""Step 15: delivery performance - compression, asset caching, indexes, pagination, query budgets."""
import glob
import os
import re
import sys
import uuid

os.environ["RATE_LIMIT_DISABLED"] = "1"
os.environ["EMAIL_BACKEND"] = "memory"
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, inspect, text

import database
import timeutil
import web
from main import app
from models import Base

database.check_and_stabilize_db()
database.upgrade_schema()
client = TestClient(app)
PW = "Str0ngPassw0rd!"


def _auth():
    r = client.post("/api/auth/register", json={"email": f"perf_{uuid.uuid4().hex[:10]}@example.com", "password": PW})
    assert r.status_code == 200, r.text
    client.cookies.clear()
    return {"Authorization": f"Bearer {r.json()['token']}"}


# ---------------------------------------------------------------- compression
def test_responses_are_gzipped_when_the_client_accepts_it():
    h = _auth()
    r = client.get("/", headers={**h, "Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers["content-encoding"] == "gzip"
    assert "accept-encoding" in r.headers["vary"].lower()
    assert r.num_bytes_downloaded < len(r.content) * 0.3, (r.num_bytes_downloaded, len(r.content))
    plain = client.get("/", headers={**h, "Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers and plain.text == r.text
    # compression is transparent: tiny API responses still decode to the right JSON
    assert client.get("/health/live", headers={"Accept-Encoding": "gzip"}).json() == {"status": "alive"}
    assert client.get("/static/css/style.css", headers={"Accept-Encoding": "gzip"}).headers.get("content-encoding") == "gzip"


# ---------------------------------------------------------------- asset caching
def test_assets_are_content_hashed_and_cached_immutably():
    html = client.get("/login").text
    urls = re.findall(r'(?:href|src)="(/static/(?:css|js)/[^"]+)"', html)
    assert urls and all(re.search(r"\?v=[0-9a-f]{10}$", u) for u in urls), urls
    hashed = client.get(urls[0])
    assert hashed.status_code == 200
    assert hashed.headers["cache-control"] == "public, max-age=31536000, immutable"
    bare = client.get(urls[0].split("?")[0])
    assert bare.headers["cache-control"] == "public, no-cache"
    etag = bare.headers["etag"]
    assert client.get(urls[0].split("?")[0], headers={"If-None-Match": etag}).status_code == 304


def test_asset_hash_changes_with_file_content():
    path = os.path.join(web.STATIC_DIR, "_asset_hash_probe.txt")
    try:
        with open(path, "w") as f:
            f.write("one")
        os.utime(path, (1_700_000_000, 1_700_000_000))
        first = web.asset("_asset_hash_probe.txt")
        assert web.asset("_asset_hash_probe.txt") == first                      # stable while unchanged
        with open(path, "w") as f:
            f.write("two")
        os.utime(path, (1_700_000_100, 1_700_000_100))
        second = web.asset("_asset_hash_probe.txt")
        assert first != second and second.startswith("/static/_asset_hash_probe.txt?v=")
    finally:
        os.path.exists(path) and os.remove(path)
    assert web.asset("does/not/exist.css") == "/static/does/not/exist.css"      # missing files degrade gracefully


def test_no_template_hardcodes_a_static_css_or_js_url():
    for path in glob.glob(os.path.join(ROOT, "templates", "*.html")):
        html = open(path, encoding="utf-8").read()
        bad = re.findall(r'(?:href|src)="/static/(?:css|js)/[^"]*"', html)
        assert not bad, (os.path.basename(path), bad)


def test_dynamic_responses_are_not_shared_cacheable():
    h = _auth()
    for path in ("/api/habits", "/", "/health/live"):
        assert client.get(path, headers=h).headers["cache-control"] == "private, no-cache", path
    assert client.get("/static/css/style.css").headers["cache-control"].startswith("public")


# ---------------------------------------------------------------- indexes
WANTED = {"habit_logs": "ix_habit_logs_user_date", "notes": "ix_notes_user_date", "habits": "ix_habits_user_active"}


def test_composite_indexes_exist_in_the_live_schema():
    insp = inspect(database.engine)
    for table, name in WANTED.items():
        assert name in {ix["name"] for ix in insp.get_indexes(table)}, name


def test_ensure_indexes_repairs_a_database_created_before_the_indexes_existed():
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with eng.begin() as conn:
        for name in WANTED.values():
            conn.execute(text(f"DROP INDEX {name}"))
    assert not ({ix["name"] for ix in inspect(eng).get_indexes("habit_logs")} & set(WANTED.values()))
    database.sync_missing_columns(eng)
    for table, name in WANTED.items():
        assert name in {ix["name"] for ix in inspect(eng).get_indexes(table)}, name
    assert database.sync_missing_columns(eng) == []                              # idempotent


def test_hot_queries_use_the_composite_indexes():
    if "sqlite" not in str(database.engine.url):
        return
    with database.engine.connect() as conn:
        plan = " ".join(str(r) for r in conn.execute(text(
            "EXPLAIN QUERY PLAN SELECT * FROM habit_logs WHERE user_id = 1 AND date >= '2026-01-01' AND date <= '2026-12-31'")))
        assert "ix_habit_logs_user_date" in plan, plan
        plan = " ".join(str(r) for r in conn.execute(text(
            "EXPLAIN QUERY PLAN SELECT * FROM notes WHERE user_id = 1 AND date = '2026-01-01'")))
        assert "ix_notes_user_date" in plan, plan


# ---------------------------------------------------------------- pagination
def test_notes_listing_is_paginated_and_bounded():
    h = _auth()
    today = timeutil.today().isoformat()
    for i in range(5):
        assert client.post("/api/notes", json={"title": f"n{i}", "content": "c", "date": today}, headers=h).status_code in (200, 201)
    first = client.get("/api/notes?limit=2", headers=h).json()
    assert len(first["notes"]) == 2 and first["has_more"] is True and first["limit"] == 2 and first["offset"] == 0
    last = client.get("/api/notes?limit=2&offset=4", headers=h).json()
    assert len(last["notes"]) == 1 and last["has_more"] is False
    ids = {n["id"] for n in client.get("/api/notes?limit=2", headers=h).json()["notes"]} | \
          {n["id"] for n in client.get("/api/notes?limit=2&offset=2", headers=h).json()["notes"]} | \
          {n["id"] for n in last["notes"]}
    assert len(ids) == 5                                                          # pages do not overlap or skip
    for bad in ("limit=0", "limit=500", "limit=-1", "offset=-1"):
        assert client.get(f"/api/notes?{bad}", headers=h).status_code == 422, bad


# ---------------------------------------------------------------- query budgets
def test_dashboard_query_budget():
    h = _auth()
    counter = {"n": 0}

    def count(conn, cursor, statement, parameters, context, executemany):
        counter["n"] += 1
    event.listen(database.engine, "before_cursor_execute", count)
    try:
        assert client.get("/", headers=h).status_code == 200
        dashboard = counter["n"]
        counter["n"] = 0
        assert client.get("/api/insights", headers=h).status_code == 200
        insights = counter["n"]
    finally:
        event.remove(database.engine, "before_cursor_execute", count)
    assert dashboard <= 16, f"dashboard issued {dashboard} queries (budget 16) - N+1 regression?"
    assert insights <= 8, f"insights issued {insights} queries (budget 8)"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 15 performance tests passed")
