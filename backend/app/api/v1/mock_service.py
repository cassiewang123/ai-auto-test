"""Mock 服务 API：Mock 配置 CRUD + Mock 请求处理端点（含 Phase 4 故障注入/动态响应/优先级匹配）."""
from __future__ import annotations

import asyncio
import json
import random
import re

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.database import get_db
from app.models.mock_config import MockConfig
from app.models.user import User
from app.schemas.common import DataResponse, PageResponse
from app.schemas.mock import (
    FaultInjectionSpec,
    MockConfigCreate,
    MockConfigResponse,
    MockConfigUpdate,
)
from app.services.auth_service import get_current_user
from app.services.project_access import (
    ensure_project_assignment,
    ensure_project_role,
    ensure_resource_role,
    scope_project_resources,
)

router = APIRouter()
# 公开 Mock 执行入口（无 JWT）：仅暴露 mock 分发处理函数，不包含配置 CRUD
public_router = APIRouter()


# ---------------------------------------------------------------------------
# 序列化与工具函数
# ---------------------------------------------------------------------------


def _safe_json_loads(text: str | None) -> dict | None:
    """安全解析 JSON 字符串；解析失败返回 None。"""
    if not text:
        return None
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return None


def _safe_fault_injection(text: str | None) -> dict:
    """解析故障注入配置，返回字段齐全的 dict（缺失字段使用默认值）。"""
    defaults = {
        "delay_ms": 0,
        "timeout": False,
        "disconnect": False,
        "error_rate": 0,
        "error_status": 500,
        "rate_limit": None,
    }
    parsed = _safe_json_loads(text)
    if not isinstance(parsed, dict):
        return defaults
    for k, v in defaults.items():
        parsed.setdefault(k, v)
    return parsed


def _serialize_config(c: MockConfig) -> dict:
    return {
        "id": c.id,
        "name": c.name,
        "method": c.method,
        "path": c.path,
        "status_code": c.status_code,
        "response_headers": c.response_headers,
        "response_body": c.response_body,
        "delay_ms": c.delay_ms,
        "is_enabled": c.is_enabled,
        "project_id": c.project_id,
        # Phase 4 新增字段
        "response_template": c.response_template,
        "match_rules": _safe_json_loads(c.match_rules),
        "priority": c.priority,
        "stateful_config": _safe_json_loads(c.stateful_config),
        "fault_injection": _safe_fault_injection(c.fault_injection),
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


def _normalize_path(path: str) -> str:
    """归一化路径：去除首尾斜杠，便于匹配."""
    return path.strip().strip("/")


_MAX_MOCK_DELAY_SECONDS = 5.0


def _build_request_context(request: Request, raw_body: bytes = b"") -> dict:
    """构建用于模板替换与匹配的请求上下文 dict.

    返回结构示例：
        {
            "method": "POST",
            "url": "/mock/foo?x=1",
            "path": "/mock/foo",
            "query": {"x": "1"},
            "headers": {"x-custom": "...", "content-type": "..."},
            "body": {...} | None,
        }
    """
    # headers 转小写键，便于 case-insensitive 访问
    headers = {k.lower(): v for k, v in request.headers.items()}
    # query params（多值取第一个）
    query = {k: v for k, v in request.query_params.items()}
    body: dict | None = None
    if raw_body:
        try:
            parsed = json.loads(raw_body.decode("utf-8"))
            if isinstance(parsed, dict):
                body = parsed
            elif isinstance(parsed, list):
                body = {"_list": parsed}
        except (ValueError, TypeError, UnicodeDecodeError):
            body = None
    return {
        "method": request.method,
        "url": str(request.url),
        "path": request.url.path,
        "query": query,
        "headers": headers,
        "body": body or {},
    }


def _get_nested(ctx: dict, dotted_key: str):
    """从上下文中按点分路径取值。

    支持形如：
      - "request.body.user_id"
      - "request.headers.x-custom"
      - "request.query.page"
    """
    parts = dotted_key.split(".")
    if parts and parts[0] == "request" and "request" not in ctx:
        parts = parts[1:]
    current: object = ctx
    for part in parts:
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return None
    return current


def _match_rules_satisfied(match_rules: dict | None, ctx: dict) -> bool:
    """检查请求上下文是否满足 match_rules 中的所有约束。

    match_rules 形如 {"request.headers.x-custom": "abc", "request.body.user_id": 123}
    缺失字段或值不匹配时返回 False。
    """
    if not match_rules:
        return True
    for key, expected in match_rules.items():
        actual = _get_nested(ctx, key)
        if actual is None:
            return False
        # 类型宽松比较：字符串化后比较
        if str(actual) != str(expected):
            return False
    return True


# 简单变量替换正则：匹配 {{ namespace.path }}
_TEMPLATE_VAR_RE = re.compile(r"\{\{\s*([\w.\-]+)\s*\}\}")


def _render_template(template: str, ctx: dict) -> str:
    """对模板做简单变量替换。

    支持 {{request.body.field}}、{{request.headers.x-custom}}、{{request.query.page}} 等。
    未匹配到值的占位符替换为空字符串。
    """
    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        value = _get_nested(ctx, key)
        if value is None:
            return ""
        if isinstance(value, (dict, list)):
            return json.dumps(value, ensure_ascii=False)
        return str(value)

    return _TEMPLATE_VAR_RE.sub(_replace, template)


def _dump_json_field(value) -> str | None:
    """将 dict/list 序列化为 JSON 文本；None 保持 None。"""
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Mock 配置 CRUD
# ---------------------------------------------------------------------------

@router.get("", response_model=PageResponse[dict])
def list_configs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    project_id: str | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Mock 配置列表分页."""
    query = scope_project_resources(
        select(MockConfig), MockConfig, current_user, "viewer", owner_field=None
    )
    count_q = scope_project_resources(
        select(func.count()).select_from(MockConfig),
        MockConfig,
        current_user,
        "viewer",
        owner_field=None,
    )
    if project_id:
        ensure_project_role(db, current_user, project_id, "viewer")
        query = query.where(MockConfig.project_id == project_id)
        count_q = count_q.where(MockConfig.project_id == project_id)
    total = db.execute(count_q).scalar_one()
    configs = (
        db.execute(
            query.order_by(MockConfig.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    data = [_serialize_config(c) for c in configs]
    return PageResponse(data=data, total=total, page=page, page_size=page_size)


@router.post("", response_model=DataResponse[dict])
def create_config(
    payload: MockConfigCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """创建 Mock 配置（含故障注入/动态响应/匹配规则/优先级等已实现字段）.

    stateful_config / fault_injection.rate_limit 为预留未实现字段，Schema 层拒绝非空值。
    """
    ensure_project_assignment(db, current_user, payload.project_id, "developer")
    data = payload.model_dump()
    # dict/list 类字段序列化为 JSON 文本存储（模型对应字段是 Text）
    data["match_rules"] = _dump_json_field(data.get("match_rules"))
    data["stateful_config"] = _dump_json_field(data.get("stateful_config"))
    data["fault_injection"] = _dump_json_field(data.get("fault_injection"))
    config = MockConfig(**data)
    db.add(config)
    db.commit()
    db.refresh(config)
    return DataResponse(data={"id": config.id, "name": config.name})


@router.get("/{config_id}", response_model=DataResponse[dict])
def get_config(
    config_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取单个 Mock 配置."""
    config = db.get(MockConfig, config_id)
    if not config:
        raise NotFoundError("Mock 配置", config_id)
    ensure_resource_role(db, current_user, config, "viewer", owner_field=None)
    return DataResponse(data=_serialize_config(config))


@router.put("/{config_id}", response_model=DataResponse[dict])
def update_config(
    config_id: str,
    payload: MockConfigUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新 Mock 配置（部分更新；未提交的字段保持原值，不会清空高级配置）.

    高级字段（priority / match_rules / response_template / fault_injection）
    仅在请求体显式包含时才覆盖；exclude_unset 保证其它高级字段不被误清空。
    """
    config = db.get(MockConfig, config_id)
    if not config:
        raise NotFoundError("Mock 配置", config_id)
    ensure_resource_role(db, current_user, config, "developer", owner_field=None)
    data = payload.model_dump(exclude_unset=True)
    if "project_id" in data and data["project_id"] != config.project_id:
        ensure_project_assignment(db, current_user, data["project_id"], "developer")
    # dict/list 类字段序列化为 JSON 文本存储
    if "match_rules" in data:
        data["match_rules"] = _dump_json_field(data["match_rules"])
    if "stateful_config" in data:
        data["stateful_config"] = _dump_json_field(data["stateful_config"])
    if "fault_injection" in data:
        data["fault_injection"] = _dump_json_field(data["fault_injection"])
    for field, value in data.items():
        setattr(config, field, value)
    db.commit()
    return DataResponse(data={"id": config.id, "name": config.name})


@router.delete("/{config_id}", response_model=DataResponse[dict])
def delete_config(
    config_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除 Mock 配置."""
    config = db.get(MockConfig, config_id)
    if not config:
        raise NotFoundError("Mock 配置", config_id)
    ensure_resource_role(db, current_user, config, "admin", owner_field=None)
    db.delete(config)
    db.commit()
    return DataResponse(data={"id": config_id, "deleted": True})


@router.post("/{config_id}/toggle", response_model=DataResponse[dict])
def toggle_config(
    config_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """启用/停用 Mock 配置."""
    config = db.get(MockConfig, config_id)
    if not config:
        raise NotFoundError("Mock 配置", config_id)
    ensure_resource_role(db, current_user, config, "developer", owner_field=None)
    config.is_enabled = not config.is_enabled
    db.commit()
    return DataResponse(data={"id": config.id, "is_enabled": config.is_enabled})


# ---------------------------------------------------------------------------
# Mock 请求处理端点（通配路由）—— Phase 4 增强：优先级 / match_rules / 故障注入 / 模板
# ---------------------------------------------------------------------------

@router.api_route(
    "/mock/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
)
async def handle_mock_request(path: str, request: Request, db: Session = Depends(get_db)):
    """根据 method + path 匹配 MockConfig，返回配置的响应.

    Phase 4 增强：
    - 按 priority 降序匹配，最先匹配到的配置生效
    - 支持 match_rules：基于请求头/查询参数/请求体字段进一步过滤
    - 支持故障注入：delay_ms / timeout / disconnect / error_rate
    - 支持响应模板变量替换 {{request.body.field}} / {{request.headers.x-custom}}
    """
    normalized = _normalize_path(path)
    raw_body = await request.body()
    ctx = _build_request_context(request, raw_body)

    configs = (
        db.execute(
            select(MockConfig).where(MockConfig.is_enabled.is_(True))
        )
        .scalars()
        .all()
    )

    # 按 priority 降序排序，priority 相同时保持数据库返回顺序
    configs_sorted = sorted(configs, key=lambda c: c.priority or 0, reverse=True)

    matched_snapshot: dict | None = None
    for c in configs_sorted:
        if c.method.upper() != request.method.upper():
            continue
        if _normalize_path(c.path) != normalized:
            continue
        # 检查 match_rules 是否满足
        match_rules = _safe_json_loads(c.match_rules)
        if not _match_rules_satisfied(match_rules, ctx):
            continue
        matched_snapshot = {
            "fault_injection": _safe_fault_injection(c.fault_injection),
            "delay_ms": c.delay_ms or 0,
            "response_headers": dict(c.response_headers or {}),
            "response_template": c.response_template,
            "response_body": c.response_body or "",
            "status_code": c.status_code,
        }
        break
    # 立即释放 DB 连接，避免睡眠/延迟期间占用连接池
    db.close()

    if matched_snapshot is None:
        return Response(
            content=json.dumps(
                {"error": "未匹配到 Mock 配置", "method": request.method, "path": f"/{path}"},
                ensure_ascii=False,
            ).encode("utf-8"),
            status_code=404,
            media_type="application/json",
        )

    # --- Phase 4: 故障注入 ---
    fault = matched_snapshot["fault_injection"]

    # 模拟超时：限制最长异步休眠，避免阻塞线程与连接池
    if fault.get("timeout"):
        await asyncio.sleep(_MAX_MOCK_DELAY_SECONDS)
        return Response(
            content=json.dumps({"error": "mock timeout"}).encode("utf-8"),
            status_code=504,
            media_type="application/json",
        )

    # 立即断开连接：返回空响应 + 502（Starlette 无法真正 RST，用 502 近似）
    if fault.get("disconnect"):
        return Response(
            content=b"",
            status_code=502,
            media_type="application/json",
        )

    # 故障注入延迟（叠加在 delay_ms 之上，总延迟受上限保护）
    fault_delay_s = min(max(0.0, float(fault.get("delay_ms") or 0) / 1000.0), _MAX_MOCK_DELAY_SECONDS)
    if fault_delay_s > 0:
        await asyncio.sleep(fault_delay_s)

    # 按概率返回错误状态码
    error_rate = float(fault.get("error_rate") or 0)
    if error_rate > 0:
        if random.random() < error_rate:
            error_status = int(fault.get("error_status") or 500)
            return Response(
                content=json.dumps(
                    {"error": "fault injection", "status": error_status},
                    ensure_ascii=False,
                ).encode("utf-8"),
                status_code=error_status,
                media_type="application/json",
            )

    # --- 基础响应延迟（异步休眠且限制上限） ---
    base_delay_s = min(
        max(0.0, float(matched_snapshot["delay_ms"]) / 1000.0),
        max(0.0, _MAX_MOCK_DELAY_SECONDS - fault_delay_s),
    )
    if base_delay_s > 0:
        await asyncio.sleep(base_delay_s)

    headers = matched_snapshot["response_headers"]

    # --- Phase 4: 动态响应模板 ---
    if matched_snapshot["response_template"]:
        body = _render_template(matched_snapshot["response_template"], ctx)
    else:
        body = matched_snapshot["response_body"]

    # 若未显式指定 Content-Type，尝试推断
    has_content_type = any(k.lower() == "content-type" for k in headers)
    if not has_content_type:
        try:
            json.loads(body)
            headers["Content-Type"] = "application/json"
        except (ValueError, TypeError):
            headers["Content-Type"] = "text/plain"

    return Response(
        content=body.encode("utf-8"),
        status_code=matched_snapshot["status_code"],
        headers=headers,
    )


__all__ = [
    "router",
    "MockConfigCreate",
    "MockConfigUpdate",
    "MockConfigResponse",
    "FaultInjectionSpec",
]


# ---------------------------------------------------------------------------
# 公开 Mock 调用入口：/api/v1/mock/{path:path}（无 JWT，仅分发，不暴露 CRUD）
# 外部系统可直接 POST/GET，与原 /api/v1/mock-service/mock/{path} 保持相同行为。
# ---------------------------------------------------------------------------
@public_router.api_route(
    "/mock/{path:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
)
async def handle_public_mock_request(
    path: str, request: Request, db: Session = Depends(get_db)
):
    """公开 Mock 调用入口（无需登录），仅执行 Mock 匹配与响应返回."""
    return await handle_mock_request(path, request, db)
