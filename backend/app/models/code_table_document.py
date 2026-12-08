"""Uploaded code-table documents used as data source for auto tests."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.database_types import JSONText


class CodeTableDocument(Base):
    """A parsed code-table document (xlsx / csv / docx) uploaded by a user."""

    __tablename__ = "code_table_documents"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    filename: Mapped[str] = mapped_column(String(256))
    # 解析后的码表结构：{"sheets": [...], "warnings": [...]}
    parsed: Mapped[dict] = mapped_column(JSONText, default=dict)
    # 列名 -> 候选值（造数时优先使用）
    column_values: Mapped[dict] = mapped_column(JSONText, default=dict)
    sheet_count: Mapped[int] = mapped_column(Integer, default=0)
    total_rows: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now()
    )
