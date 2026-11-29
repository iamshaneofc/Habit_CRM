"""Step 2: production configuration hardening."""
import os
import subprocess
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def _run(env_overrides, code="import main; print('STARTED')"):
    env = {k: v for k, v in os.environ.items() if k not in ("SECRET_KEY", "APP_ENV", "CORS_ORIGINS", "VERCEL")}
    env.update({"SECRET_KEY": "", "CORS_ORIGINS": "", "DB_TYPE": "sqlite", "SQLITE_DB_PATH": os.path.join(ROOT, "tests", "_cfg_test.db")})
    env.update(env_overrides)
    return subprocess.run(
        [sys.executable, "-c", f"import sys; sys.path.insert(0, r'{ROOT}'); {code}"],
        capture_output=True, text=True, env=env, cwd=ROOT,
    )


def test_production_requires_secret_key():
    r = _run({"APP_ENV": "production"})
    assert r.returncode != 0 and "SECRET_KEY" in r.stderr


def test_production_rejects_short_secret():
    r = _run({"APP_ENV": "production", "SECRET_KEY": "short"})
    assert r.returncode != 0


def test_production_rejects_wildcard_cors():
    r = _run({"APP_ENV": "production", "SECRET_KEY": "x" * 40, "CORS_ORIGINS": "*"})
    assert r.returncode != 0 and "CORS" in r.stderr


def test_production_starts_with_strong_secret():
    r = _run({"APP_ENV": "production", "SECRET_KEY": "x" * 40})
    assert r.returncode == 0 and "STARTED" in r.stdout, r.stderr


def test_development_starts_without_secret():
    r = _run({"APP_ENV": "development"})
    assert r.returncode == 0, r.stderr


def test_production_hides_tracebacks_and_cors_is_restricted():
    code = (
        "import main\n"
        "from fastapi.testclient import TestClient\n"
        "@main.app.get('/_boom')\n"
        "def boom(): raise ValueError('secret-detail')\n"
        "c = TestClient(main.app, raise_server_exceptions=False)\n"
        "r = c.get('/_boom')\n"
        "assert r.status_code == 500 and 'secret-detail' not in r.text and 'traceback' not in r.text, r.text\n"
        "r = c.get('/login', headers={'Origin': 'https://evil.example'})\n"
        "assert 'access-control-allow-origin' not in r.headers, r.headers\n"
        "print('OK')\n"
    )
    r = _run({"APP_ENV": "production", "SECRET_KEY": "x" * 40}, code)
    assert "OK" in r.stdout, r.stdout + r.stderr


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("All Step 2 tests passed")
