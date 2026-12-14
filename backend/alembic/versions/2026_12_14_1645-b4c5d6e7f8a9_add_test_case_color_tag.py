"""add test case color tag

Revision ID: b4c5d6e7f8a9
Revises: a3b4c5d6e7f8
Create Date: 2026-12-14 16:45:00

接口目录原本只按最近执行结果自动着色。执行失败并不总代表需要关注
（例如预期内的异常用例），因此新增可手动标记的颜色，优先级高于自动着色。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b4c5d6e7f8a9"
down_revision: str | None = "a3b4c5d6e7f8"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("test_cases") as batch_op:
        batch_op.add_column(
            sa.Column("color_tag", sa.String(length=20), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("test_cases") as batch_op:
        batch_op.drop_column("color_tag")
