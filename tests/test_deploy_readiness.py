"""Deployment readiness: the exact commands CI / Render run must work from a clean checkout."""
import os
import re
import sqlite3
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def test_alembic_cli_upgrade_head_on_clean_database():
    """`alembic upgrade head` is Render's build command; it must work with the shipped alembic.ini."""
    with tempfile.TemporaryDirectory() as tmp:
        db_path = os.path.join(tmp, "deploy_check.db")
        env = {k: v for k, v in os.environ.items()}
        env.update({"DB_TYPE": "sqlite", "SQLITE_DB_PATH": db_path, "DATABASE_URL": "", "POSTGRES_URL": "",
                    "POSTGRES_URL_NON_POOLING": "", "SUPABASE_URL": "", "APP_ENV": "development"})
        r = subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=ROOT, env=env,
                           capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, r.stdout + r.stderr

        conn = sqlite3.connect(db_path)
        try:
            tables = {row[0] for row in conn.execute("select name from sqlite_master where type='table'")}
            assert {"users", "habits", "habit_logs", "notes", "auth_tokens", "rate_limit_events", "streak_freezes"} <= tables
            user_cols = {row[1] for row in conn.execute("pragma table_info(users)")}
            assert {"token_version", "email_verified", "reminders_enabled", "timezone"} <= user_cols
            head = conn.execute("select version_num from alembic_version").fetchone()[0]
        finally:
            conn.close()

        heads = subprocess.run([sys.executable, "-m", "alembic", "heads"], cwd=ROOT, env=env,
                               capture_output=True, text=True, timeout=60)
        assert head in heads.stdout and len(heads.stdout.strip().splitlines()) == 1, heads.stdout  # single head, applied


def test_runtime_requirements_are_pinned():
    """Unpinned ranges let CI/Render pick up breaking major releases (this broke CI once)."""
    with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as f:
        lines = [l.strip() for l in f if l.strip() and not l.strip().startswith("#")]
    assert lines, "requirements.txt is empty"
    for line in lines:
        assert re.match(r"^[A-Za-z0-9_.\-]+(\[[A-Za-z0-9_,\-]+\])?==\S+$", line), f"not pinned with ==: {line}"
    names = {re.split(r"[=\[]", l)[0].lower() for l in lines}
    assert {"fastapi", "starlette", "sqlalchemy", "pydantic", "bcrypt", "pyjwt", "tzdata"} <= names


def test_dev_requirements_include_test_client_dependency():
    with open(os.path.join(ROOT, "requirements-dev.txt"), encoding="utf-8") as f:
        text = f.read()
    assert re.search(r"^httpx2?==", text, flags=re.M), "starlette.testclient needs an HTTP client package"


def test_render_blueprint_commands_exist():
    text = open(os.path.join(ROOT, "render.yaml"), encoding="utf-8").read()
    assert "alembic upgrade head" in text and "healthCheckPath: /health" in text and "SECRET_KEY" in text


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All deploy-readiness tests passed")
