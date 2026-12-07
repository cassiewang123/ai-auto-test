"""Code/database-driven automated API test runs."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.database_types import JSONText


class AutoTestRun(Base):
    """A persisted code/database-assisted API test run."""

    __tablename__ = "auto_test_runs"

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    name: Mapped[str] = mapped_column(String(256))
    group_path: Mapped[str] = mapped_column(String(256), index=True)
    project_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    source_path: Mapped[str] = mapped_column(String(1024))
    db_environment_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("environments.id", ondelete="SET NULL"),
        nullable=True,
    )
    api_environment_id: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("environments.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(16), default="queued", index=True)
    progress: Mapped[str | None] = mapped_column(String(256), nullable=True)
    options: Mapped[dict] = mapped_column(JSONText, default=dict)
    analysis: Mapped[dict | None] = mapped_column(JSONText, nullable=True)
    summary: Mapped[dict | None] = mapped_column(JSONText, nullable=True)
    report: Mapped[dict | None] = mapped_column(JSONText, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(
        String(36),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
