"""环境管理 CRUD API.

SEC-08 改造：所有响应均返回脱敏数据；密码与 Cookie 值加密落库。
"""
from __future__ import annotations

import ipaddress
import re
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.exceptions import ForbiddenError, NotFoundError, ValidationError
from app.core.sanitizer import sanitize_cookies, sanitize_db_config
from app.database import get_db
from app.models import Environment
from app.models.user import User
from app.schemas.common import DataResponse, PageResponse
from app.schemas.environment import (
    EnvironmentCreate,
    EnvironmentDetailResponse,
    EnvironmentResponse,
    EnvironmentUpdate,
)
from app.services.auth_service import get_current_user
from app.services.db_probe import probe_database_connection
from app.services.db_tester import DatabaseConfig, validate_sqlite_database_path
from app.services.project_access import (
    ensure_project_assignment,
    ensure_project_role,
    ensure_resource_role,
    scope_project_resources,
)
from app.services.security.data_redaction import redact_sensitive_data
from app.services.security.secret_crypto import (
    SecretCryptoError,
    decrypt_db_config,
    encrypt_cookies,
    encrypt_db_config,
)

router = APIRouter()


def _to_env_response(env, *, mask_variables: bool = False) -> dict:
    """将 Environment ORM 对象转为不可泄密的响应字典."""
    raw_vars = dict(env.variables or {})
    variables = redact_sensitive_data(raw_vars) if mask_variables else raw_vars
    return {
        "id": env.id,
        "name": env.name,
        "description": env.description,
        "base_url": env.base_url,
        "variables": variables,
        "db_config": sanitize_db_config(env.db_config),
        "cookies": sanitize_cookies(env.cookies),
        "is_active": env.is_active,
        "allow_private": bool(env.allow_private),
        "project_id": env.project_id,
        "created_by": env.created_by,
        "created_at": env.created_at,
        "updated_at": env.updated_at,
    }


def _cookie_identity(cookie: dict) -> tuple:
    return (
        cookie.get("name"),
        cookie.get("domain"),
        cookie.get("path", "/"),
    )


def _db_connection_identity(
    config: dict | None,
) -> tuple[str, str, int | None, str, str]:
    """Build normalized target identity so masked passwords cannot be rebound."""
    cfg = config or {}
    db_type = str(cfg.get("db_type") or "").strip().lower()
    if db_type == "postgres":
        db_type = "postgresql"
    host = str(cfg.get("host") or "").strip().lower()
    raw_port = cfg.get("port")
    port: int | None
    if raw_port in (None, ""):
        port = None
    else:
        try:
            port = int(raw_port)
        except (TypeError, ValueError):
            port = None
    raw_user = cfg["username"] if "username" in cfg else cfg.get("user")
    username = str(raw_user or "").strip()
    database = str(cfg.get("database") or "").strip()
    return (db_type, host, port, username, database)


def _validate_api_db_config(config: dict | None) -> None:
    if not config:
        return
    if str(config.get("db_type") or "").strip().lower() == "sqlite":
        try:
            validate_sqlite_database_path(
                str(config.get("database") or ""),
                allow_direct_files=False,
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc


def _prepare_db_config(
    config: dict | None,
    existing: dict | None = None,
) -> dict | None:
    """Encrypt a database password and preserve a masked existing value."""
    if config is None:
        return None
    candidate = dict(config)
    candidate.pop("has_password", None)
    _validate_api_db_config(candidate)
    existing_password = existing.get("password") if existing else None
    same_target = (
        existing is not None
        and _db_connection_identity(candidate) == _db_connection_identity(existing)
    )
    if candidate.get("password") == "****":
        if existing_password:
            if not same_target:
                raise ValidationError(
                    "修改数据库连接目标或账号后必须重新输入密码，不能复用原密码"
                )
            candidate["password"] = existing_password
        else:
            candidate.pop("password", None)
    elif (
        "password" not in candidate or candidate.get("password") in (None, "")
    ):
        if same_target and existing_password:
            candidate["password"] = existing_password
        else:
            candidate.pop("password", None)
    return encrypt_db_config(candidate)


def _prepare_cookies(
    cookies: list[dict] | None,
    existing: list[dict] | None = None,
) -> list[dict]:
    """Encrypt Cookie values and preserve values represented by response masks."""
    existing_by_identity = {
        _cookie_identity(cookie): cookie for cookie in existing or []
    }
    candidates: list[dict] = []
    for cookie in cookies or []:
        candidate = dict(cookie)
        candidate.pop("has_value", None)
        previous = existing_by_identity.get(_cookie_identity(candidate))
        previous_value = previous.get("value") if previous else None
        if candidate.get("value") == "****":
            if previous_value:
                candidate["value"] = previous_value
            else:
                candidate.pop("value", None)
        elif "value" not in candidate and previous_value:
            candidate["value"] = previous_value
        candidates.append(candidate)
    return encrypt_cookies(candidates)


def _encrypt_environment_fields(
    data: dict,
    *,
    existing_db_config: dict | None = None,
    existing_cookies: list[dict] | None = None,
) -> dict:
    encrypted = dict(data)
    try:
        if "db_config" in encrypted:
            encrypted["db_config"] = _prepare_db_config(
                encrypted["db_config"],
                existing_db_config,
            )
        if "cookies" in encrypted:
            encrypted["cookies"] = _prepare_cookies(
                encrypted["cookies"],
                existing_cookies,
            )
    except (SecretCryptoError, TypeError) as exc:
        raise ValidationError(
            "敏感字段加密失败",
            detail=str(exc),
        ) from exc
    return encrypted


def validate_base_url(url: str) -> bool:
    """Validate an HTTP(S) URL with an IP address or DNS hostname."""
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return False
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or (port is not None and not 1 <= port <= 65535)
    ):
        return False

    host = parsed.hostname.rstrip(".")
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        pass
    if host == "localhost":
        return True
    if len(host) > 253:
        return False
    labels = host.split(".")
    return all(
        1 <= len(label) <= 63
        and re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?", label)
        for label in labels
    )


@router.get("", response_model=PageResponse[EnvironmentResponse])
def list_environments(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    name: str | None = Query(None, description="按名称模糊搜索"),
    project_id: str | None = Query(None, description="按项目过滤"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """环境列表分页，支持按 name / project_id 搜索并按归属权限隔离."""
    query = scope_project_resources(
        select(Environment),
        Environment,
        current_user,
        "viewer",
        owner_field="created_by",
    )
    count_query = scope_project_resources(
        select(func.count()).select_from(Environment),
        Environment,
        current_user,
        "viewer",
        owner_field="created_by",
    )
    if project_id:
        ensure_project_role(db, current_user, project_id, "viewer")
        query = query.where(Environment.project_id == project_id)
        count_query = count_query.where(Environment.project_id == project_id)
    if name:
        query = query.where(Environment.name.ilike(f"%{name}%"))
        count_query = count_query.where(Environment.name.ilike(f"%{name}%"))

    total = db.execute(count_query).scalar_one()

    # 分页
    items = (
        db.execute(
            query.order_by(Environment.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    mask_vars = not current_user.is_superuser
    return PageResponse[EnvironmentResponse](
        data=[_to_env_response(e, mask_variables=mask_vars) for e in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/db-test", response_model=DataResponse[dict])
def test_database_connection(
    payload: dict,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Probe a database connection before saving the environment.

    直接使用表单里当前填写的参数（未保存也能测），密码为 ``****`` 时仅在
    连接目标与账号完全一致时复用已保存环境里的真实密码，避免前端拿到明文
    或通过修改 host/port 将旧密码外泄。
    """
    config_payload = dict(payload or {})
    config_payload.pop("has_password", None)
    env_id = config_payload.pop("environment_id", None)
    project_id = config_payload.pop("project_id", None)

    existing_env = None
    if env_id:
        existing_env = db.get(Environment, env_id)
        if not existing_env:
            raise NotFoundError("环境", env_id)
        ensure_resource_role(
            db, current_user, existing_env, "developer", owner_field="created_by"
        )
    elif project_id:
        ensure_project_role(db, current_user, project_id, "developer")

    # 表单与库里都叫 user，DatabaseConfig 用的是 username，先做归一化再比对目标身份
    if "user" in config_payload:
        user_value = config_payload.pop("user")
        config_payload.setdefault("username", user_value)
    if config_payload.get("username") in (None, "") and "username" not in config_payload:
        config_payload.pop("username", None)

    if not config_payload.get("db_type"):
        raise ValidationError("请选择数据库类型")
    _validate_api_db_config(config_payload)

    existing_password = None
    same_target = False
    if existing_env and existing_env.db_config:
        same_target = _db_connection_identity(config_payload) == _db_connection_identity(
            existing_env.db_config
        )
        try:
            decrypted = decrypt_db_config(existing_env.db_config) or {}
            existing_password = decrypted.get("password")
        except Exception:  # noqa: BLE001 - fall back to provided value
            existing_password = None

    password = config_payload.get("password")
    if password == "****":
        # 掩码值永远不能当成真实密码传给驱动；目标变更时拒绝复用旧密码
        if existing_password:
            if not same_target:
                raise ValidationError(
                    "修改数据库连接目标或账号后必须重新输入密码，不能复用原密码"
                )
            config_payload["password"] = existing_password
        else:
            config_payload.pop("password", None)
    elif password in (None, ""):
        if same_target and existing_password:
            config_payload["password"] = existing_password
        else:
            config_payload.pop("password", None)

    try:
        config = DatabaseConfig(**config_payload)
    except Exception as exc:  # noqa: BLE001 - invalid payload
        raise ValidationError("数据库配置不合法", detail=str(exc)) from exc

    result = probe_database_connection(config)
    return DataResponse[dict](data=result.to_dict())


@router.get("/{env_id}", response_model=DataResponse[EnvironmentDetailResponse])
def get_environment(
    env_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取单个环境（敏感字段脱敏）."""
    env = db.get(Environment, env_id)
    if not env:
        raise NotFoundError("环境", env_id)
    ensure_resource_role(db, current_user, env, "viewer", owner_field="created_by")
    return DataResponse[EnvironmentDetailResponse](
        data=_to_env_response(env, mask_variables=not current_user.is_superuser)
    )


@router.post("", response_model=DataResponse[EnvironmentDetailResponse])
def create_environment(
    payload: EnvironmentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """创建环境."""
    if payload.allow_private and not current_user.is_superuser:
        raise ForbiddenError("仅超级管理员可开启环境的「允许访问内网地址」")
    if payload.project_id:
        ensure_project_role(db, current_user, payload.project_id, "developer")
    if not validate_base_url(payload.base_url):
        raise ValidationError(
            "base_url 必须是有效的 HTTP(S) 地址",
            detail={"base_url": payload.base_url},
        )
    data = _encrypt_environment_fields(payload.model_dump())
    data["created_by"] = current_user.id
    env = Environment(**data)
    db.add(env)
    db.commit()
    db.refresh(env)
    return DataResponse[EnvironmentDetailResponse](
        data=_to_env_response(env, mask_variables=not current_user.is_superuser)
    )


@router.put("/{env_id}", response_model=DataResponse[EnvironmentDetailResponse])
def update_environment(
    env_id: str,
    payload: EnvironmentUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新环境（部分更新）。"""
    env = db.get(Environment, env_id)
    if not env:
        raise NotFoundError("环境", env_id)
    ensure_resource_role(db, current_user, env, "developer", owner_field="created_by")
    update_data = payload.model_dump(exclude_unset=True)
    if "project_id" in update_data:
        ensure_project_assignment(
            db,
            current_user,
            update_data["project_id"],
            "developer",
            allow_unscoped_owner=True,
            unscoped_owner_id=env.created_by,
        )
    if (
        update_data.get("allow_private") is True
        and not env.allow_private
        and not current_user.is_superuser
    ):
        raise ForbiddenError("仅超级管理员可开启环境的「允许访问内网地址」")
    # 如果更新了 base_url，需要校验 URL 格式
    if (
        "base_url" in update_data
        and update_data["base_url"] is not None
        and not validate_base_url(update_data["base_url"])
    ):
        raise ValidationError(
            "base_url 必须是有效的 HTTP(S) 地址",
            detail={"base_url": update_data["base_url"]},
        )
    update_data = _encrypt_environment_fields(
        update_data,
        existing_db_config=env.db_config,
        existing_cookies=env.cookies,
    )
    if "variables" in update_data and isinstance(update_data["variables"], dict):
        existing_vars = dict(env.variables or {})
        merged_vars = {}
        for k, v in update_data["variables"].items():
            if v == "****" and k in existing_vars:
                merged_vars[k] = existing_vars[k]
            else:
                merged_vars[k] = v
        update_data["variables"] = merged_vars
    for field, value in update_data.items():
        setattr(env, field, value)
    db.commit()
    db.refresh(env)
    return DataResponse[EnvironmentDetailResponse](
        data=_to_env_response(env, mask_variables=not current_user.is_superuser)
    )


@router.delete("/{env_id}", response_model=DataResponse[EnvironmentDetailResponse])
def delete_environment(
    env_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除环境（清理用例、计划、结果与自动测试中的可空外键引用）."""
    if not current_user.is_superuser:
        raise ForbiddenError("仅超级管理员可删除环境")
    from app.models.auto_test import AutoTestRun
    from app.models.test_case import TestCase
    from app.models.test_plan import TestPlan
    from app.models.test_result import TestResult
    from app.models.ui_test_case import UiTestCase

    env = db.get(Environment, env_id)
    if not env:
        raise NotFoundError("环境", env_id)
    data = _to_env_response(env)
    db.execute(
        update(TestCase)
        .where(TestCase.environment_id == env_id)
        .values(environment_id=None)
    )
    db.execute(
        update(UiTestCase)
        .where(UiTestCase.environment_id == env_id)
        .values(environment_id=None)
    )
    db.execute(
        update(TestPlan)
        .where(TestPlan.environment_id == env_id)
        .values(environment_id=None)
    )
    db.execute(
        update(TestResult)
        .where(TestResult.environment_id == env_id)
        .values(environment_id=None)
    )
    db.execute(
        update(AutoTestRun)
        .where(AutoTestRun.db_environment_id == env_id)
        .values(db_environment_id=None)
    )
    db.execute(
        update(AutoTestRun)
        .where(AutoTestRun.api_environment_id == env_id)
        .values(api_environment_id=None)
    )
    db.delete(env)
    db.commit()
    return DataResponse[EnvironmentDetailResponse](data=data)
