"""测试用例 CRUD API（含断言规则级联创建、用例复制、批量操作）."""
from __future__ import annotations

import json
import logging
import uuid as _uuid
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import String, delete, desc, func, literal, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.database import get_db
from app.models import (
    AssertionRule,
    CallHistory,
    InterfaceChangeLog,
    TestCase,
    TestPlanItem,
    TestResult,
    TestRunSummary,
)
from app.models.user import User
from app.schemas.common import DataResponse, PageResponse
from app.schemas.test_case import (
    TestCaseCreate,
    TestCaseResponse,
    TestCaseUpdate,
)
from app.services.auth_service import get_current_user
from app.services.execution.variables import case_timeout, load_case_variables
from app.services.project_access import (
    ensure_project_assignment,
    ensure_project_role,
    ensure_resource_role,
    scope_project_resources,
)
from app.services.security.data_redaction import redact_sensitive_data

router = APIRouter()
logger = logging.getLogger(__name__)


def _get_or_404(db: Session, case_id: str) -> TestCase:
    case = db.get(TestCase, case_id)
    if not case:
        raise NotFoundError("测试用例", case_id)
    return case


def _get_many_or_404(db: Session, case_ids: list[str]) -> list[TestCase]:
    """Load all requested cases in request order and fail on unknown IDs."""
    return [_get_or_404(db, case_id) for case_id in case_ids]


# ---------- 变更历史辅助函数 ----------

# 记录变更日志时需要持久化的字段（与请求定义相关）。
_SNAPSHOT_FIELDS = (
    "title", "description", "group_path", "markers", "method", "url",
    "headers", "params", "body", "graphql_query", "files",
    "extract_rules", "project_id", "environment_id", "is_active", "sort_order",
    "retry_count", "retry_interval", "timeout", "pre_script", "post_script",
    "color_tag",
)

# 保存这些字段说明用户已调整请求定义；仅移动分组、设置颜色不算处理。
_REQUEST_DEFINITION_FIELDS = frozenset({
    "method", "url", "headers", "params", "body", "graphql_query", "files",
    "extract_rules", "pre_script", "post_script", "timeout", "retry_count",
    "retry_interval", "environment_id",
})

_AUTO_RESOLVED_COLOR = "blue"
_FAILED_EXECUTION_STATUSES = frozenset({"failed", "error"})


def _latest_execution_status(db: Session, case_id: str) -> str | None:
    return db.scalar(
        select(CallHistory.status)
        .where(CallHistory.test_case_id == case_id)
        .order_by(desc(CallHistory.executed_at))
        .limit(1)
    )


def _snapshot_case(case: TestCase) -> dict:
    """生成用例的快照字典（用于变更日志）."""
    snap: dict[str, Any] = {"id": case.id}
    for field in _SNAPSHOT_FIELDS:
        value = getattr(case, field, None)
        if isinstance(value, (list, dict)):
            value = json.loads(json.dumps(value, ensure_ascii=False))
        snap[field] = value
    return snap


def _log_change(
    db: Session,
    case_id: str,
    action: str,
    before: dict | None = None,
    after: dict | None = None,
    changed_fields: list | None = None,
) -> None:
    """记录一条接口变更日志（独立提交，不影响主操作）."""
    log = InterfaceChangeLog(
        test_case_id=case_id,
        action=action,
        before=before,
        after=after,
        changed_fields=changed_fields,
    )
    db.add(log)
    db.commit()


# ---------- 列表 & 创建（固定路径，必须在 /{case_id} 之前） ----------

@router.get("", response_model=PageResponse[TestCaseResponse])
def list_test_cases(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=500),
    group_path: str | None = Query(None, description="按分组路径精确筛选"),
    project_id: str | None = Query(None, description="按项目筛选"),
    marker: str | None = Query(None, description="按 marker 精确筛选"),
    url_search: str | None = Query(None, description="按URL模糊搜索"),
    title_search: str | None = Query(None, description="按标题模糊搜索"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """用例列表分页，支持按 group_path、project_id、URL、标题筛选."""
    query = select(TestCase)
    count_query = select(func.count()).select_from(TestCase)
    if project_id is not None:
        ensure_project_role(db, current_user, project_id, "viewer")
    query = scope_project_resources(
        query, TestCase, current_user, owner_field=None
    )
    count_query = scope_project_resources(
        count_query, TestCase, current_user, owner_field=None
    )
    if group_path is not None:
        query = query.where(TestCase.group_path == group_path)
    if project_id is not None:
        query = query.where(TestCase.project_id == project_id)
    if marker:
        escaped_marker = marker.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        query = query.where(
            TestCase.markers.like(
                literal(f'%"{escaped_marker}"%', type_=String()),
                escape="\\",
            )
        )
    if url_search:
        query = query.where(TestCase.url.like(f"%{url_search}%"))
    if title_search:
        query = query.where(TestCase.title.like(f"%{title_search}%"))

    if group_path is not None:
        count_query = count_query.where(TestCase.group_path == group_path)
    if project_id is not None:
        count_query = count_query.where(TestCase.project_id == project_id)
    if marker:
        count_query = count_query.where(
            TestCase.markers.like(
                literal(f'%"{escaped_marker}"%', type_=String()),
                escape="\\",
            )
        )
    if url_search:
        count_query = count_query.where(TestCase.url.like(f"%{url_search}%"))
    if title_search:
        count_query = count_query.where(TestCase.title.like(f"%{title_search}%"))
    total = db.execute(count_query).scalar_one()

    items = (
        db.execute(
            query.order_by(TestCase.sort_order.asc(), TestCase.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return PageResponse[TestCaseResponse](
        data=items, total=total, page=page, page_size=page_size
    )


@router.post("", response_model=DataResponse[TestCaseResponse])
def create_test_case(
    payload: TestCaseCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """创建用例，并级联创建断言规则."""
    ensure_project_assignment(db, current_user, payload.project_id, "developer")
    data = payload.model_dump()
    assertions_data = data.pop("assertions", []) or []
    case = TestCase(**data)
    db.add(case)
    db.flush()
    for a in assertions_data:
        db.add(AssertionRule(test_case_id=case.id, **a))
    db.commit()
    db.refresh(case)
    # 记录创建变更日志
    _log_change(db, case.id, "created", after=_snapshot_case(case))
    return DataResponse[TestCaseResponse](data=case)


# ---------- 批量操作（固定路径，必须在 /{case_id} 之前） ----------

class BatchExecuteRequest(BaseModel):
    case_ids: list[str]
    environment_id: str | None = None


class BatchDeleteRequest(BaseModel):
    case_ids: list[str]


class BatchMoveRequest(BaseModel):
    case_ids: list[str]
    project_id: str | None = None
    # 仅在显式传入时调整分组；兼容此前只移动项目的调用方。
    group_path: str | None = Field(default=None, max_length=256)


class ReorderRequest(BaseModel):
    """重新排序请求：传入有序的 case_id 列表."""
    case_ids: list[str]


@router.post("/reorder", response_model=DataResponse[dict])
def reorder_test_cases(
    req: ReorderRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """批量更新用例排序，按传入的 case_ids 顺序设置 sort_order."""
    cases = _get_many_or_404(db, req.case_ids)
    for case in cases:
        ensure_resource_role(
            db, current_user, case, "developer", owner_field=None
        )
    updated = 0
    for index, case in enumerate(cases):
        case.sort_order = index
        updated += 1
    db.commit()
    return DataResponse(data={"total": len(req.case_ids), "updated": updated})


@router.post("/batch-execute", response_model=DataResponse[dict])
def batch_execute(
    req: BatchExecuteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """批量执行测试用例，返回每个用例的执行结果摘要."""
    from test_engine.executor import TestCaseExecutor
    from test_engine.request_builder import RequestBuilder

    # 延迟导入，避免 history 模块与 test_cases 模块形成循环依赖
    from app.api.v1.history import save_history
    from app.config import get_settings
    from app.services.execution.variables import load_environment_context
    from app.services.security.url_policy import URLPolicy, resolve_allow_private
    from app.services.url_resolver import resolve_request_url

    settings = get_settings()

    def _make_executor(allow_private: bool = False) -> TestCaseExecutor:
        """每个执行线程使用独立的执行器与 HTTP 客户端."""
        return TestCaseExecutor(
            request_builder=RequestBuilder(
                url_policy=URLPolicy(
                    allow_private=resolve_allow_private(
                        allow_private, settings.URL_ALLOW_PRIVATE
                    ),
                    allowed_domains=[
                        d.strip()
                        for d in settings.URL_ALLOWED_DOMAINS.split(",")
                        if d.strip()
                    ],
                    blocked_domains=[
                        d.strip()
                        for d in settings.URL_BLOCKED_DOMAINS.split(",")
                        if d.strip()
                    ],
                ),
                max_response_size=settings.URL_MAX_RESPONSE_SIZE,
            )
        )

    results = []
    passed = 0
    failed = 0
    errored = 0

    cases = _get_many_or_404(db, req.case_ids)
    for case in cases:
        ensure_resource_role(
            db, current_user, case, "tester", owner_field=None
        )

    # 1. 在主线程准备每个用例的请求定义与变量（不跨线程复用 Session）
    prepared = []
    for case in cases:
        variables = load_case_variables(db, case)
        env_vars, env_cookies, base_url, env_allow_private = load_environment_context(
            db, case, req.environment_id
        )
        variables.update(env_vars)
        # 用例自己配置的超时优先；没配（或显式放宽版）时用批量执行的下限，
        # 避免慢接口在批量场景里反而比单条执行更容易被判超时。
        request_def = _build_request_def_from_case(
            case,
            timeout=max(
                case_timeout(case),
                settings.BATCH_EXECUTE_REQUEST_TIMEOUT,
            ),
        )
        if env_cookies:
            from app.api.v1.execution import _build_cookie_header

            request_def.headers = _build_cookie_header(
                env_cookies, request_def.headers
            )
        # 必须传变量：{{baseUrlimg}} 这类占位符的值本身就是完整地址，
        # 不渲染就拼 base_url 会得到 "gateway/http://..." 的双前缀
        request_def.url = resolve_request_url(
            request_def.url, base_url, variables
        )
        prepared.append(
            {
                "case": case,
                "request_def": request_def,
                "variables": variables,
                "assertions": [a.__dict__ for a in case.assertions],
                "allow_private": env_allow_private,
            }
        )

    # 2. 受限并发执行，缩短批量场景的总耗时（避免前端请求超时）
    max_workers = max(1, min(settings.BATCH_EXECUTE_MAX_WORKERS, len(prepared) or 1))

    def _run_prepared(item: dict) -> dict:
        case = item["case"]
        try:
            result = _make_executor(item["allow_private"]).execute(
                request_def=item["request_def"],
                assertions=item["assertions"],
                variables=item["variables"],
                test_case_id=case.id,
            )
            return {"case": case, "result": result, "error": None}
        except Exception as exc:  # noqa: BLE001 - 单条失败不影响整批
            return {"case": case, "result": None, "error": exc}

    if max_workers == 1 or len(prepared) <= 1:
        outcomes = [_run_prepared(item) for item in prepared]
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            outcomes = list(pool.map(_run_prepared, prepared))

    # 3. 汇总结果并写入调用历史（数据库操作回到主线程）
    for outcome in outcomes:
        case = outcome["case"]
        case_id = case.id
        result = outcome["result"]
        if result is None:
            errored += 1
            results.append({
                "case_id": case_id,
                "title": case.title,
                "status": "error",
                "error": str(outcome["error"]),
                "history_id": None,
            })
            continue

        status = result.status
        if status == "passed":
            passed += 1
        elif status == "failed":
            failed += 1
        else:
            errored += 1

        results.append({
            "case_id": case_id,
            "title": case.title,
            "method": case.method,
            # 展示变量渲染后的真实请求 URL
            "url": result.request.url if result.request else case.url,
            "status": status,
            "duration": round(result.duration, 4),
            "status_code": result.response.status_code if result.response else None,
            "error": result.error_message,
        })
        # 批量执行同样写入调用历史，便于在历史记录中排查
        history_id = None
        try:
            history_record = save_history(
                db,
                method=case.method,
                url=result.request.url if result.request else case.url,
                status=status,
                duration=result.duration,
                headers=(
                    redact_sensitive_data(
                        result.request.headers or {},
                        transport_only=True,
                    )
                    if result.request
                    else case.headers
                ),
                params=(
                    result.request.params
                    if result.request and result.request.params
                    else case.params
                ),
                body=case.body,
                status_code=(
                    result.response.status_code if result.response else None
                ),
                response_headers=(
                    result.response.headers if result.response else None
                ),
                response_body=result.response.body if result.response else None,
                response_text=result.response.text if result.response else None,
                assertion_results=[
                    r.model_dump() for r in result.assertion_results
                ],
                error_message=result.error_message,
                has_files=bool(case.files),
                source="batch_execute",
                test_case_id=case.id,
                project_id=case.project_id,
                created_by=current_user.id,
            )
            history_id = getattr(history_record, "id", None)
        except Exception as history_exc:  # noqa: BLE001 - 历史写入失败不应影响批量执行
            logger.warning("批量执行历史写入失败: %s", history_exc)
        results[-1]["history_id"] = history_id

    # 创建批次汇总记录并更新已有 TestResult 的 run_id
    run_id = str(_uuid.uuid4())
    project_ids = {case.project_id for case in cases}
    summary_project_id = (
        next(iter(project_ids)) if len(project_ids) == 1 else None
    )
    summary = TestRunSummary(
        run_id=run_id,
        source="batch_execute",
        project_id=summary_project_id,
        created_by=current_user.id,
        total=len(req.case_ids),
        passed=passed,
        failed=failed,
        error=errored,
        skipped=0,
        duration=sum(r.get("duration", 0) for r in results),
        summary={"results": results},
    )
    db.add(summary)
    # 同时更新 TestResult 记录的 run_id（如果之前有创建的话）
    db.commit()

    return DataResponse(data={
        "run_id": run_id,
        "total": len(req.case_ids),
        "passed": passed,
        "failed": failed,
        "error": errored,
        "results": results,
    })


def _delete_case_dependents(db: Session, case_ids: list[str]) -> None:
    """删除用例前清理没有数据库级联的子表记录.

    ``test_results.test_case_id`` 外键未声明 ON DELETE CASCADE，而 SQLite 连接
    会开启 ``PRAGMA foreign_keys=ON``，导致删除有执行历史的用例时抛
    IntegrityError（接口返回 500）。这里显式删除这些记录，使删除行为在所有
    数据库上一致。
    """
    if not case_ids:
        return
    db.execute(
        delete(TestResult).where(TestResult.test_case_id.in_(case_ids))
    )
    db.execute(
        delete(TestPlanItem).where(TestPlanItem.test_case_id.in_(case_ids))
    )


@router.post("/batch-delete", response_model=DataResponse[dict])
def batch_delete(
    req: BatchDeleteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """批量删除测试用例."""
    cases = _get_many_or_404(db, req.case_ids)
    for case in cases:
        ensure_resource_role(
            db, current_user, case, "admin", owner_field=None
        )
    case_ids = [case.id for case in cases]
    _delete_case_dependents(db, case_ids)
    for case in cases:
        db.delete(case)
    db.commit()
    return DataResponse(data={
        "total": len(req.case_ids),
        "deleted": len(cases),
        "not_found": 0,
    })


@router.post("/batch-move", response_model=DataResponse[dict])
def batch_move(
    req: BatchMoveRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """批量移动用例到指定项目，并可选移动到该项目下的分组."""
    cases = _get_many_or_404(db, req.case_ids)
    for case in cases:
        ensure_resource_role(
            db, current_user, case, "admin", owner_field=None
        )
    ensure_project_assignment(db, current_user, req.project_id, "admin")

    has_group_path = "group_path" in req.model_fields_set
    target_group = (
        "/".join(
            part.strip()
            for part in (req.group_path or "").split("/")
            if part.strip()
        )
        or None
    )

    for case in cases:
        case.project_id = req.project_id
        if has_group_path:
            case.group_path = target_group
    db.commit()
    return DataResponse(data={
        "total": len(req.case_ids),
        "moved": len(cases),
        "not_found": 0,
        "project_id": req.project_id,
        "group_path": target_group if has_group_path else None,
    })


# ---------- 单个用例操作（含路径参数 /{case_id}） ----------

@router.get("/{case_id}", response_model=DataResponse[TestCaseResponse])
def get_test_case(
    case_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取单个用例（含断言规则）."""
    case = _get_or_404(db, case_id)
    ensure_resource_role(db, current_user, case, "viewer", owner_field=None)
    return DataResponse[TestCaseResponse](data=case)


@router.put("/{case_id}", response_model=DataResponse[TestCaseResponse])
def update_test_case(
    case_id: str,
    payload: TestCaseUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新用例（部分更新，可整体替换断言规则）."""
    case = _get_or_404(db, case_id)
    ensure_resource_role(db, current_user, case, "developer", owner_field=None)
    before_snapshot = _snapshot_case(case)
    update_data = payload.model_dump(exclude_unset=True)
    assertions_data = update_data.pop("assertions", None)
    if "project_id" in update_data and update_data["project_id"] != case.project_id:
        ensure_resource_role(db, current_user, case, "admin", owner_field=None)
        ensure_project_assignment(
            db, current_user, update_data["project_id"], "admin"
        )
    if "color_tag" in update_data and update_data["color_tag"] == "":
        update_data["color_tag"] = None
    for field, value in update_data.items():
        setattr(case, field, value)
    if assertions_data is not None:
        # 整体替换：先清空旧规则，再按提交顺序写入
        for existing in list(case.assertions):
            db.delete(existing)
        db.flush()
        for index, assertion in enumerate(assertions_data):
            payload_dict = dict(assertion)
            payload_dict.setdefault("order", index)
            db.add(AssertionRule(test_case_id=case.id, **payload_dict))
        db.flush()
    color_auto_resolved = False
    request_definition_changed = bool(
        _REQUEST_DEFINITION_FIELDS.intersection(update_data)
    ) or assertions_data is not None
    if (
        request_definition_changed
        and "color_tag" not in update_data
        and case.color_tag is None
        and _latest_execution_status(db, case_id) in _FAILED_EXECUTION_STATUSES
    ):
        # 修改已失败的请求代表用户已处理，等待下次执行验证。颜色落库，
        # 避免强刷后又从旧失败历史回显失败；blue 不是“通过”，也不会冒充执行结果。
        case.color_tag = _AUTO_RESOLVED_COLOR
        color_auto_resolved = True
    db.commit()
    db.refresh(case)
    # 记录更新变更日志
    _log_change(
        db,
        case_id,
        "updated",
        before=before_snapshot,
        after=_snapshot_case(case),
        changed_fields=list(update_data.keys())
        + (["assertions"] if assertions_data is not None else [])
        + (["color_tag"] if color_auto_resolved else []),
    )
    return DataResponse[TestCaseResponse](data=case)


@router.delete("/{case_id}", response_model=DataResponse[TestCaseResponse])
def delete_test_case(
    case_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除用例（ORM 级联删除断言规则）."""
    case = _get_or_404(db, case_id)
    ensure_resource_role(db, current_user, case, "admin", owner_field=None)
    data = TestCaseResponse.model_validate(case)
    before_snapshot = _snapshot_case(case)
    # 先记录删除日志（此时用例仍存在，FK 引用有效）
    db.add(
        InterfaceChangeLog(
            test_case_id=case_id,
            action="deleted",
            before=before_snapshot,
            after=None,
        )
    )
    _delete_case_dependents(db, [case_id])
    db.delete(case)
    db.commit()
    return DataResponse[TestCaseResponse](data=data)


@router.post("/{case_id}/copy", response_model=DataResponse[TestCaseResponse])
def copy_test_case(
    case_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """复制用例：复制请求定义、标记、提取规则与断言规则，标题追加 (副本)。"""
    src = _get_or_404(db, case_id)
    ensure_resource_role(db, current_user, src, "developer", owner_field=None)
    new_case = TestCase(
        title=f"{src.title} (副本)",
        description=src.description,
        group_path=src.group_path,
        markers=list(src.markers or []),
        method=src.method,
        url=src.url,
        headers=dict(src.headers or {}),
        params=dict(src.params or {}),
        body=src.body,
        graphql_query=src.graphql_query,
        files=list(src.files) if src.files else None,
        extract_rules=list(src.extract_rules or []),
        environment_id=src.environment_id,
        project_id=src.project_id,
        retry_count=src.retry_count,
        retry_interval=src.retry_interval,
        timeout=src.timeout,
        pre_script=src.pre_script,
        post_script=src.post_script,
    )
    db.add(new_case)
    db.flush()
    for a in src.assertions:
        db.add(
            AssertionRule(
                test_case_id=new_case.id,
                assertion_type=a.assertion_type,
                expression=a.expression,
                operator=a.operator,
                expected=a.expected,
                priority=a.priority,
                order=a.order,
            )
        )
    db.commit()
    db.refresh(new_case)
    return DataResponse[TestCaseResponse](data=new_case)


@router.get("/{case_id}/doc")
def download_case_doc(
    case_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """下载接口文档（Markdown 格式）."""
    case = _get_or_404(db, case_id)
    ensure_resource_role(db, current_user, case, "viewer", owner_field=None)
    # 生成 Markdown 文档
    md = f"""# {case.title}

## 接口信息
- **请求方法**: {case.method}
- **请求 URL**: `{case.url}`
- **分组**: {case.group_path or '无'}
- **描述**: {case.description or '无'}

## 请求头
```json
{json.dumps(case.headers or {}, indent=2, ensure_ascii=False)}
```

## 请求参数
```json
{json.dumps(case.params or {}, indent=2, ensure_ascii=False)}
```

## 请求体
```json
{json.dumps(case.body or {}, indent=2, ensure_ascii=False) if case.body else '无'}
```

## 断言规则
"""
    for a in case.assertions:
        md += f"- {a.assertion_type}"
        if a.expression:
            md += f" ({a.expression})"
        md += f" {a.operator} {a.expected}\n"

    return Response(
        content=md.encode("utf-8"),
        media_type="text/markdown",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(case.title)}.md"},
    )


# ---------- 辅助函数 ----------

def _build_request_def_from_case(case: TestCase, timeout: float | None = None):
    """从 TestCase 模型构建 RequestDefinition.

    ``timeout`` 为 None 时使用用例自己配置的超时（默认 300s）；显式传入时
    覆盖用例配置，供批量执行等需要额外放宽的场景使用。
    """
    from app.schemas.execution import RequestDefinition  # noqa: E402
    from app.services.execution.variables import case_timeout  # noqa: E402

    return RequestDefinition(
        method=case.method,
        url=case.url,
        headers=dict(case.headers or {}),
        params=dict(case.params or {}),
        body=case.body,
        graphql_query=case.graphql_query,
        files=list(case.files) if case.files else None,
        extract_rules=list(case.extract_rules or []),
        timeout=timeout if timeout is not None else case_timeout(case),
    )
