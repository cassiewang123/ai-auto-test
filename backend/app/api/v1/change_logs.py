"""接口变更历史 API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.database import get_db
from app.models.change_log import InterfaceChangeLog
from app.models.test_case import TestCase
from app.models.user import User
from app.schemas.common import DataResponse, PageResponse
from app.services.auth_service import get_current_user
from app.services.project_access import (
    ensure_resource_role,
    scope_project_resources,
)
from app.services.security.data_redaction import redact_sensitive_data

router = APIRouter()


def _serialize_log(log: InterfaceChangeLog) -> dict:
    return {
        "id": log.id,
        "test_case_id": log.test_case_id,
        "action": log.action,
        "before": redact_sensitive_data(log.before),
        "after": redact_sensitive_data(log.after),
        "changed_fields": log.changed_fields,
        "created_at": log.created_at.isoformat() if log.created_at else None,
    }


@router.get("/{case_id}", response_model=PageResponse[dict])
def list_change_logs(
    case_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取某个接口的变更历史（按时间倒序）."""
    case = db.get(TestCase, case_id)
    if case is not None:
        ensure_resource_role(db, current_user, case, "viewer", owner_field=None)
    elif not current_user.is_superuser:
        raise NotFoundError("测试用例", case_id)

    base_filter = InterfaceChangeLog.test_case_id == case_id
    total = db.execute(
        select(func.count())
        .select_from(InterfaceChangeLog)
        .where(base_filter)
    ).scalar_one()

    items = (
        db.execute(
            select(InterfaceChangeLog)
            .where(base_filter)
            .order_by(desc(InterfaceChangeLog.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    data = [_serialize_log(i) for i in items]
    return PageResponse(data=data, total=total, page=page, page_size=page_size)


@router.get("", response_model=PageResponse[dict])
def list_all_change_logs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取所有接口变更历史（按时间倒序）。"""
    count_stmt = select(func.count()).select_from(InterfaceChangeLog)
    items_stmt = select(InterfaceChangeLog)
    if not current_user.is_superuser:
        visible_case_ids = scope_project_resources(
            select(TestCase.id), TestCase, current_user, owner_field=None
        )
        count_stmt = count_stmt.where(
            InterfaceChangeLog.test_case_id.in_(visible_case_ids)
        )
        items_stmt = items_stmt.where(
            InterfaceChangeLog.test_case_id.in_(visible_case_ids)
        )

    total = db.execute(count_stmt).scalar_one()
    items = (
        db.execute(
            items_stmt
            .order_by(desc(InterfaceChangeLog.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    data = [_serialize_log(i) for i in items]
    return PageResponse(data=data, total=total, page=page, page_size=page_size)
