import sys
import os
from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool
from alembic import context

# Add repository root to path
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import database
from models import Base

# this is the Alembic Config object
config = context.config

# Interpret the config file for Python logging.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = database.DATABASE_URL
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
    )

    with context.begin_transaction():
        context.run_migrations()

def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    # 1. Use passed connection if available
    conn = config.attributes.get("connection", None)
    if conn is not None:
        context.configure(
            connection=conn,
            target_metadata=target_metadata,
            render_as_batch=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        return

    # 2. Check if a custom sqlalchemy.url was specified in config
    custom_url = config.get_main_option("sqlalchemy.url")
    # alembic.ini ships the placeholder "driver://user:pass@localhost/dbname": ignore it and use the
    # application's configured database (DATABASE_URL / DB_TYPE) unless a real URL is passed in.
    if custom_url and custom_url.startswith("driver://"):
        custom_url = None
    if custom_url and not custom_url.endswith("habits.db"):
        from sqlalchemy import create_engine
        connectable = create_engine(custom_url)
    else:
        database.check_and_stabilize_db()
        connectable = database.engine

    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=True,
        )

        with context.begin_transaction():
            context.run_migrations()

    if custom_url and not custom_url.endswith("habits.db"):
        connectable.dispose()

if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
