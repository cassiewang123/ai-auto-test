"""测试计划 CRUD API（含计划项管理：添加/移除用例、串联执行）."""

from __future__ import annotations

import re
import uuid
from typing import Any, cast

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session
from test_engine.executor import TestCaseExecutor
from test_engine.request_builder import RequestBuilder
from test_engine.variable_extractor import VariableExtractor

from app.config import get_settings
from app.core.exceptions import NotFoundError, ValidationError
from app.database import get_db
from app.models import TestCase, TestPlan, TestPlanItem
from app.models.user import User
from app.schemas.common import DataResponse, PageResponse, ResponseBase
from app.schemas.test_plan import (
    TestPlanCreate,
    TestPlanItemCreate,
    TestPlanItemResponse,
    TestPlanResponse,
    TestPlanUpdate,
)
from app.services.auth_service import get_current_user
from app.services.project_access import (
    ensure_project_assignment,
    ensure_project_role,
    ensure_resource_role,
    scope_project_resources,
)
from app.services.security.data_redaction import redact_sensitive_data
from app.services.security.url_policy import build_url_policy

router = APIRouter()

# 串联执行使用的执行器与变量提取器（模块级单例，便于测试 mock）
_chain_executor = TestCaseExecutor(
    request_builder=RequestBuilder(
        url_policy=build_url_policy(),
        max_response_size=get_settings().URL_MAX_RESPONSE_SIZE,
    )
)
_chain_extractor = VariableExtractor()

# 同时匹配 ${var} 与 {{var}} 两种占位符
_TEMPLATE_VAR_PATTERN = re.compile(r"\$\{\s*(\w+)\s*\}|\{\{\s*(\w+)\s*\}\}")


def _get_plan_or_404(db: Session, plan_id: str) -> TestPlan:
    plan = db.get(TestPlan, plan_id)
    if not plan:
        raise NotFoundError("测试计划", plan_id)
    return plan


def _sort_items(plan: TestPlan) -> TestPlan:
    """按 order 升序排列计划项（就地排序）。"""
    plan.items.sort(key=lambda i: i.order)
    return plan


def _to_plan_response(plan: TestPlan) -> TestPlanResponse:
    _sort_items(plan)
    return cast(
        TestPlanResponse,
        TestPlanResponse.model_validate(plan),
    )


# ---------------------------------------------------------------------------
# 串联执行辅助函数
# ---------------------------------------------------------------------------


def _render_template(obj: Any, context: dict[str, Any]) -> Any:
    """递归替换 obj 中的 ${var} 与 {{var}} 占位符，使用 context 中的值.

    支持字符串、字典、列表的递归替换。未命中变量（或值为 None）保持原样，
    绝不会把 None 渲染成 "None" 字符串。非字符串/字典/列表类型原样返回。
    """
    if isinstance(obj, str):

        def repl(match: re.Match[str]) -> str:
            key = match.group(1) or match.group(2)
            if key in context and context[key] is not None:
                return str(context[key])
            # 未知变量保持原样
            return match.group(0)

        return str(_TEMPLATE_VAR_PATTERN.sub(repl, obj))
    if isinstance(obj, dict):
        return {k: _render_template(v, context) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_render_template(v, context) for v in obj]
    return obj


def _build_chain_request_def(case: TestCase, context: dict[str, Any]):
    """从 TestCase 模型构建已渲染变量的 RequestDefinition."""
    from app.schemas.execution import RequestDefinition
    from app.services.execution.variables import case_timeout

    return RequestDefinition(
        method=case.method,
        url=_render_template(case.url, context),
        headers=_render_template(dict(case.headers or {}), context),
        params=_render_template(dict(case.params or {}), context),
        body=_render_template(case.body, context) if case.body is not None else None,
        graphql_query=case.graphql_query,
        files=list(case.files) if case.files else None,
        extract_rules=list(case.extract_rules or []),
        timeout=case_timeout(case),
    )


def _build_assertions_from_case(case: TestCase) -> list[dict]:
    """从 TestCase 关联的断言规则构建断言列表."""
    assertions: list[dict] = []
    for a in sorted(case.assertions, key=lambda x: x.order):
        assertions.append(
            {
                "assertion_type": a.assertion_type,
                "expression": a.expression,
                "operator": a.operator,
                "expected": a.expected,
                "priority": a.priority,
                "order": a.order,
            }
        )
    return assertions


def _serialize_chain_result(result) -> dict:
    """将 ExecutionResult 序列化为可 JSON 响应的字典."""
    return cast(
        dict[str, Any],
        redact_sensitive_data(
            {
                "test_case_id": result.test_case_id,
                "status": result.status,
                "duration": round(result.duration, 4),
                "request": result.request.model_dump() if result.request else None,
                "response": {
                    "status_code": result.response.status_code,
                    "headers": result.response.headers,
                    "body": result.response.body,
                    "elapsed": round(result.response.elapsed, 4),
                    "text": result.response.text[:5000] if result.response.text else "",
                }
                if result.response
                else None,
                "assertion_results": [r.model_dump() for r in result.assertion_results],
                "extracted_variables": [v.model_dump() for v in result.extracted_variables],
                "error_message": result.error_message,
                "executed_at": result.executed_at.isoformat(),
            }
        ),
    )


@router.get("", response_model=PageResponse[TestPlanResponse])
def list_test_plans(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=500),
    project_id: str | None = Query(None, description="按项目筛选"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """计划列表分页。"""
    query = select(TestPlan)
    count_query = select(func.count()).select_from(TestPlan)
    if project_id is not None:
        ensure_project_role(db, current_user, project_id, "viewer")
    query = scope_project_resources(query, TestPlan, current_user)
    count_query = scope_project_resources(count_query, TestPlan, current_user)
    if project_id is not None:
        query = query.where(TestPlan.project_id == project_id)
        count_query = count_query.where(TestPlan.project_id == project_id)

    total = db.execute(count_query).scalar_one()
    plans = list(
        db.execute(query.order_by(TestPlan.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
        .scalars()
        .all()
    )
    return PageResponse[TestPlanResponse](
        data=[_to_plan_response(plan) for plan in plans],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{plan_id}", response_model=DataResponse[TestPlanResponse])
def get_test_plan(
    plan_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取计划详情（含按 order 排序的用例列表）."""
    plan = _get_plan_or_404(db, plan_id)
    ensure_resource_role(db, current_user, plan, "viewer")
    return DataResponse[TestPlanResponse](data=_to_plan_response(plan))


@router.post("", response_model=DataResponse[TestPlanResponse])
def create_test_plan(
    payload: TestPlanCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """创建计划。"""
    ensure_project_assignment(db, current_user, payload.project_id, "developer")
    plan = TestPlan(
        **payload.model_dump(),
        created_by=current_user.id,
    )
    db.add(plan)
    db.commit()
    db.refresh(plan)
    return DataResponse[TestPlanResponse](data=_to_plan_response(plan))


@router.put("/{plan_id}", response_model=DataResponse[TestPlanResponse])
def update_test_plan(
    plan_id: str,
    payload: TestPlanUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新计划（部分更新）。"""
    plan = _get_plan_or_404(db, plan_id)
    ensure_resource_role(db, current_user, plan, "developer")
    update_data = payload.model_dump(exclude_unset=True)
    if "project_id" in update_data and update_data["project_id"] is None:
        raise ValidationError("测试计划必须归属于项目")
    if "project_id" in update_data and update_data["project_id"] != plan.project_id:
        ensure_resource_role(db, current_user, plan, "admin")
        ensure_project_assignment(db, current_user, update_data["project_id"], "admin")
        target_project_id = update_data["project_id"]
        if any(item.test_case is not None and item.test_case.project_id != target_project_id for item in plan.items):
            raise ValidationError("迁移计划前必须移除其他项目的测试用例")
    for field, value in update_data.items():
        setattr(plan, field, value)
    db.commit()
    db.refresh(plan)
    return DataResponse[TestPlanResponse](data=_to_plan_response(plan))


@router.delete("/{plan_id}", response_model=DataResponse[TestPlanResponse])
def delete_test_plan(
    plan_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除计划（ORM 级联删除计划项，并解绑历史执行结果避免外键报错）。"""
    from app.models.test_result import TestResult

    plan = _get_plan_or_404(db, plan_id)
    ensure_resource_role(db, current_user, plan, "admin")
    data = _to_plan_response(plan)
    db.execute(
        update(TestResult)
        .where(TestResult.test_plan_id == plan_id)
        .values(test_plan_id=None)
    )
    db.delete(plan)
    db.commit()
    return DataResponse[TestPlanResponse](data=data)


# ---------------------------------------------------------------------------
# 计划项管理
# ---------------------------------------------------------------------------
@router.post("/{plan_id}/items", response_model=DataResponse[TestPlanItemResponse])
def add_plan_item(
    plan_id: str,
    payload: TestPlanItemCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """添加用例到计划（带执行顺序）。"""
    plan = _get_plan_or_404(db, plan_id)
    ensure_resource_role(db, current_user, plan, "developer")
    case = db.get(TestCase, payload.test_case_id)
    if not case:
        raise NotFoundError("测试用例", payload.test_case_id)
    ensure_resource_role(db, current_user, case, "developer", owner_field=None)
    if case.project_id != plan.project_id:
        raise ValidationError("测试计划与测试用例必须属于同一项目")
    existing = db.execute(
        select(TestPlanItem).where(
            TestPlanItem.plan_id == plan_id,
            TestPlanItem.test_case_id == payload.test_case_id,
        )
    ).scalars().first()
    if existing:
        raise ValidationError("该用例已在测试计划中")
    item = TestPlanItem(
        plan_id=plan_id,
        test_case_id=payload.test_case_id,
        order=payload.order,
    )
    db.add(item)
    db.commit()
    db.refresh(item)
    return DataResponse[TestPlanItemResponse](data=TestPlanItemResponse.model_validate(item))


@router.delete("/{plan_id}/items/{case_id}", response_model=ResponseBase)
def remove_plan_item(
    plan_id: str,
    case_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """从计划移除用例。"""
    plan = _get_plan_or_404(db, plan_id)
    ensure_resource_role(db, current_user, plan, "developer")
    items = db.execute(
        select(TestPlanItem).where(
            TestPlanItem.plan_id == plan_id,
            TestPlanItem.test_case_id == case_id,
        )
    ).scalars().all()
    if not items:
        raise NotFoundError("计划项", case_id)
    for item in items:
        db.delete(item)
    db.commit()
    return ResponseBase()


# ---------------------------------------------------------------------------
# 串联执行（多接口串联与变量传递）
# ---------------------------------------------------------------------------


_MARKER_SPLIT = re.compile(r"[,\s]+|\bor\b", re.IGNORECASE)


def _parse_marker_filter(marker_filter: str | None) -> list[str]:
    """把 marker_filter 解析成标记列表（逗号/空白/or 分隔，大小写不敏感）."""
    if not marker_filter:
        return []
    return [m.strip().lower() for m in _MARKER_SPLIT.split(marker_filter) if m.strip()]


def _matches_marker_filter(case: TestCase | None, wanted: list[str]) -> bool:
    """用例标记命中筛选中的任一标记即匹配；无筛选时全部匹配."""
    if not wanted:
        return True
    if case is None:
        return False
    markers = {str(m).strip().lower() for m in (case.markers or []) if m}
    return bool(markers & set(wanted))


def _run_one_case(
    case: TestCase,
    item_order: int,
    request_def: Any,
    assertions: list[dict],
    variables: dict[str, Any],
) -> dict[str, Any]:
    """执行单个已准备好的用例，返回序列化结果；调用方负责按需合并 context.

    不依赖数据库会话，可安全地在线程池中调用。命中的提取变量写入返回值的
    ``_extracted``（内部字段，调用方弹出后合并到 context）。
    """
    try:
        result = _chain_executor.execute(
            request_def=request_def,
            assertions=assertions,
            variables=variables,
            test_case_id=case.id,
        )
    except Exception as exc:  # noqa: BLE001 - 捕获执行异常以记录错误
        return {
            "test_case_id": case.id,
            "title": case.title,
            "order": item_order,
            "status": "error",
            "error": f"{type(exc).__name__}: {exc}",
            "extraction_failures": [],
            "_extracted": {},
        }

    extracted: dict[str, Any] = {}
    extraction_failures: list[dict[str, Any]] = []
    for var in result.extracted_variables:
        if getattr(var, "matched", True) and var.value is not None:
            extracted[var.name] = var.value
        else:
            extraction_failures.append(
                {
                    "name": var.name,
                    "error": getattr(var, "error", None) or "未命中任何值",
                }
            )
    status = result.status
    if extraction_failures and status == "passed":
        status = "failed"
    serialized = _serialize_chain_result(result)
    serialized["status"] = status
    serialized["extraction_failures"] = extraction_failures
    serialized["title"] = case.title
    serialized["order"] = item_order
    serialized["_extracted"] = extracted
    return serialized


def _prepare_case(
    case: TestCase, context: dict[str, Any]
) -> tuple[Any, list[dict], dict[str, Any]]:
    return (
        _build_chain_request_def(case, context),
        _build_assertions_from_case(case),
        dict(context),
    )


def _filter_plan_items(plan: TestPlan) -> tuple[list[TestPlanItem], int, list[str]]:
    """按 marker_filter 过滤计划项，返回 (保留项, 被过滤数量, 筛选标记)."""
    wanted = _parse_marker_filter(plan.marker_filter)
    if not wanted:
        return list(plan.items), 0, wanted
    kept = [i for i in plan.items if _matches_marker_filter(i.test_case, wanted)]
    return kept, len(plan.items) - len(kept), wanted


def _authorize_plan_cases(
    db: Session, current_user: User, plan: TestPlan, items: list[TestPlanItem]
) -> None:
    for item in items:
        case = item.test_case
        if case is None:
            continue
        if case.project_id != plan.project_id:
            raise ValidationError("测试计划包含其他项目的测试用例")
        ensure_resource_role(db, current_user, case, "tester", owner_field=None)


def _run_test_plan(
    db: Session,
    plan: TestPlan,
    current_user: User,
    *,
    force_sequential: bool,
) -> dict[str, Any]:
    """执行测试计划：真正 honoring marker_filter 与 execution_mode.

    - ``marker_filter``：只执行带有任一匹配标记的用例，其余计入 ``filtered_out``；
      没有任何匹配时返回 ``status="skipped"`` 与明确提示。
    - ``sequential``（或 ``force_sequential``，即串联执行）：按 order 顺序执行，
      支持变量串联与 ``fail_strategy``。
    - ``parallel`` / ``stress``：用例相互独立、并发执行（线程池），``duration``
      为真实墙钟耗时；该模式不做变量串联。
    """
    import time
    from concurrent.futures import ThreadPoolExecutor

    _sort_items(plan)
    mode = (plan.execution_mode or "sequential").lower()
    parallel = mode in {"parallel", "stress"} and not force_sequential
    run_id = str(uuid.uuid4())
    fail_strategy = plan.fail_strategy or "stop"
    items, filtered_out, wanted = _filter_plan_items(plan)

    base: dict[str, Any] = {
        "run_id": run_id,
        "plan_id": plan.id,
        "execution_mode": "parallel" if parallel else "sequential",
        "configured_mode": mode,
        "marker_filter": plan.marker_filter,
        "filtered_out": filtered_out,
    }

    if not items:
        if wanted:
            message = (
                f"没有用例匹配标记筛选 '{plan.marker_filter}'"
                f"（计划共 {len(plan.items)} 条用例，已全部过滤），未执行任何用例"
            )
        else:
            message = "测试计划中没有用例，未执行"
        return {
            **base,
            "status": "skipped",
            "results": [],
            "context_snapshot": {},
            "total": 0,
            "passed": 0,
            "failed": 0,
            "duration": 0.0,
            "message": message,
        }

    _authorize_plan_cases(db, current_user, plan, items)

    started = time.perf_counter()
    context: dict[str, Any] = {}
    results: list[dict] = []

    if parallel:
        prepared: list[tuple[TestPlanItem, TestCase, Any, list[dict], dict[str, Any]]] = []
        for item in items:
            case = item.test_case
            if case is None:
                results.append(
                    {
                        "test_case_id": item.test_case_id,
                        "title": "(已删除)",
                        "order": item.order,
                        "status": "skipped",
                        "error": "用例不存在",
                        "extraction_failures": [],
                    }
                )
                continue
            request_def, assertions, variables = _prepare_case(case, {})
            prepared.append((item, case, request_def, assertions, variables))

        workers = max(1, min(get_settings().BATCH_EXECUTE_MAX_WORKERS, len(prepared) or 1))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [
                pool.submit(_run_one_case, case, item.order, rd, asr, var)
                for item, case, rd, asr, var in prepared
            ]
            executed = [f.result() for f in futures]
        for row in executed:
            row.pop("_extracted", None)
        results = sorted(results + executed, key=lambda r: r.get("order", 0))
    else:
        for item in items:
            case = item.test_case
            if case is None:
                results.append(
                    {
                        "test_case_id": item.test_case_id,
                        "title": "(已删除)",
                        "order": item.order,
                        "status": "skipped",
                        "error": "用例不存在",
                        "extraction_failures": [],
                    }
                )
                if fail_strategy == "stop":
                    break
                continue
            request_def, assertions, variables = _prepare_case(case, context)
            row = _run_one_case(case, item.order, request_def, assertions, variables)
            context.update(row.pop("_extracted", {}))
            results.append(row)
            if fail_strategy == "stop" and row["status"] != "passed":
                break

    duration = round(time.perf_counter() - started, 4)
    passed = sum(1 for r in results if r["status"] == "passed")
    failed = len(results) - passed
    parts = [f"共执行 {len(results)} 条（通过 {passed}，失败 {failed}）"]
    if filtered_out:
        parts.append(f"按标记筛选 '{plan.marker_filter}' 过滤 {filtered_out} 条")
    parts.append(f"{'并行' if parallel else '顺序'}执行，耗时 {duration}s")
    if mode == "stress" and parallel:
        parts.append("stress 在计划中按并行执行；完整压测请使用性能测试")
    return {
        **base,
        "status": "passed" if failed == 0 else "failed",
        "results": results,
        "context_snapshot": context,
        "total": len(results),
        "passed": passed,
        "failed": failed,
        "duration": duration,
        "message": "；".join(parts),
    }


@router.post("/{plan_id}/execute", response_model=DataResponse[dict])
def execute_plan(
    plan_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """按计划配置执行：honoring execution_mode 与 marker_filter."""
    plan = _get_plan_or_404(db, plan_id)
    ensure_resource_role(db, current_user, plan, "tester")
    outcome = _run_test_plan(db, plan, current_user, force_sequential=False)
    return DataResponse(data=redact_sensitive_data(outcome))


@router.post("/{plan_id}/execute-chain", response_model=DataResponse[dict])
def execute_chain(
    plan_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """串联执行计划中的用例，支持变量传递.

    始终按 order 顺序执行（变量串联依赖顺序），同样会按 marker_filter 过滤用例：
        1. 创建执行上下文 context = {}
        2. 每个用例：渲染 ${var}/{{var}} → 执行 → 仅合并命中的提取变量
        3. fail_strategy="stop" 时遇失败中断
        4. 返回结果 + 完整变量快照 context_snapshot
    """
    plan = _get_plan_or_404(db, plan_id)
    ensure_resource_role(db, current_user, plan, "tester")
    outcome = _run_test_plan(db, plan, current_user, force_sequential=True)
    return DataResponse(data=redact_sensitive_data(outcome))
