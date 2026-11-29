"""
Habit CRM - Master Automated Test Runner & Regression Safety Suite
==================================================================
Runs all domain, security, navigation, streak, chart, and isolation
tests across all 12 test suites.
Usage:
    python run_all_tests.py
"""
import os
import sys
import subprocess
import time

ROOT = os.path.dirname(os.path.abspath(__file__))
TEST_DB = os.path.join(ROOT, "tests", "_runner_test.db")


def isolated_env():
    """Environment that forces every suite onto a throw-away SQLite DB.

    Prevents tests from ever touching a real/remote database configured in .env
    (python-dotenv never overrides variables that are already set, even to "").
    """
    env = dict(os.environ)
    env.update({
        "APP_ENV": "development",
        "DB_TYPE": "sqlite",
        "SQLITE_DB_PATH": TEST_DB,
        "DATABASE_URL": "",
        "POSTGRES_URL": "",
        "POSTGRES_URL_NON_POOLING": "",
        "SUPABASE_URL": "",
        "SENTRY_DSN": "",
        "RATE_LIMIT_DISABLED": "1",  # suites share one DB; suites that test the limiter re-enable it
    })
    return env

TEST_SUITES = [
    ("Step 6: Dates & Weekly Boundaries", "tests/test_step6_dates.py"),
    ("Step 7: Habit CRUD & Archival", "tests/test_step7_crud_archival.py"),
    ("Step 8: Habit Logs & Reflection Notes", "tests/test_step8_habit_logs.py"),
    ("Step 9: Metrics, Streaks & Analytics", "tests/test_step9_metrics_streaks.py"),
    ("Step 10: Dynamic Charts & Data Endpoints", "tests/test_step10_charts.py"),
    ("Step 11: Controls & Form Validation", "tests/test_step11_controls.py"),
    ("Step 12: Desktop Layout & Grid Structure", "tests/test_step12_ui_layout.py"),
    ("Step 13: Top Performer & Consistency Insights", "tests/test_step13_visual_elements.py"),
    ("Step 14: Responsive Breakpoints & Accessibility", "tests/test_step14_responsive_a11y.py"),
    ("Step 15: Security Hardening & Rate Limiting", "tests/test_step15_security.py"),
    ("Step 16: Cross-User Isolation & Auth Boundaries", "tests/test_step16_user_isolation.py"),
    ("Step 16: Alembic Migrations on Fresh DB", "tests/test_step16_migrations.py"),
    ("Step 17: Performance & Query Optimization", "tests/test_step17_performance.py"),
    ("Step 18: 20-Point End-to-End User Journey", "tests/test_step18_e2e_journey.py"),
    ("Step 2 (v2): Production Config Hardening", "tests/test_step2_prod_config.py"),
    ("Step 3: Observability & Health", "tests/test_step3_observability.py"),
    ("Step 4: Security (limits, lockout, revocation, CSRF)", "tests/test_step4_security.py"),
    ("Step 5: Password Reset", "tests/test_step5_password_reset.py"),
    ("Step 6: Email Verification", "tests/test_step6_email_verification.py"),
    ("Step 7: Per-User Timezones", "tests/test_step7_timezones.py"),
    ("Step 8: Data Rights (export/import/delete/legal)", "tests/test_step8_data_rights.py"),
    ("Step 9: Schedules & Streak Freezes", "tests/test_step9_schedules.py"),
    ("Step 10: Email Reminders", "tests/test_step10_reminders.py"),
    ("Step 11: PWA & Offline Check-ins", "tests/test_step11_pwa.py"),
    ("Deploy readiness (alembic CLI, pinned deps)", "tests/test_deploy_readiness.py"),
    ("Step 12: Insights & Weekly Summary", "tests/test_step12_insights.py"),
    ("Step 13: Landing, Starter Packs, Empty/Error States", "tests/test_step13_landing_onboarding.py"),
    ("Step 14: Google Sign-in", "tests/test_step14_google_login.py"),
    ("Step 15: Delivery Performance (gzip, caching, indexes)", "tests/test_perf_delivery.py"),
    ("Step 17: Security Audit (XSS, headers, authz sweep)", "tests/test_step17_security_audit.py"),
    ("Notes API", "tests/test_notes_api.py"),
    ("Settings & Notifications API", "tests/test_settings_api.py"),
    ("Focus OS Features", "tests/test_focus_os_features.py"),
    ("V2 Features", "tests/test_v2_features.py"),
]

def main():
    print("=" * 70)
    print("          HABIT CRM — PHASE 1 MASTER AUTOMATED TEST SUITE          ")
    print("=" * 70)
    print(f"Executing {len(TEST_SUITES)} test suites (optionally filtered by argv substrings)...\n")

    if os.path.exists(TEST_DB):
        os.remove(TEST_DB)
    start_total = time.time()
    results = []
    any_failed = False

    selected = [(n, sc) for n, sc in TEST_SUITES if not sys.argv[1:] or any(a in sc for a in sys.argv[1:])]
    for name, script in selected:
        suite_start = time.time()
        print(f"--> Running: {name} ({script})...", end=" ", flush=True)
        res = subprocess.run(
            [sys.executable, script],
            capture_output=True,
            text=True,
            env=isolated_env(),
        )
        elapsed = round(time.time() - suite_start, 2)
        if res.returncode == 0:
            print(f"[PASS] ({elapsed}s)")
            results.append((name, script, "PASS", elapsed, ""))
        else:
            print(f"[FAIL] ({elapsed}s)")
            error_preview = (res.stderr or res.stdout)[-350:].strip()
            results.append((name, script, "FAIL", elapsed, error_preview))
            any_failed = True

    total_time = round(time.time() - start_total, 2)
    print("\n" + "=" * 70)
    print("                          TEST SUMMARY REPORT                      ")
    print("=" * 70)
    for name, script, status, elapsed, err in results:
        status_tag = f"[{status}]"
        print(f"{status_tag:8} {name:<46} ({elapsed}s)")
        if err:
            print(f"         Error: {err}\n")

    print("-" * 70)
    passed_count = sum(1 for r in results if r[2] == "PASS")
    print(f"Total Suites: {len(selected)} | Passed: {passed_count} | Failed: {len(selected) - passed_count}")
    print(f"Total Execution Time: {total_time}s")
    print("=" * 70)

    if any_failed:
        sys.exit(1)
    else:
        print("\nAll test suites passed successfully! Regression coverage confirmed.\n")
        sys.exit(0)

if __name__ == "__main__":
    main()
