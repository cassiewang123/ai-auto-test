"""add test case request timeout

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-12-07 16:30:00

用例级单次请求超时：慢接口（触发远端刷新/推送）需要比默认 30s 更久，
否则平台会在接口仍在处理时判超时，返回「ReadTimeout: timed out」。
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f2a3b4c5d6e7"
down_revision: str | None = "e1f2a3b4c5d6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # server_default 保证已有行直接拿到历史默认值 30 秒，行为不变
    op.add_column(
        "test_cases",
        sa.Column(
            "timeout",
            sa.Float(),
            nullable=False,
            server_default=sa.text("30.0"),
        ),
    )


def downgrade() -> None:
    op.drop_column("test_cases", "timeout")
