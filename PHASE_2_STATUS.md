# Habit CRM — Phase 2: Production Readiness & Growth (status)

17 steps, each committed with passing tests. The master runner (`python run_all_tests.py`) grew from 14 to **34 suites**.

| # | Step | Commit |
| :-: | :-- | :-- |
| 1 | Repo cleanup (diagnostic script moved to `scripts/`, personal PDFs ignored, all suites registered) | `e07715e` |
| 2 | Production hardening (enforced `SECRET_KEY`, CORS allow-list, hidden tracebacks, backup script) | `0c59ab5` |
| 3 | CI workflow, `/health` probes, request IDs, JSON logging, optional Sentry; tests isolated on throw-away SQLite | `df529f5` |
| 4 | DB-backed rate limits, account lockout, password policy, CSRF origin check, session revocation | `ce9e825` |
| 16 | Refactor: `main.py` split into `routers/`, `schemas.py`, `web.py` *(done early on purpose)* | `76e77d7` |
| 5 | Password reset (hashed single-use tokens, email service) | `e5d70b0` |
| 6 | Email verification | `f5c068c` |
| 7 | Per-user timezones | `1ea1741` |
| 8 | Data rights: CSV/JSON export, safe import, account deletion, Privacy & Terms | `ac6ce0f` |
| 9 | Flexible schedules + streak freezes | `93093d8` |
| 10 | Daily email reminders + scheduler endpoint/workflow | `364d630` |
| 11 | Installable PWA + offline check-ins | `b559d71` |
| — | **Fix:** CI had been red (unpinned deps); `alembic upgrade head` failed from the CLI (Render build) | `cb8be0c` |
| 12 | Insights + weekly summary email | `dbf8746` |
| 13 | Landing page, starter packs, empty/error states, SEO; closed anonymous data access | `4c22ef8` |
| 14 | Continue with Google (OIDC + PKCE) | `ba99d8d` |
| 15 | Performance: gzip (−93% transfer), hashed immutable assets, composite indexes, pagination | `b3088dd` |
| 17 | Final QA & release gate: security audit + fixes, dependency upgrade/pins, docs | *(this commit)* |

## Release gate results
- **Tests:** 34/34 suites pass on a clean Python 3.12 virtualenv built from the pinned requirements (Linux CI parity) and on the developer machine; `alembic upgrade head` succeeds on an empty database (single migration head).
- **Security audit:** see `docs/SECURITY.md` → *Audit log*. Added regression tests for XSS, headers/cookies, and an authorisation sweep over every route.
- **Dependencies:** pinned; `pip-audit` reports no known vulnerabilities.
- **Performance:** dashboard 415 KB → 28 KB transferred; ≤ 16 queries per dashboard load (enforced by a test).

## Before real users arrive (cannot be done in code)
1. Provision PostgreSQL + automated backups; set `APP_ENV`, `SECRET_KEY`, `APP_BASE_URL`, SMTP (see `docs/DEPLOYMENT.md`).
2. Add `APP_URL` and `CRON_SECRET` as GitHub secrets to activate reminders.
3. Create Google OAuth credentials (optional).
4. Have the Privacy Policy and Terms reviewed; set `CONTACT_EMAIL`.
