import os
import logging
from sqlalchemy import create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.pool import NullPool
from config import config

logger = logging.getLogger("habit_crm.database")

def create_app_engine(database_url: str):
    connect_args = {}
    engine_kwargs = {}
    if "sqlite" in database_url:
        connect_args = {"check_same_thread": False}
    else:
        # Check if running in a serverless environment (Vercel, AWS Lambda, etc.)
        is_serverless = bool(os.getenv("VERCEL") or os.getenv("AWS_LAMBDA_FUNCTION_NAME") or os.getenv("SERVERLESS"))
        if is_serverless:
            # Serverless functions spin up/down quickly; NullPool prevents connection leaks & pool exhaustion
            engine_kwargs = {
                "poolclass": NullPool,
                "pool_pre_ping": True,
            }
        else:
            # AWS RDS / PostgreSQL connection pooling settings for persistent servers
            engine_kwargs = {
                "pool_size": 10,
                "max_overflow": 20,
                "pool_pre_ping": True,     # Detect and reconnect dropped connections
                "pool_recycle": 1800,      # Recycle connections after 30 minutes
            }
    return create_engine(database_url, connect_args=connect_args, **engine_kwargs)

DATABASE_URL = config.get_database_url()
engine = create_app_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def check_and_stabilize_db():
    """
    Verifies DB reachability on startup.
    If remote DB fails in development mode and fallback is enabled,
    switches safely to local SQLite to ensure the application starts reliably.
    """
    global engine, SessionLocal, DATABASE_URL
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1;"))
        logger.info("Database connection established successfully.")
        config._db_checked = True
        return True, "connected"
    except Exception as e:
        err_msg = f"{type(e).__name__}: {str(e).splitlines()[0]}"
        if not config.is_production() and config.DB_FALLBACK_SQLITE and "sqlite" not in DATABASE_URL:
            logger.warning(
                "Configured DB (%s) unreachable in development: %s. Falling back to local SQLite (%s).",
                config.DB_TYPE, err_msg, config.SQLITE_DB_PATH
            )
            fallback_url = f"sqlite:///{config.SQLITE_DB_PATH}"
            DATABASE_URL = fallback_url
            engine = create_app_engine(fallback_url)
            SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
            from config import DatabaseConfig
            DatabaseConfig._active_fallback = True
            config._active_fallback = True
            config._db_checked = True
            upgrade_schema(engine)
            return True, "fallback_sqlite"
        logger.error("Database connection failure: %s", err_msg)
        return False, err_msg

def sync_missing_columns(bind) -> list:
    """
    Generic, idempotent schema catch-up: creates missing tables and adds any column that exists
    in the SQLAlchemy models but not in the database. Accepts an Engine or a Connection.
    New columns should be nullable or carry a server_default. Returns the list of added columns.
    """
    from sqlalchemy import inspect
    from sqlalchemy.engine import Engine

    if isinstance(bind, Engine):
        with bind.begin() as conn:
            return sync_missing_columns(conn)

    conn = bind
    Base.metadata.create_all(bind=conn)
    insp = inspect(conn)
    prep = conn.dialect.identifier_preparer
    added = []
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        existing = {c["name"] for c in insp.get_columns(table.name)}
        for col in table.columns:
            if col.name in existing:
                continue
            ddl = f"ALTER TABLE {prep.quote(table.name)} ADD COLUMN {prep.quote(col.name)} {col.type.compile(dialect=conn.dialect)}"
            if col.server_default is not None:
                arg = col.server_default.arg
                if hasattr(arg, "compile"):  # SQL expression such as false() / text("0")
                    raw = str(arg.compile(dialect=conn.dialect, compile_kwargs={"literal_binds": True}))
                else:
                    raw = str(arg)
                is_literal = raw.lstrip("-").replace(".", "", 1).isdigit() or raw.upper() in ("TRUE", "FALSE", "NULL")
                ddl += f" DEFAULT {raw if is_literal else repr(raw)}"
                if not col.nullable:
                    ddl += " NOT NULL"
            conn.execute(text(ddl))
            added.append(f"{table.name}.{col.name}")
    if added:
        logger.info("Schema sync added columns: %s", ", ".join(added))
    ensure_indexes(conn)
    return added


def ensure_indexes(conn) -> list:
    """create_all() never adds indexes to tables that already exist; create any that are missing."""
    from sqlalchemy import inspect
    insp = inspect(conn)
    created = []
    for table in Base.metadata.sorted_tables:
        if not insp.has_table(table.name):
            continue
        present = {ix["name"] for ix in insp.get_indexes(table.name)}
        for index in table.indexes:
            if index.name not in present:
                index.create(bind=conn)
                created.append(index.name)
    if created:
        logger.info("Schema sync created indexes: %s", ", ".join(created))
    return created


def upgrade_schema(eng=None):
    """
    Safely adds any missing columns across SQLite or PostgreSQL tables
    and ensures all tables (including notes) exist.
    """
    if eng is None:
        eng = engine
    from sqlalchemy import inspect
    try:
        # Ensure all tables defined in Base exist
        Base.metadata.create_all(bind=eng)

        insp = inspect(eng)
        tables = insp.get_table_names()
        is_postgres = "postgres" in str(eng.url).lower()
        bool_true = "TRUE" if is_postgres else "1"
        bool_false = "FALSE" if is_postgres else "0"

        # 1. Users table
        if "users" in tables:
            user_cols = {c["name"] for c in insp.get_columns("users")}
            with eng.connect() as conn:
                if "display_name" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN display_name VARCHAR(100);"))
                if "profession" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN profession VARCHAR(100);"))
                if "bio" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN bio VARCHAR(255);"))
                if "onboarding_completed" not in user_cols:
                    conn.execute(text(f"ALTER TABLE users ADD COLUMN onboarding_completed BOOLEAN DEFAULT {bool_false};"))
                if "tracking_start_date" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN tracking_start_date DATE;"))
                if "timezone" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN timezone VARCHAR(50) DEFAULT 'UTC';"))
                if "daily_hour_target" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN daily_hour_target INTEGER DEFAULT 8;"))
                if "theme_preference" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN theme_preference VARCHAR(20) DEFAULT 'dark';"))
                if "notifications_enabled" not in user_cols:
                    conn.execute(text(f"ALTER TABLE users ADD COLUMN notifications_enabled BOOLEAN DEFAULT {bool_true};"))
                if "weekly_goals" not in user_cols:
                    conn.execute(text("ALTER TABLE users ADD COLUMN weekly_goals TEXT;"))
                conn.commit()

        # 2. Habits table
        if "habits" in tables:
            habit_cols = {c["name"] for c in insp.get_columns("habits")}
            with eng.connect() as conn:
                if "subtopics" not in habit_cols:
                    conn.execute(text("ALTER TABLE habits ADD COLUMN subtopics TEXT;"))
                if "activation_date" not in habit_cols:
                    conn.execute(text("ALTER TABLE habits ADD COLUMN activation_date DATE;"))
                if "archived_at" not in habit_cols:
                    dt_type = "TIMESTAMP" if is_postgres else "DATETIME"
                    conn.execute(text(f"ALTER TABLE habits ADD COLUMN archived_at {dt_type};"))
                conn.commit()
        sync_missing_columns(eng)
    except Exception as e:
        logger.warning(f"Schema upgrade check note: {e}")

def get_db():
    """FastAPI database session dependency with transactional safety."""
    if not getattr(config, "_db_checked", False):
        check_and_stabilize_db()
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
