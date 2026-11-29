"""
Database backup helper.

  python scripts/backup_db.py            # writes backups/<timestamp>.(db|sql)

SQLite: copies the database file. PostgreSQL: runs `pg_dump` (must be installed).
Schedule this (cron / Render cron job) and ship the output off-machine.
On managed Postgres (Render, RDS, Neon) also enable the provider's automated backups.
"""
import os
import shutil
import subprocess
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import config  # noqa: E402


def main() -> int:
    out_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backups")
    os.makedirs(out_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    url = config.get_database_url()

    if url.startswith("sqlite"):
        dest = os.path.join(out_dir, f"habits_{stamp}.db")
        shutil.copy2(config.SQLITE_DB_PATH, dest)
    elif "postgresql" in url:
        dest = os.path.join(out_dir, f"habits_{stamp}.sql")
        pg_url = url.replace("postgresql+psycopg2://", "postgresql://", 1)
        subprocess.run(["pg_dump", "--no-owner", "--dbname", pg_url, "--file", dest], check=True)
    else:
        print("Unsupported database for automatic backup; use your provider's tooling.")
        return 1
    print(f"Backup written to {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
