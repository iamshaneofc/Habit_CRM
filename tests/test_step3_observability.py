"""Step 3: health checks, request tracing, logging, CI config."""
import json
import logging
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from fastapi.testclient import TestClient
import database
from main import app
from observability import JsonFormatter, init_sentry

database.check_and_stabilize_db()
client = TestClient(app)


def test_liveness_and_readiness():
    assert client.get("/health/live").json() == {"status": "alive"}
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["database"] == "ok"


def test_readiness_returns_503_when_db_down(monkeypatch=None):
    real = database.engine
    class Broken:
        def connect(self):
            raise RuntimeError("db down")
    database.engine = Broken()
    try:
        r = client.get("/health")
        assert r.status_code == 503 and r.json()["status"] == "unhealthy"
        assert "db down" not in r.text
    finally:
        database.engine = real


def test_request_id_header_generated_and_echoed():
    r = client.get("/health/live")
    assert len(r.headers["x-request-id"]) >= 16
    r = client.get("/health/live", headers={"X-Request-ID": "abc-123"})
    assert r.headers["x-request-id"] == "abc-123"
    r = client.get("/health/live", headers={"X-Request-ID": "bad id\"<script>"})
    assert r.headers["x-request-id"] != 'bad id"<script>'


def test_json_formatter():
    rec = logging.LogRecord("x", logging.INFO, __file__, 1, "hello %s", ("w",), None)
    rec.request_id = "r1"
    out = json.loads(JsonFormatter().format(rec))
    assert out["msg"] == "hello w" and out["request_id"] == "r1" and out["level"] == "INFO"


def test_sentry_disabled_without_dsn():
    os.environ.pop("SENTRY_DSN", None)
    assert init_sentry() is False


def test_ci_workflow_present():
    path = os.path.join(os.path.dirname(__file__), "..", ".github", "workflows", "ci.yml")
    text = open(path, encoding="utf-8").read()
    assert "run_all_tests.py" in text and "alembic upgrade head" in text


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 3 tests passed")
