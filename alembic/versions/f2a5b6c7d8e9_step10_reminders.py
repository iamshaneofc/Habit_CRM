"""step10: users.reminders_enabled / reminder_time / last_reminder_date

Revision ID: f2a5b6c7d8e9
Revises: e1f4a5b6c7d8
Create Date: 2026-11-29 21:00:00
"""
from typing import Sequence, Union

from alembic import op

import database
import models  # noqa: F401


revision: str = 'f2a5b6c7d8e9'
down_revision: Union[str, Sequence[str], None] = 'e1f4a5b6c7d8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    database.sync_missing_columns(op.get_bind())


def downgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('last_reminder_date')
        batch_op.drop_column('reminder_time')
        batch_op.drop_column('reminders_enabled')
