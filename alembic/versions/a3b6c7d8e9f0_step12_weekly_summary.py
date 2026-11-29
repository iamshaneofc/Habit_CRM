"""step12: users.weekly_summary_enabled / last_summary_week

Revision ID: a3b6c7d8e9f0
Revises: f2a5b6c7d8e9
Create Date: 2026-11-29 22:00:00
"""
from typing import Sequence, Union

from alembic import op

import database
import models  # noqa: F401


revision: str = 'a3b6c7d8e9f0'
down_revision: Union[str, Sequence[str], None] = 'f2a5b6c7d8e9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    database.sync_missing_columns(op.get_bind())


def downgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('last_summary_week')
        batch_op.drop_column('weekly_summary_enabled')
