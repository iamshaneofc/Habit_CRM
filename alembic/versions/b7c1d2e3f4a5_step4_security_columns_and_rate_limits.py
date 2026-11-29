"""step4: security columns (token_version, lockout) and rate_limit_events

Idempotent catch-up migration: it also adds the profile columns and the notes table that
earlier releases only created through the startup schema helper, so existing production
databases and fresh ones converge on the same schema.

Revision ID: b7c1d2e3f4a5
Revises: 5fb6a13d78f9
Create Date: 2026-11-29 17:00:00
"""
from typing import Sequence, Union

from alembic import op

import database
import models  # noqa: F401  (registers all models on Base.metadata)


revision: str = 'b7c1d2e3f4a5'
down_revision: Union[str, Sequence[str], None] = '5fb6a13d78f9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    database.sync_missing_columns(op.get_bind())


def downgrade() -> None:
    # Additive, idempotent catch-up migration: intentionally not reversed to avoid data loss.
    pass
