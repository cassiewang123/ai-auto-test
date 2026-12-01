"""add async status fields to requirement analyses

Revision ID: d5e7c9b1f3a6
Revises: c4f6a8b0d2e4
Create Date: 2026-12-01 15:00:00

需求分析会真实调用多模态模型读页面原型图（实测 93 秒），同步请求必然超时。
改为后台执行 + 前端轮询，因此需要状态字段：

- ``status``：queued / running / succeeded / failed
- ``progress``：进度说明，如「正在调用大模型分析（含 2 张页面原型图）」
- ``error_message``：失败原因

历史数据默认 ``succeeded``——它们都是已经完成的结果，不应显示为处理中。
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "d5e7c9b1f3a6"
down_revision: str | None = "c4f6a8b0d2e4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("requirement_analyses") as batch:
        batch.add_column(
            sa.Column(
                "status",
                sa.String(length=16),
                nullable=False,
                server_default="succeeded",
            )
        )
        batch.add_column(sa.Column("progress", sa.String(length=256)))
        batch.add_column(sa.Column("error_message", sa.Text()))
    op.create_index(
        "ix_requirement_analyses_status",
        "requirement_analyses",
        ["status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_requirement_analyses_status", table_name="requirement_analyses"
    )
    with op.batch_alter_table("requirement_analyses") as batch:
        batch.drop_column("error_message")
        batch.drop_column("progress")
        batch.drop_column("status")
