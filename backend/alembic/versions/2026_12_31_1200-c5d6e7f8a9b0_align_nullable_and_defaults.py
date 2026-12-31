"""align nullable timestamps and test_cases.timeout server default

Revision ID: c5d6e7f8a9b0
Revises: b4c5d6e7f8a9
Create Date: 2026-12-31 12:00:00
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "c5d6e7f8a9b0"
down_revision: str | None = "b4c5d6e7f8a9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_NOT_NULL_TIMESTAMPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("api_case_records", ("created_at", "updated_at")),
    ("api_groups", ("created_at", "updated_at")),
    ("functional_case_executions", ("executed_at",)),
    ("functional_test_cases", ("created_at", "updated_at")),
    ("generated_cases", ("created_at",)),
    ("generated_test_points", ("created_at",)),
    ("knowledge_bases", ("created_at", "updated_at")),
    ("knowledge_chunks", ("created_at",)),
    ("knowledge_documents", ("created_at", "updated_at")),
    ("knowledge_retrieval_logs", ("created_at",)),
    ("requirement_analyses", ("created_at", "updated_at")),
    ("requirement_documents", ("created_at",)),
    ("requirements", ("created_at", "updated_at")),
    ("test_design_sessions", ("created_at", "updated_at")),
)


def upgrade() -> None:
    bind = op.get_bind()
    for table_name, columns in _NOT_NULL_TIMESTAMPS:
        for column_name in columns:
            bind.execute(
                sa.text(
                    f"UPDATE {table_name} SET {column_name} = CURRENT_TIMESTAMP "
                    f"WHERE {column_name} IS NULL"
                )
            )
        with op.batch_alter_table(table_name) as batch_op:
            for column_name in columns:
                batch_op.alter_column(
                    column_name,
                    existing_type=sa.DateTime(),
                    existing_server_default=sa.func.now(),
                    nullable=False,
                )

    with op.batch_alter_table("test_cases") as batch_op:
        batch_op.alter_column(
            "timeout",
            existing_type=sa.Float(),
            existing_nullable=False,
            server_default=sa.text("300.0"),
        )


def downgrade() -> None:
    with op.batch_alter_table("test_cases") as batch_op:
        batch_op.alter_column(
            "timeout",
            existing_type=sa.Float(),
            existing_nullable=False,
            server_default=sa.text("30.0"),
        )

    for table_name, columns in reversed(_NOT_NULL_TIMESTAMPS):
        with op.batch_alter_table(table_name) as batch_op:
            for column_name in columns:
                batch_op.alter_column(
                    column_name,
                    existing_type=sa.DateTime(),
                    existing_server_default=sa.func.now(),
                    nullable=True,
                )
