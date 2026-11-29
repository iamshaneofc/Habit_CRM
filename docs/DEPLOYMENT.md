# Deployment guide

This guide takes Habit CRM from your laptop to a public, production-ready deployment. It assumes
[Render](https://render.com) (the repo ships a `render.yaml` blueprint), but nothing is Render-specific except that file.

## 1. Pick one hosting model

| Model | Verdict |
| :-- | :-- |
| **Long-running web service + managed PostgreSQL** (Render, Fly.io, Railway, a VM) | ✅ Recommended |
| Serverless (Vercel) | ⚠️ Works (rate limits are DB-backed), but cold starts and connection limits need `NullPool`/pooled URLs. `vercel.json` is kept for this path; the reminder scheduler and cron endpoint still need an external trigger. |

## 2. Required environment variables (production)

| Variable | Required | Purpose |
| :-- | :-: | :-- |
| `APP_ENV=production` | ✅ | Enables fail-fast config checks, `Secure` cookies, HSTS, generic error pages, hides `/docs` |
| `SECRET_KEY` | ✅ | ≥ 32 random chars (`python -c "import secrets; print(secrets.token_urlsafe(48))"`). The app **refuses to start** without it. Rotating it signs everyone out. |
| `DATABASE_URL` (or `RDS_*`) + `DB_TYPE=postgres` | ✅ | PostgreSQL connection |
| `APP_BASE_URL` | ✅ | Public URL, e.g. `https://habits.example.com`. Used in email links, sitemap and Google OAuth. Never derived from the `Host` header in production. |
| `EMAIL_BACKEND=smtp` + `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` | ✅ for real users | Password reset, verification, reminders. Works with SES, SendGrid, Mailgun, Postmark, Gmail app passwords… |
| `CRON_SECRET` | for reminders | Protects `POST /api/internal/send-reminders` (disabled when unset) |
| `CONTACT_EMAIL` | recommended | Shown on the Privacy/Terms pages |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | optional | Enables **Continue with Google** |
| `SENTRY_DSN` | optional | Error monitoring (no PII is sent) |
| `CORS_ORIGINS` | optional | Only if a separate front-end origin must call the API with cookies. Never `*`. |
| `LOG_LEVEL` | optional | `INFO` (default) |

`.env.example` documents every variable.

## 3. Deploy on Render

1. Push this repo to GitHub. In Render choose **New → Blueprint** and select the repo (`render.yaml` creates the web service and a Postgres database).
2. Build runs `pip install -r requirements.txt && alembic upgrade head`; health checks hit `/health` (returns 503 if the database is unreachable).
3. In the service's **Environment** tab add `APP_BASE_URL`, the SMTP settings, `CRON_SECRET` and (optionally) Google/Sentry values. `SECRET_KEY` is generated for you.
4. Open the URL. Register an account → check that the verification email arrives.

## 4. Reminders and weekly summaries (scheduler)

Reminders are triggered by calling the job every ~15 minutes; it is safe to call more often (each user gets at most one reminder per local day).

* **GitHub Actions (free):** add repository secrets `APP_URL` (e.g. `https://habits.example.com`) and `CRON_SECRET`; `.github/workflows/reminders.yml` then calls the endpoint every 15 minutes.
* **Render Cron Job / system cron:** run `python scripts/send_reminders.py` with the app's environment.
* **Uptime services:** `POST /api/internal/send-reminders` with header `X-Cron-Secret: <value>`.

## 5. Sign in with Google (optional)

1. Google Cloud Console → *APIs & Services → Credentials → Create OAuth client ID* → **Web application**.
2. Authorized redirect URI: `https://<your-domain>/auth/google/callback`.
3. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` (and `APP_BASE_URL`). The button appears automatically.

## 6. Database, migrations and backups

* **Migrations:** `alembic upgrade head` (runs automatically in the Render build). The migrations are idempotent catch-up migrations, so they also bring older databases (created before migrations existed) up to date. At startup the app additionally adds any missing columns/indexes.
* **Backups:** enable your provider's automated backups (Render Postgres: paid plans; RDS: retention ≥ 7 days) **and** keep an off-site copy: `python scripts/backup_db.py` (uses `pg_dump`; copies the file for SQLite). Test a restore at least once.
* **Free-tier note:** Render's free Postgres expires after a period; use a paid plan or an external managed Postgres for real users.

## 7. Operating it

* **Health:** `/health` (readiness incl. DB), `/health/live` (process only). Point an uptime monitor at `/health`.
* **Logs:** JSON lines in production with a `request_id` (also returned as `X-Request-ID`) to correlate a user report with a log entry.
* **Errors:** set `SENTRY_DSN`; users see a friendly error page, details stay in logs/Sentry.
* **Capacity:** the app is stateless (sessions are signed cookies; rate limits are in the database), so scale by adding instances. Defaults: pool of 10 + 20 overflow per instance — make sure `instances × 30` stays under your database connection limit.
* **Performance:** `python scripts/benchmark_pages.py` prints query counts and transfer sizes for a heavy account.

## 8. Upgrading dependencies safely

Dependencies in `requirements.txt` are pinned to tested versions. To upgrade: edit the pins → `pip install -r requirements.txt -r requirements-dev.txt` in a clean virtualenv → `python run_all_tests.py` → `pip-audit -r requirements.txt` → commit. CI repeats the run on Linux.

## 9. Launch checklist

- [ ] `APP_ENV=production`, strong `SECRET_KEY`, `APP_BASE_URL` set
- [ ] PostgreSQL with automated backups; one restore tested
- [ ] SMTP configured; reset + verification emails received (check spam, set SPF/DKIM for your sending domain)
- [ ] `CRON_SECRET` + scheduler running; a test reminder received
- [ ] HTTPS only (Render provides it); custom domain + `APP_BASE_URL` updated
- [ ] Privacy Policy / Terms reviewed by a lawyer; `CONTACT_EMAIL` set
- [ ] Uptime monitor on `/health`; Sentry DSN set
- [ ] CI green on `main`
