import os
from typing import Optional
from dotenv import load_dotenv

# Load .env file if available
load_dotenv()

class DatabaseConfig:
    APP_ENV: str = os.getenv("APP_ENV", "development").lower()
    APP_PORT: int = int(os.getenv("APP_PORT", "8000"))
    APP_HOST: str = os.getenv("APP_HOST", "127.0.0.1")
    INSECURE_DEFAULT_SECRET: str = "habit-crm-insecure-dev-key-change-in-prod"
    SECRET_KEY: str = os.getenv("SECRET_KEY") or INSECURE_DEFAULT_SECRET

    # Comma-separated list of origins allowed to call the API cross-origin (with cookies).
    # Empty (default) means same-origin only, which is what the bundled UI needs.
    CORS_ORIGINS: list = [o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()]

    # DB selection: 'sqlite' | 'postgres' | 'mysql'
    DB_TYPE: str = os.getenv("DB_TYPE", "sqlite").lower()

    # SQLite
    SQLITE_DB_PATH: str = os.getenv("SQLITE_DB_PATH", "/tmp/habits.db" if os.getenv("VERCEL") else "habits.db")

    # AWS RDS Connection Parameters
    RDS_HOSTNAME: Optional[str] = os.getenv("RDS_HOSTNAME")
    RDS_DB_NAME: str = os.getenv("RDS_DB_NAME", "habit_crm_db")
    RDS_USERNAME: Optional[str] = os.getenv("RDS_USERNAME")
    RDS_PASSWORD: Optional[str] = os.getenv("RDS_PASSWORD")

    # Direct URL Override (supports DATABASE_URL or Vercel/Neon POSTGRES_URL)
    DATABASE_URL: Optional[str] = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or os.getenv("POSTGRES_URL_NON_POOLING")

    # Fallback to SQLite in development if remote DB is unreachable
    DB_FALLBACK_SQLITE: bool = os.getenv("DB_FALLBACK_SQLITE", "true").lower() in ("true", "1", "yes")
    _active_fallback: bool = False

    @classmethod
    def is_production(cls) -> bool:
        return cls.APP_ENV == "production"

    @classmethod
    def validate_production(cls) -> None:
        """Fail fast on unsafe production configuration (no-op outside production)."""
        if not cls.is_production():
            return
        if cls.SECRET_KEY == cls.INSECURE_DEFAULT_SECRET or len(cls.SECRET_KEY) < 32:
            raise RuntimeError(
                "Refusing to start: APP_ENV=production requires SECRET_KEY to be set to a "
                "random value of at least 32 characters (generate one with: python -c "
                "'import secrets; print(secrets.token_urlsafe(48))'). "
                "The default key would let anyone forge login tokens."
            )
        if "*" in cls.CORS_ORIGINS:
            raise RuntimeError("Refusing to start: CORS_ORIGINS must not contain '*' when cookies are used.")

    @classmethod
    def get_port(cls) -> int:
        port_env = os.getenv("RDS_PORT")
        if port_env and port_env.strip():
            try:
                return int(port_env.strip())
            except ValueError:
                pass
        return 3306 if cls.DB_TYPE == "mysql" else 5432

    @classmethod
    def get_database_url(cls) -> str:
        """Returns SQLAlchemy-compatible connection string."""
        url = cls.DATABASE_URL or os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or os.getenv("POSTGRES_URL_NON_POOLING")
        if not url:
            # Fallback if user pasted PostgreSQL connection string into SUPABASE_URL
            s_url = os.getenv("SUPABASE_URL")
            if s_url and (s_url.startswith("postgres://") or s_url.startswith("postgresql://")):
                url = s_url

        if url and url.strip():
            raw_url = url.strip()
            # Auto-encode unencoded @ in password if URL has multiple @ signs before host
            if "://" in raw_url and raw_url.count("@") > 1:
                scheme, rest = raw_url.split("://", 1)
                user_pass, host_part = rest.rsplit("@", 1)
                if ":" in user_pass:
                    user, pwd = user_pass.split(":", 1)
                    pwd = pwd.replace("@", "%40")
                    raw_url = f"{scheme}://{user}:{pwd}@{host_part}"

            # Render and Heroku supply DATABASE_URL starting with postgres:// which SQLAlchemy 2.x requires as postgresql+psycopg2://
            if raw_url.startswith("postgres://"):
                raw_url = raw_url.replace("postgres://", "postgresql+psycopg2://", 1)
            elif raw_url.startswith("postgresql://") and not raw_url.startswith("postgresql+"):
                raw_url = raw_url.replace("postgresql://", "postgresql+psycopg2://", 1)
            return raw_url

        port = cls.get_port()

        if cls.DB_TYPE in ("postgres", "postgresql"):
            if not cls.RDS_HOSTNAME or not cls.RDS_USERNAME:
                raise ValueError("PostgreSQL/RDS configuration requires RDS_HOSTNAME and RDS_USERNAME")
            pwd = f":{cls.RDS_PASSWORD}" if cls.RDS_PASSWORD else ""
            ssl_cert = os.getenv("RDS_SSL_CERT")
            query_params = ""
            if ssl_cert and os.path.exists(ssl_cert):
                query_params = f"?sslmode=verify-full&sslrootcert={ssl_cert}"
            elif os.getenv("RDS_SSLMODE"):
                query_params = f"?sslmode={os.getenv('RDS_SSLMODE')}"
            return f"postgresql+psycopg2://{cls.RDS_USERNAME}{pwd}@{cls.RDS_HOSTNAME}:{port}/{cls.RDS_DB_NAME}{query_params}"

        elif cls.DB_TYPE == "mysql":
            if not cls.RDS_HOSTNAME or not cls.RDS_USERNAME:
                raise ValueError("MySQL/RDS configuration requires RDS_HOSTNAME and RDS_USERNAME")
            pwd = f":{cls.RDS_PASSWORD}" if cls.RDS_PASSWORD else ""
            return f"mysql+pymysql://{cls.RDS_USERNAME}{pwd}@{cls.RDS_HOSTNAME}:{port}/{cls.RDS_DB_NAME}"

        # Default fallback: SQLite
        return f"sqlite:///{cls.SQLITE_DB_PATH}"

    @classmethod
    def get_display_info(cls) -> dict:
        """Helper to show connection metadata on the dashboard securely."""
        if cls._active_fallback:
            return {
                "engine": "SQLite (Dev Fallback)",
                "target": cls.SQLITE_DB_PATH,
                "is_rds": False,
                "fallback_active": True
            }

        url = cls.get_database_url()
        if "sqlite" in url:
            return {
                "engine": "SQLite (Local Dev)",
                "target": cls.SQLITE_DB_PATH,
                "is_rds": False,
                "fallback_active": False
            }
        elif "postgresql" in url or "postgres" in url:
            return {
                "engine": "PostgreSQL (AWS RDS Ready)",
                "target": cls.RDS_HOSTNAME or "Custom Endpoint",
                "is_rds": True,
                "fallback_active": False
            }
        elif "mysql" in url:
            return {
                "engine": "MySQL (AWS RDS Ready)",
                "target": cls.RDS_HOSTNAME or "Custom Endpoint",
                "is_rds": True,
                "fallback_active": False
            }
        return {
            "engine": "SQL Database",
            "target": "Custom Database",
            "is_rds": False,
            "fallback_active": False
        }

config = DatabaseConfig()
