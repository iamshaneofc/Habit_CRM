"""step9: habit schedules (schedule_type/days, weekly_target) and streak_freezes

Revision ID: e1f4a5b6c7d8
Revises: d9e3f4a5b6c7
Create Date: 2026-11-29 20:00:00
"""
from typing import Sequence, Union

from alembic import op

import database
import models  # noqa: F401


revision: str = 'e1f4a5b6c7d8'
down_revision: Union[str, Sequence[str], None] = 'd9e3f4a5b6c7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    database.sync_missing_columns(op.get_bind())


def downgrade() -> None:
    op.drop_table('streak_freezes')
    with op.batch_alter_table('habits', schema=None) as batch_op:
        batch_op.drop_column('weekly_target')
        batch_op.drop_column('schedule_days')
        batch_op.drop_column('schedule_type')
