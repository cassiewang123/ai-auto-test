"""执行期变量加载与合并.

变量优先级（由低到高）：
    全局变量 -> 工作空间变量 -> 环境变量 -> 调用方传入的临时变量

所有执行入口（单条执行、批量执行、异步任务、定时任务、数据驱动、性能场景）都应
通过本模块加载变量，避免出现"用例里写了 {{变量}} 却没有渲染"的问题。
"""
from __future__ import annotations

import json
from typing import Any

from sqlalchemy.orm import Session


def cast_variable(value: str | None, var_type: str) -> Any:
    """按变量类型转换字符串值为对应 Python 类型."""
    if value is None:
        return ""
    try:
        if var_type == "number":
            if "." in str(value):
                return float(value)
            return int(value)
        if var_type == "boolean":
            return str(value).lower() in ("true", "1", "yes")
        if var_type == "json":
            return json.loads(value)
    except (ValueError, TypeError):
        pass
    return value


def load_global_variables(
    db: Session, project_id: str | None = None
) -> dict[str, Any]:
    """加载全局变量与指定项目的工作空间变量，返回变量字典."""
    from app.models import GlobalVariable

    query = db.query(GlobalVariable).filter(GlobalVariable.is_active.is_(True))
    if project_id:
        from sqlalchemy import or_

        query = query.filter(
            or_(
                GlobalVariable.scope == "global",
                GlobalVariable.project_id == project_id,
            )
        )
    else:
        query = query.filter(GlobalVariable.scope == "global")

    variables: dict[str, Any] = {}
    for var in query.all():
        variables[var.name] = cast_variable(var.value, var.var_type)
    return variables


def load_case_variables(
    db: Session, case, extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    """加载用例执行所需的完整变量池（含环境变量覆盖）."""
    variables = load_global_variables(db, getattr(case, "project_id", None))
    environment_id = getattr(case, "environment_id", None)
    if environment_id:
        from app.models.environment import Environment

        env = db.get(Environment, environment_id)
        if env:
            variables.update(env.variables or {})
    if extra:
        variables.update(extra)
    return variables


def load_environment_context(
    db: Session, case, environment_override_id: str | None = None
) -> tuple[dict[str, Any], list[dict], str | None, bool]:
    """加载用例的环境变量、Cookie、base_url 与内网放行开关.

    ``environment_override_id`` 优先于用例自身绑定环境（如列表页顶部选中的环境）。

    Returns:
        (环境变量, 环境 Cookie, base_url, 是否允许内网)
    """
    environment_id = environment_override_id or getattr(case, "environment_id", None)
    if not environment_id:
        return {}, [], None, False

    from app.models.environment import Environment
    from app.services.security.secret_crypto import (
        SecretCryptoError,
        decrypt_cookies,
    )

    env = db.get(Environment, environment_id)
    if not env:
        return {}, [], None, False
    try:
        cookies = decrypt_cookies(env.cookies)
    except (SecretCryptoError, TypeError):
        cookies = []
    return (
        dict(env.variables or {}),
        cookies,
        env.base_url,
        bool(getattr(env, "allow_private", False)),
    )


# 未配置超时（或配置非法）时的兜底值，与历史行为保持一致。
DEFAULT_CASE_TIMEOUT = 30.0
# 防止误填超大值把工作线程长期占住。
MAX_CASE_TIMEOUT = 1800.0


def case_timeout(case, default: float = DEFAULT_CASE_TIMEOUT) -> float:
    """读取用例配置的单次请求超时（秒），非法值回退到 ``default``.

    慢接口（触发远端刷新/推送）在默认 30s 内不返回时会得到
    「ReadTimeout: timed out」，看起来像平台故障，实际是平台等不及。
    用例级 ``timeout`` 允许为这类接口单独放宽。
    """
    raw = getattr(case, "timeout", None)
    if raw is None:
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if value <= 0:
        return default
    return min(value, MAX_CASE_TIMEOUT)
