"""step15: composite indexes (habit_logs user/date, notes user/date, habits user/active)

Revision ID: c5d8e9f0a1b2
Revises: b4c7d8e9f0a1
Create Date: 2026-11-30 00:00:00
"""
from typing import Sequence, Union

from alembic import op

import database
import models  # noqa: F401


revision: str = 'c5d8e9f0a1b2'
down_revision: Union[str, Sequence[str], None] = 'b4c7d8e9f0a1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    database.sync_missing_columns(op.get_bind())   # also creates any missing indexes


def downgrade() -> None:
    op.drop_index("ix_notes_user_date", table_name="notes")
    op.drop_index("ix_habit_logs_user_date", table_name="habit_logs")
    op.drop_index("ix_habits_user_active", table_name="habits")
