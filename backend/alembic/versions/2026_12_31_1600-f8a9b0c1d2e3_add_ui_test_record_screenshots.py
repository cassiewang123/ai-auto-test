"""add screenshots column to ui_test_records

Revision ID: f8a9b0c1d2e3
Revises: e7f8a9b0c1d2
Create Date: 2026-12-31 16:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f8a9b0c1d2e3"
down_revision: str | None = "e7f8a9b0c1d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("ui_test_records", schema=None) as batch_op:
        batch_op.add_column(sa.Column("screenshots", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("ui_test_records", schema=None) as batch_op:
        batch_op.drop_column("screenshots")
