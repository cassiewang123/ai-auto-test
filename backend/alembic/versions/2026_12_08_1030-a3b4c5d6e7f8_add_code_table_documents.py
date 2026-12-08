"""add code table documents

Revision ID: a3b4c5d6e7f8
Revises: f2a3b4c5d6e7
Create Date: 2026-12-08 10:30:00

自动造数需要真实码值（申报单位编号、关区代码等）。这些码表往往不在所选
数据库里，因此允许用户上传码表文档（xlsx / csv / docx），解析结果按列
保存，造数时优先使用。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "a3b4c5d6e7f8"
down_revision: str | None = "f2a3b4c5d6e7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "code_table_documents",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("filename", sa.String(length=256), nullable=False),
        sa.Column("parsed", sa.Text(), nullable=False),
        sa.Column("column_values", sa.Text(), nullable=False),
        sa.Column("sheet_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_rows", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_by", sa.String(length=36), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()
        ),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_code_table_documents_created_by",
        "code_table_documents",
        ["created_by"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_code_table_documents_created_by", table_name="code_table_documents"
    )
    op.drop_table("code_table_documents")
