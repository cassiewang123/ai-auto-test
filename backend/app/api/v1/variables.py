"""全局变量/工作空间变量 CRUD API."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import ForbiddenError, NotFoundError, ValidationError
from app.database import get_db
from app.models import GlobalVariable
from app.models.user import User
from app.schemas.common import DataResponse, PageResponse
from app.schemas.global_variable import (
    GlobalVariableCreate,
    GlobalVariableResponse,
    GlobalVariableUpdate,
)
from app.services.auth_service import get_current_user
from app.services.project_access import (
    ensure_project_role,
    project_ids_for_role,
)

router = APIRouter()

_SENSITIVE_VAR_MARKERS = (
    "token",
    "secret",
    "password",
    "passwd",
    "apikey",
    "api_key",
    "cookie",
    "authorization",
)


def _is_sensitive_var_name(name: str | None) -> bool:
    lowered = (name or "").lower()
    return any(marker in lowered for marker in _SENSITIVE_VAR_MARKERS)


def _serialize_var(
    var: GlobalVariable, *, current_user: User
) -> GlobalVariableResponse:
    data = GlobalVariableResponse.model_validate(var)
    if (
        not current_user.is_superuser
        and _is_sensitive_var_name(var.name)
        and (var.scope == "global" or not var.project_id)
    ):
        data.value = "****"
    return data


def _get_or_404(db: Session, var_id: str) -> GlobalVariable:
    var = db.get(GlobalVariable, var_id)
    if not var:
        raise NotFoundError("全局变量", var_id)
    return var


@router.get("", response_model=PageResponse[GlobalVariableResponse])
def list_variables(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=500),
    scope: str | None = Query(None, description="按作用域筛选：global/workspace"),
    project_id: str | None = Query(None, description="按项目筛选（workspace 作用域）"),
    name: str | None = Query(None, description="按名称模糊搜索"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """变量列表分页，支持按 scope/project_id/name 筛选."""
    query = select(GlobalVariable)
    count_query = select(func.count()).select_from(GlobalVariable)
    if scope:
        query = query.where(GlobalVariable.scope == scope)
        count_query = count_query.where(GlobalVariable.scope == scope)
    if project_id:
        ensure_project_role(db, current_user, project_id, "viewer")
        cond = or_(
            GlobalVariable.project_id == project_id,
            GlobalVariable.scope == "global",
        )
        query = query.where(cond)
        count_query = count_query.where(cond)
    elif not current_user.is_superuser:
        allowed_projects = project_ids_for_role(current_user.id, "viewer")
        cond = or_(
            GlobalVariable.scope == "global",
            GlobalVariable.project_id.in_(allowed_projects),
        )
        query = query.where(cond)
        count_query = count_query.where(cond)
    if name:
        query = query.where(GlobalVariable.name.ilike(f"%{name}%"))
        count_query = count_query.where(GlobalVariable.name.ilike(f"%{name}%"))

    total = db.execute(count_query).scalar_one()
    items = (
        db.execute(
            query.order_by(GlobalVariable.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return PageResponse[GlobalVariableResponse](
        data=[_serialize_var(v, current_user=current_user) for v in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{var_id}", response_model=DataResponse[GlobalVariableResponse])
def get_variable(
    var_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取单个变量."""
    var = _get_or_404(db, var_id)
    if var.project_id:
        ensure_project_role(db, current_user, var.project_id, "viewer")
    return DataResponse[GlobalVariableResponse](
        data=_serialize_var(var, current_user=current_user)
    )


@router.post("", response_model=DataResponse[GlobalVariableResponse])
def create_variable(
    payload: GlobalVariableCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """创建变量。workspace 作用域必须指定 project_id."""
    if payload.scope == "workspace" and not payload.project_id:
        raise ValidationError("workspace 作用域的变量必须指定 project_id")
    if payload.scope == "global" or not payload.project_id:
        if not current_user.is_superuser:
            raise ForbiddenError("仅超级管理员可创建全局变量")
    else:
        ensure_project_role(db, current_user, payload.project_id, "developer")
    if payload.var_type not in ("string", "number", "boolean", "json"):
        raise ValidationError(
            "var_type 必须为 string/number/boolean/json",
            detail={"var_type": payload.var_type},
        )
    var = GlobalVariable(**payload.model_dump())
    db.add(var)
    db.commit()
    db.refresh(var)
    return DataResponse[GlobalVariableResponse](
        data=_serialize_var(var, current_user=current_user)
    )


@router.put("/{var_id}", response_model=DataResponse[GlobalVariableResponse])
def update_variable(
    var_id: str,
    payload: GlobalVariableUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新变量（部分更新）."""
    var = _get_or_404(db, var_id)
    update_data = payload.model_dump(exclude_unset=True)
    next_scope = update_data.get("scope", var.scope)
    next_project_id = update_data.get("project_id", var.project_id)
    if (
        var.scope == "global"
        or not var.project_id
        or next_scope == "global"
        or not next_project_id
    ):
        if not current_user.is_superuser:
            raise ForbiddenError("仅超级管理员可修改全局变量")
    else:
        ensure_project_role(db, current_user, var.project_id, "developer")
        if next_project_id != var.project_id:
            ensure_project_role(db, current_user, next_project_id, "developer")
    if next_scope == "workspace" and not next_project_id:
        raise ValidationError("workspace 作用域的变量必须指定 project_id")
    if "var_type" in update_data and update_data["var_type"] not in (
        "string",
        "number",
        "boolean",
        "json",
    ):
        raise ValidationError(
            "var_type 必须为 string/number/boolean/json",
            detail={"var_type": update_data["var_type"]},
        )
    if (
        "value" in update_data
        and update_data["value"] == "****"
        and _is_sensitive_var_name(update_data.get("name", var.name))
    ):
        update_data.pop("value")
    for field, value in update_data.items():
        setattr(var, field, value)
    db.commit()
    db.refresh(var)
    return DataResponse[GlobalVariableResponse](
        data=_serialize_var(var, current_user=current_user)
    )


@router.delete("/{var_id}", response_model=DataResponse[GlobalVariableResponse])
def delete_variable(
    var_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除变量."""
    var = _get_or_404(db, var_id)
    if var.scope == "global" or not var.project_id:
        if not current_user.is_superuser:
            raise ForbiddenError("仅超级管理员可删除全局变量")
    else:
        ensure_project_role(db, current_user, var.project_id, "admin")
    data = _serialize_var(var, current_user=current_user)
    db.delete(var)
    db.commit()
    return DataResponse[GlobalVariableResponse](data=data)
