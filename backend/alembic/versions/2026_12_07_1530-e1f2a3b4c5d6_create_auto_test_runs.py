"""create auto test runs

Revision ID: e1f2a3b4c5d6
Revises: d5e7c9b1f3a6
Create Date: 2026-12-07 15:30:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "e1f2a3b4c5d6"
down_revision: str | None = "d5e7c9b1f3a6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "auto_test_runs",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("group_path", sa.String(length=256), nullable=False),
        sa.Column("project_id", sa.String(length=36), nullable=True),
        sa.Column("source_path", sa.String(length=1024), nullable=False),
        sa.Column("db_environment_id", sa.String(length=36), nullable=True),
        sa.Column("api_environment_id", sa.String(length=36), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("progress", sa.String(length=256), nullable=True),
        sa.Column("options", sa.Text(), nullable=False),
        sa.Column("analysis", sa.Text(), nullable=True),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("report", sa.Text(), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["db_environment_id"], ["environments.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["api_environment_id"], ["environments.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_auto_test_runs_group_path", "auto_test_runs", ["group_path"])
    op.create_index("ix_auto_test_runs_project_id", "auto_test_runs", ["project_id"])
    op.create_index("ix_auto_test_runs_status", "auto_test_runs", ["status"])
    op.create_index("ix_auto_test_runs_created_by", "auto_test_runs", ["created_by"])


def downgrade() -> None:
    op.drop_index("ix_auto_test_runs_created_by", table_name="auto_test_runs")
    op.drop_index("ix_auto_test_runs_status", table_name="auto_test_runs")
    op.drop_index("ix_auto_test_runs_project_id", table_name="auto_test_runs")
    op.drop_index("ix_auto_test_runs_group_path", table_name="auto_test_runs")
    op.drop_table("auto_test_runs")
