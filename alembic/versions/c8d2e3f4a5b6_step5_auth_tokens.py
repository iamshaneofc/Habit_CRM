"""step5: auth_tokens table (password reset / email verification)

Revision ID: c8d2e3f4a5b6
Revises: b7c1d2e3f4a5
Create Date: 2026-11-29 18:00:00
"""
from typing import Sequence, Union

from alembic import op

import database
import models  # noqa: F401


revision: str = 'c8d2e3f4a5b6'
down_revision: Union[str, Sequence[str], None] = 'b7c1d2e3f4a5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    database.sync_missing_columns(op.get_bind())


def downgrade() -> None:
    op.drop_table('auth_tokens')
