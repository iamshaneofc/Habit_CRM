# ⚡ Habit CRM — Personal Consistency Operating System

> **A secure, high-performance Habit Tracking System built with Python, FastAPI, SQLAlchemy ORM, Alembic migrations, Chart.js, and native AWS RDS (PostgreSQL/MySQL) readiness.**

[![Python Version](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12%20%7C%203.14-blue)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.165-009688.svg)](https://fastapi.tiangolo.com/)
[![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0%2B-red.svg)](https://www.sqlalchemy.org/)
[![Alembic](https://img.shields.io/badge/Alembic-Migrations-8A2BE2.svg)](https://alembic.sqlalchemy.org/)
[![AWS RDS Ready](https://img.shields.io/badge/AWS%20RDS-PostgreSQL%20%2F%20MySQL-orange?logo=amazon-aws)](https://aws.amazon.com/rds/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

---

## 📌 Product Overview

**Habit CRM** is a private, fast habit tracker you can host yourself and open to the public. It works for one person or thousands of users, with strict per-user data isolation.

### What it does
- **Flexible tracking** — Monday–Sunday grid; schedules per habit (every day, specific weekdays, or *N times a week*); rest days never break a streak; **streak freezes** (2 per habit per month).
- **Insights** — strongest/toughest day, strongest/weakest habit, weekly trend, streaks at risk; opt-in **Monday summary email**.
- **Reminders** — one email per day at the user's chosen *local* time, only if something is still open; one-click unsubscribe.
- **Installable & offline (PWA)** — add to home screen; check-ins made offline are queued and synced automatically.
- **Accounts** — email + password (bcrypt), **password reset**, **email verification**, optional **Continue with Google**, account lockout, session revocation ("sign out everywhere").
- **Your data is yours** — export everything as JSON or logs as CSV, import a backup, delete your account (password + typed confirmation). Privacy Policy and Terms pages included (*drafts — have them reviewed before launch*).
- **Timezones** — "today" and week boundaries follow each user's own timezone.
- **Onboarding** — 5 one-click starter packs plus a 44-domain catalog; friendly empty and error states; public landing page with SEO files (`robots.txt`, `sitemap.xml`).
- **Production-minded** — pinned dependencies, GitHub Actions CI, `/health` probes, structured logs + request IDs, optional Sentry, gzip + immutable asset caching, composite DB indexes, Alembic migrations.

See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) to go live, [`docs/SECURITY.md`](docs/SECURITY.md) for the security model, and [`PHASE_2_STATUS.md`](PHASE_2_STATUS.md) for the change log of the production-readiness work.

---

## 🏗️ Technology Stack

| Component | Technology | Description |
| :--- | :--- | :--- |
| **Backend Framework** | [FastAPI](https://fastapi.tiangolo.com/) (Python 3.10–3.14) | High-performance asynchronous web APIs and page routing |
| **Database ORM** | [SQLAlchemy 2.0](https://www.sqlalchemy.org/) | Relational database mapping with connection pooling and batch queries |
| **Schema Migrations** | [Alembic](https://alembic.sqlalchemy.org/) | Version-controlled database schema evolution with batch SQLite support |
| **Data Validation** | [Pydantic v2](https://docs.pydantic.dev/) | Strict request schema, email format, and boundary validation |
| **Authentication** | [PyJWT](https://pyjwt.readthedocs.io/), [Bcrypt](https://pypi.org/project/bcrypt/), Google OIDC | Signed revocable JWTs, salt-hashed passwords, HTTP-only cookies, optional Google sign-in |
| **Frontend Templates** | [Jinja2](https://palletsprojects.com/p/jinja/) | Server-rendered HTML, content-hashed assets, service worker (PWA) |
| **Data Visualizations** | [Chart.js 4.4](https://www.chartjs.org/) | Responsive interactive canvas charts for weekly trends and category donuts |
| **Styling** | Custom Vanilla CSS | Tailored dark glassmorphic design system with zero external CSS frameworks |
| **Databases Supported** | SQLite (Dev) / PostgreSQL (recommended for production) / MySQL | Local development database; managed Postgres (Render, RDS, Neon, Supabase) in production |

---

## 📁 Repository Structure

```
Habit_CRM/
├── main.py                 # App factory: middleware (CSRF origin check, security headers, gzip), error handlers, router registration
├── routers/                # Endpoints by feature
│   ├── pages.py            #   HTML pages (landing, dashboard, monthly, notes, onboarding, legal, auth pages)
│   ├── auth_api.py         #   register/login/logout, password reset, email verification, sessions
│   ├── oauth.py            #   Continue with Google (OIDC + PKCE)
│   ├── habits.py           #   habits CRUD/archival, check-ins, streak freezes, chart data
│   ├── notes.py  settings.py  onboarding.py  insights_api.py  reminders_api.py
│   ├── account.py          #   account deletion
│   ├── pwa.py  seo.py  health.py
├── auth.py                 # Passwords, JWT sessions + revocation, lockout, DB-backed rate limiting
├── auth_tokens.py          # One-time hashed tokens (reset / verify)
├── google_auth.py          # Google OIDC flow + account linking rules
├── email_service.py        # SMTP / console / memory email backends
├── reminders.py            # Daily reminders + Monday summaries (scheduler-driven)
├── insights.py             # Insights engine (pure, unit-tested)
├── schedule.py             # Schedules, rest days, freezes, streak maths (pure, unit-tested)
├── timeutil.py             # Per-user timezone ("today") helpers
├── data_portability.py     # CSV export, JSON import (merge), account erasure
├── services.py  models.py  schemas.py  catalog.py  seed_data.py  database.py  config.py  web.py  observability.py
├── alembic/                # Migrations (idempotent catch-up migrations, single head)
├── templates/  static/     # Jinja2 pages; css/js, PWA manifest + service worker + icons
├── scripts/                # send_reminders.py, backup_db.py, check_db_connection.py, benchmark_pages.py, generate_icons.py
├── tests/                  # 34 suites (+ Node tests for the offline queue and HTML escaping)
├── docs/                   # DEPLOYMENT.md, SECURITY.md
├── .github/workflows/      # ci.yml (tests + migration check), reminders.yml (scheduler trigger)
├── run_all_tests.py        # Master test runner (isolated throw-away SQLite DB)
├── requirements.txt        # Pinned runtime dependencies
├── requirements-dev.txt    # Test-only dependencies
├── render.yaml  Procfile  vercel.json
└── .env.example            # Every setting, documented
```

---

## 💻 Prerequisites

- **Python**: Version `3.10` or higher (`3.11`, `3.12`, or `3.14` tested and verified).
- **Package Manager**: `pip` (included with standard Python installations).
- **Git**: For version control and deployment.
- **Optional**: AWS Account with RDS PostgreSQL or MySQL instance for cloud database deployment.

---

## 🛠️ Local Installation & Setup

### 1. Clone the Repository
```bash
git clone https://github.com/iamshaneofc/Habit_CRM.git
cd Habit_CRM
```

### 2. Set Up a Virtual Environment
```bash
# Windows
python -m venv venv
.\venv\Scripts\activate

# macOS / Linux
python3 -m venv venv
source venv/bin/activate
```

### 3. Install Required Dependencies
```bash
pip install -r requirements.txt
```

### 4. Configure Environment Variables
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```

Edit `.env` to suit your environment:
```ini
# Application Environment
ENV=development
APP_HOST=0.0.0.0
APP_PORT=8000
SECRET_KEY=generate_a_secure_random_key_here

# Database Selection: sqlite | postgres | mysql
DB_TYPE=sqlite
SQLITE_DB_PATH=habits.db

# AWS RDS Configuration (Required only when DB_TYPE=postgres or mysql)
RDS_HOSTNAME=your-rds-endpoint.xxxxxx.us-east-1.rds.amazonaws.com
RDS_PORT=5432
RDS_DB_NAME=habit_crm_db
RDS_USERNAME=your_db_username
RDS_PASSWORD=your_db_password
RDS_SSLMODE=prefer
```

> **🔒 Security Notice**: Never commit `.env` or real database passwords. `.gitignore` is configured to prevent staging secrets, database files, and SSL certificates.

---

## 🗄️ Database Migrations

This project uses **Alembic** for schema migrations.

### Apply All Migrations (Upgrade to Head)
```bash
python -m alembic upgrade head
```

### Check Current Migration Revision
```bash
python -m alembic current
```

### Generate a New Migration Revision (After Model Changes)
```bash
python -m alembic revision --autogenerate -m "describe_change"
```

### Roll Back Last Migration
```bash
python -m alembic downgrade -1
```

---

## 🧪 Running Automated Tests

**34 test suites** (plus Node-based tests for the offline queue and client-side HTML escaping) cover domain logic, authorization, security, migrations, PWA and delivery performance.

```bash
pip install -r requirements.txt -r requirements-dev.txt
python run_all_tests.py                 # everything (~100 s)
python run_all_tests.py reminders pwa   # only suites whose file name contains these words
```

- The runner forces every suite onto a **throw-away SQLite database** and disables rate limiting globally (suites that test the limiter re-enable it), so tests can never touch a real or remote database configured in `.env`.
- Individual suites can be run directly, e.g. `python tests/test_step9_schedules.py` (they need the tables created by an earlier run, or run via the runner).
- **Node** is required for two suites (`test_step11_pwa`, `test_step17_security_audit`); they skip that part with a notice if Node is missing. CI installs it.
- **CI** (`.github/workflows/ci.yml`) runs the full runner and `alembic upgrade head` on every push and pull request.
- Dependencies are **pinned**; to upgrade: bump the pins, run the suite on a clean virtualenv, run `pip-audit -r requirements.txt`, commit.

---

## 🚀 Starting the Application

Start the local development server with Uvicorn:
```bash
uvicorn main:app --reload --port 8000
```

Open your browser at:
👉 **`http://localhost:8000`**

- Signed-out visitors see the public landing page (`/`); private pages redirect to `/login`.
- Click **"Get started"** (`/register`) to create an account, or **"Try the live demo"** for sample data.
- New accounts start with a starter set that onboarding (`/onboarding`) lets you replace with a pack or your own domains.
- In development, emails (reset links, verification, reminders) are **printed to the console** (`EMAIL_BACKEND=console`).

---

## ☁️ AWS RDS Database Deployment

To connect Habit CRM to an **Amazon Web Services (AWS) RDS** PostgreSQL or MySQL database:

### 1. Test Network & Firewall Connectivity
Run the built-in diagnostic tool to test DNS resolution, port reachability, and authentication before starting the server:
```bash
python scripts/check_db_connection.py
```

### 2. Common Security Group Configuration
In the AWS Console:
- Navigate to **RDS > Databases > Your Database**.
- Ensure **Publicly Accessible** is set to `Yes` (if accessing outside AWS VPC).
- In the VPC Security Group **Inbound Rules**, add:
  - **Type**: `PostgreSQL` (port `5432`) or `MySQL` (port `3306`).
  - **Source**: `My IP` (recommended) or your application server's static IP.

### 3. Graceful Fallback in Development
If AWS RDS is configured in `.env` but cannot be reached (e.g., DNS failure, offline network), the application automatically logs a diagnostic message and falls back to local SQLite (`habits.db`) to ensure a zero-friction local development experience.

---

## 💾 Backup & Data Recovery

### SQLite (Local Development)
- Regular snapshots of `habits.db` are stored in `backups/`.
- A baseline JSON snapshot of the initial default records is available at `backups/baseline_backup.json`.
- To create a fresh backup:
  ```bash
  # Windows PowerShell
  Copy-Item habits.db "backups\habits_backup_$(Get-Date -Format 'yyyyMMdd_HHmmss').db"
  
  # Linux / macOS
  cp habits.db backups/habits_backup_$(date +%Y%m%d_%H%M%S).db
  ```

### AWS RDS (Cloud Production)
- Enable **Automated Backups** in AWS RDS console (recommended retention: 7 to 35 days).
- Create a manual DB snapshot prior to performing major migrations or destructive maintenance.

---

## ⚠️ Known Limitations & Deployment Considerations

1. **Email is required for real use** — configure SMTP (`EMAIL_BACKEND=smtp`) or users cannot receive password-reset, verification or reminder emails. See [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md).
2. **Reminders need a scheduler** — the app does not run background jobs itself. Use the supplied GitHub Actions workflow, a Render cron job, or any cron calling `scripts/send_reminders.py` / `POST /api/internal/send-reminders`.
3. **Use PostgreSQL in production** — SQLite is for development/tests (no concurrent writers, no FK cascade enforcement). Set `APP_ENV=production` so unsafe config (missing `SECRET_KEY`, wildcard CORS) refuses to start.
4. **Offline sync runs while the app is open** — queued check-ins replay when the page is open and online (no OS-level background sync yet).
5. **Legal text is a template** — the Privacy Policy and Terms are sensible drafts, not legal advice.
6. **Not included (by design)** — web-push/Telegram notifications and AI-generated summaries; insights are rule-based and run on your own data only.

---

## 📄 License
This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.
