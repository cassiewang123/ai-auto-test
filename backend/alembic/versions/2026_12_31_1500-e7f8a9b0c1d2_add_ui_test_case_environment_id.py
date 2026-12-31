"""add environment_id to ui_test_cases for environment-level allow_private

Revision ID: e7f8a9b0c1d2
Revises: d6e7f8a9b0c1
Create Date: 2026-12-31 15:00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e7f8a9b0c1d2"
down_revision: str | None = "d6e7f8a9b0c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("ui_test_cases", schema=None) as batch_op:
        batch_op.add_column(sa.Column("environment_id", sa.String(length=36), nullable=True))
        batch_op.create_index("ix_ui_test_cases_environment_id", ["environment_id"], unique=False)
        batch_op.create_foreign_key(
            "fk_ui_test_cases_environment_id_environments",
            "environments",
            ["environment_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("ui_test_cases", schema=None) as batch_op:
        batch_op.drop_constraint("fk_ui_test_cases_environment_id_environments", type_="foreignkey")
        batch_op.drop_index("ix_ui_test_cases_environment_id")
        batch_op.drop_column("environment_id")
