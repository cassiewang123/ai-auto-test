"""add environment project_id and created_by ownership columns

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
Create Date: 2026-12-31 14:00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d6e7f8a9b0c1"
down_revision: str | None = "c5d6e7f8a9b0"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("environments", schema=None) as batch_op:
        batch_op.add_column(sa.Column("project_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("created_by", sa.String(length=36), nullable=True))
        batch_op.create_index("ix_environments_project_id", ["project_id"], unique=False)
        batch_op.create_index("ix_environments_created_by", ["created_by"], unique=False)
        batch_op.create_foreign_key(
            "fk_environments_project_id_projects",
            "projects",
            ["project_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    with op.batch_alter_table("environments", schema=None) as batch_op:
        batch_op.drop_constraint("fk_environments_project_id_projects", type_="foreignkey")
        batch_op.drop_index("ix_environments_created_by")
        batch_op.drop_index("ix_environments_project_id")
        batch_op.drop_column("created_by")
        batch_op.drop_column("project_id")
