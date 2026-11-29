"""
Quick performance probe: query counts and wall time for the main pages with a "heavy" account
(10 habits x 365 days of logs, 500 notes). Uses an isolated SQLite database.

    python scripts/benchmark_pages.py
"""
import os
import sys
import tempfile
import time
import uuid
from datetime import timedelta

TMP = tempfile.mkdtemp(prefix="habit_bench_")
os.environ.update({"DB_TYPE": "sqlite", "SQLITE_DB_PATH": os.path.join(TMP, "bench.db"), "DATABASE_URL": "",
                   "SUPABASE_URL": "", "RATE_LIMIT_DISABLED": "1", "EMAIL_BACKEND": "memory", "APP_ENV": "development"})
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import event  # noqa: E402

import database  # noqa: E402
import timeutil  # noqa: E402
from main import app  # noqa: E402
from models import Habit, HabitLog, Note  # noqa: E402


def build_heavy_user(client):
    r = client.post("/api/auth/register", json={"email": f"bench_{uuid.uuid4().hex[:6]}@example.com", "password": "Str0ngPassw0rd!"})
    token, uid = r.json()["token"], r.json()["user"]["id"]
    db = database.SessionLocal()
    try:
        db.query(HabitLog).filter(HabitLog.user_id == uid).delete()
        habits = db.query(Habit).filter(Habit.user_id == uid).all()
        today = timeutil.today()
        for h in habits:
            for off in range(365):
                if (off + h.id) % 3:
                    db.add(HabitLog(user_id=uid, habit_id=h.id, date=today - timedelta(days=off), completed=True, value=2))
        for i in range(500):
            db.add(Note(user_id=uid, title=f"Note {i}", content="x" * 200, date=today - timedelta(days=i % 300)))
        db.commit()
    finally:
        db.close()
    return {"Authorization": f"Bearer {token}"}


def probe(client, headers, path):
    counter = {"n": 0}

    def count(conn, cursor, statement, parameters, context, executemany):
        counter["n"] += 1
    event.listen(database.engine, "before_cursor_execute", count)
    try:
        start = time.perf_counter()
        r = client.get(path, headers=headers)
        ms = (time.perf_counter() - start) * 1000
    finally:
        event.remove(database.engine, "before_cursor_execute", count)
    return r.status_code, counter["n"], ms, f"{len(r.content)/1024:.0f}K -> {r.num_bytes_downloaded/1024:.0f}K", r.headers.get("content-encoding", "-")


if __name__ == "__main__":
    database.check_and_stabilize_db()
    with TestClient(app) as client:
        headers = build_heavy_user(client)
        print(f"{'path':28} {'status':>6} {'queries':>8} {'ms':>8} {"raw->sent":>14} encoding")
        for path in ("/", "/monthly", "/notes", "/api/notes", "/api/insights", "/api/habits", "/api/charts/weekly-data",
                     "/api/analytics/heatmap", "/api/settings/export"):
            status, queries, ms, size, enc = probe(client, headers, path)
            print(f"{path:28} {status:>6} {queries:>8} {ms:>8.0f} {size:>14} {enc}")
