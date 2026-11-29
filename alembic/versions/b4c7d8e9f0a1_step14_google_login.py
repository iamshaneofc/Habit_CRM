"""step14: users.google_sub (unique) and users.password_set

Revision ID: b4c7d8e9f0a1
Revises: a3b6c7d8e9f0
Create Date: 2026-11-29 23:00:00
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

import database
import models  # noqa: F401


revision: str = 'b4c7d8e9f0a1'
down_revision: Union[str, Sequence[str], None] = 'a3b6c7d8e9f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    database.sync_missing_columns(bind)
    # sync adds plain columns; make sure databases that existed before get the unique index too
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes("users")}
    if "ix_users_google_sub" not in existing:
        op.create_index("ix_users_google_sub", "users", ["google_sub"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_index("ix_users_google_sub")
        batch_op.drop_column('password_set')
        batch_op.drop_column('google_sub')
