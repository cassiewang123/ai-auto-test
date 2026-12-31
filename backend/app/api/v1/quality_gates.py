"""质量门禁 API：CRUD、评估、历史结果查询.

本平台门禁为质量评估 / 报表，仅记录评估结果，不阻断任务执行。

端点：
    GET    /quality-gates              — 列表
    POST   /quality-gates              — 创建
    PUT    /quality-gates/{id}         — 更新
    DELETE /quality-gates/{id}         — 删除
    POST   /quality-gates/{id}/evaluate — 评估门禁
    GET    /quality-gates/{id}/results — 查询历史结果
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.database import get_db
from app.models.auto_test import AutoTestRun
from app.models.execution_job import ExecutionJob
from app.models.performance_result import PerformanceResult
from app.models.performance_test import PerformanceTest
from app.models.quality_gate import QualityGate, QualityGateResult
from app.models.test_run_summary import TestRunSummary
from app.models.user import User
from app.schemas.common import DataResponse, PageResponse
from app.schemas.quality_gate import (
    QualityGateCreate,
    QualityGateEvaluateRequest,
    QualityGateResponse,
    QualityGateResultResponse,
    QualityGateUpdate,
)
from app.services.auth_service import get_current_user
from app.services.project_access import (
    ensure_project_assignment,
    ensure_project_role,
    ensure_resource_role,
    scope_project_resources,
)
from app.services.execution.job_reporting import RESULT_METRICS_CONFIG_KEY
from app.services.quality_gate_service import (
    derive_gate_metrics,
    evaluate_gate_rules,
    normalize_gate_mode,
    parse_gate_json,
    serialize_gate_json,
)

router = APIRouter()

# 质量评估记录级别；不提供 block（本平台不阻断执行）
_VALID_MODES = {"warn", "log"}


def _to_gate_response(gate: QualityGate) -> QualityGateResponse:
    """将 QualityGate ORM 对象转为响应."""
    return QualityGateResponse(
        id=gate.id,
        name=gate.name,
        project_id=gate.project_id,
        rules=parse_gate_json(gate.rules, None),
        mode=normalize_gate_mode(gate.mode),
        is_active=gate.is_active,
        created_at=gate.created_at,
        updated_at=gate.updated_at,
    )


def _to_result_response(result: QualityGateResult) -> QualityGateResultResponse:
    """将 QualityGateResult ORM 对象转为响应."""
    return QualityGateResultResponse(
        id=result.id,
        gate_id=result.gate_id,
        project_id=result.project_id,
        run_id=result.run_id,
        passed=result.passed,
        results=parse_gate_json(result.results, None),
        triggered_by=result.triggered_by,
        created_at=result.created_at,
    )


@router.get("", response_model=PageResponse[QualityGateResponse])
def list_quality_gates(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    project_id: str | None = Query(None, description="按项目筛选"),
    is_active: bool | None = Query(None, description="按启用状态筛选"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """质量门禁列表分页."""
    query = select(QualityGate)
    count_query = select(func.count()).select_from(QualityGate)
    if project_id:
        ensure_project_role(db, current_user, project_id, "viewer")
    query = scope_project_resources(
        query, QualityGate, current_user, owner_field=None
    )
    count_query = scope_project_resources(
        count_query, QualityGate, current_user, owner_field=None
    )
    if project_id:
        query = query.where(QualityGate.project_id == project_id)
    if is_active is not None:
        query = query.where(QualityGate.is_active == is_active)

    if project_id:
        count_query = count_query.where(QualityGate.project_id == project_id)
    if is_active is not None:
        count_query = count_query.where(QualityGate.is_active == is_active)
    total = db.execute(count_query).scalar_one()

    items = (
        db.execute(
            query.order_by(QualityGate.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return PageResponse[QualityGateResponse](
        data=[_to_gate_response(g) for g in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("", response_model=DataResponse[QualityGateResponse])
def create_quality_gate(
    payload: QualityGateCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """创建质量门禁."""
    ensure_project_assignment(db, current_user, payload.project_id, "developer")
    if payload.mode and payload.mode not in _VALID_MODES:
        raise ValidationError(
            f"非法门禁模式，可选: {','.join(sorted(_VALID_MODES))}"
        )
    gate = QualityGate(
        name=payload.name,
        project_id=payload.project_id,
        rules=serialize_gate_json(payload.rules),
        mode=payload.mode or "log",
        is_active=payload.is_active if payload.is_active is not None else True,
    )
    db.add(gate)
    db.commit()
    db.refresh(gate)
    return DataResponse[QualityGateResponse](data=_to_gate_response(gate))


@router.put("/{gate_id}", response_model=DataResponse[QualityGateResponse])
def update_quality_gate(
    gate_id: str,
    payload: QualityGateUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新质量门禁（部分更新）."""
    gate = db.get(QualityGate, gate_id)
    if not gate:
        raise NotFoundError("质量门禁", gate_id)
    ensure_resource_role(
        db, current_user, gate, "developer", owner_field=None
    )
    update_data = payload.model_dump(exclude_unset=True)
    if "mode" in update_data or "is_active" in update_data:
        ensure_resource_role(
            db, current_user, gate, "admin", owner_field=None
        )
    if "project_id" in update_data and update_data["project_id"] != gate.project_id:
        ensure_resource_role(
            db, current_user, gate, "admin", owner_field=None
        )
        ensure_project_assignment(
            db, current_user, update_data["project_id"], "admin"
        )
    if (
        "mode" in update_data
        and update_data["mode"] is not None
        and update_data["mode"] not in _VALID_MODES
    ):
        raise ValidationError(
            f"非法门禁模式，可选: {','.join(sorted(_VALID_MODES))}"
        )
    if "rules" in update_data:
        gate.rules = serialize_gate_json(update_data.pop("rules"))
    for field, value in update_data.items():
        setattr(gate, field, value)
    db.commit()
    db.refresh(gate)
    return DataResponse[QualityGateResponse](data=_to_gate_response(gate))


@router.delete("/{gate_id}", response_model=DataResponse[QualityGateResponse])
def delete_quality_gate(
    gate_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除质量门禁."""
    gate = db.get(QualityGate, gate_id)
    if not gate:
        raise NotFoundError("质量门禁", gate_id)
    ensure_resource_role(db, current_user, gate, "admin", owner_field=None)
    resp = _to_gate_response(gate)
    db.query(QualityGateResult).filter(
        QualityGateResult.gate_id == gate_id
    ).delete(synchronize_session=False)
    db.delete(gate)
    db.commit()
    return DataResponse[QualityGateResponse](data=resp)


def _check_run_scope(
    db: Session,
    current_user: User,
    resource: Any,
    gate: QualityGate,
    run_id: str,
    *,
    owner_field: str | None,
) -> None:
    """运行记录必须当前用户可读，且与门禁同项目."""
    ensure_resource_role(db, current_user, resource, "viewer", owner_field=owner_field)
    resource_project = getattr(resource, "project_id", None)
    if gate.project_id and resource_project != gate.project_id:
        raise ValidationError(f"运行记录 {run_id} 不属于该质量门禁所在项目")


def _resolve_verified_run_metrics(
    db: Session,
    run_id: str,
    gate: QualityGate,
    current_user: User,
) -> tuple[dict[str, Any], str]:
    """校验 run_id 真实存在且有权访问，并从真实运行记录聚合门禁指标.

    返回 (指标, 来源类型)。不存在 -> 404；无权限 -> 403；项目不一致/尚无指标 -> 422。
    """
    summary = db.execute(
        select(TestRunSummary).where(TestRunSummary.run_id == run_id)
    ).scalars().first()
    if summary is not None:
        _check_run_scope(db, current_user, summary, gate, run_id, owner_field="created_by")
        return (
            derive_gate_metrics(
                {
                    "total": summary.total,
                    "passed": summary.passed,
                    "failed": summary.failed,
                    "error": summary.error,
                    "skipped": summary.skipped,
                    "duration": summary.duration,
                }
            ),
            "test_run_summary",
        )

    job = db.get(ExecutionJob, run_id)
    if job is not None:
        _check_run_scope(db, current_user, job, gate, run_id, owner_field="created_by")
        raw = (job.config or {}).get(RESULT_METRICS_CONFIG_KEY)
        if not isinstance(raw, dict) or not raw:
            raise ValidationError(f"任务 {run_id} 尚未产生结果指标（状态: {job.status}）")
        return derive_gate_metrics(raw), "execution_job"

    auto_run = db.get(AutoTestRun, run_id)
    if auto_run is not None:
        _check_run_scope(db, current_user, auto_run, gate, run_id, owner_field="created_by")
        if not isinstance(auto_run.summary, dict) or not auto_run.summary:
            raise ValidationError(f"自动造数运行 {run_id} 尚未产生结果汇总")
        return derive_gate_metrics(auto_run.summary), "auto_test_run"

    perf = db.execute(
        select(PerformanceResult).where(PerformanceResult.run_id == run_id)
    ).scalars().first()
    if perf is not None:
        perf_test = db.get(PerformanceTest, perf.test_id)
        if perf_test is None:
            raise NotFoundError("运行记录", run_id)
        _check_run_scope(db, current_user, perf_test, gate, run_id, owner_field="created_by")
        metrics = derive_gate_metrics(
            {
                "total": perf.total_requests,
                "passed": perf.success_requests,
                "failed": perf.fail_requests,
                "error": 0,
                "avg_response_time": perf.avg_response_time,
                "p95": perf.p95,
                "p99": perf.p99,
                "rps": perf.rps,
                "duration": perf.duration,
                "sla_passed": perf.sla_status == "passed",
            }
        )
        return metrics, "performance_result"

    raise NotFoundError("运行记录", run_id)


@router.post("/{gate_id}/evaluate", response_model=DataResponse[QualityGateResultResponse])
def evaluate_quality_gate(
    gate_id: str,
    payload: QualityGateEvaluateRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """评估质量门禁.

    - 默认：必须提供真实 ``run_id``，指标由服务端从运行记录聚合，客户端自报的
      ``metrics`` 会被忽略；结果落库。
    - ``dry_run=true``：使用请求中的 ``metrics`` 做模拟评估，不落库、不得携带 ``run_id``。
    """
    gate = db.get(QualityGate, gate_id)
    if not gate:
        raise NotFoundError("质量门禁", gate_id)
    ensure_resource_role(db, current_user, gate, "tester", owner_field=None)
    if not gate.is_active:
        raise ValidationError("质量门禁已停用，无法评估")
    if payload.project_id and payload.project_id != gate.project_id:
        raise ValidationError("Evaluation project must match the quality gate project")

    rules = parse_gate_json(gate.rules, None)

    if payload.dry_run:
        if payload.run_id:
            raise ValidationError("dry_run 模拟评估不能携带 run_id")
        passed, rule_results = evaluate_gate_rules(rules, payload.metrics)
        return DataResponse[QualityGateResultResponse](
            data=QualityGateResultResponse(
                id="dry-run",
                gate_id=gate.id,
                project_id=gate.project_id,
                run_id=None,
                passed=passed,
                results=rule_results,
                triggered_by=current_user.id,
                created_at=None,
                dry_run=True,
                persisted=False,
                metrics_source="client_dry_run",
                metrics=payload.metrics,
            )
        )

    if not payload.run_id:
        raise ValidationError(
            "评估质量门禁必须提供真实 run_id；如需模拟评估请显式设置 dry_run=true"
        )
    metrics, source = _resolve_verified_run_metrics(db, payload.run_id, gate, current_user)
    passed, rule_results = evaluate_gate_rules(rules, metrics)

    result = QualityGateResult(
        gate_id=gate.id,
        project_id=gate.project_id,
        run_id=payload.run_id,
        passed=passed,
        results=serialize_gate_json(rule_results),
        triggered_by=current_user.id,
    )
    db.add(result)
    db.commit()
    db.refresh(result)
    response = _to_result_response(result)
    response.metrics_source = source
    response.metrics = metrics
    return DataResponse[QualityGateResultResponse](data=response)


@router.get("/{gate_id}/results", response_model=PageResponse[QualityGateResultResponse])
def list_quality_gate_results(
    gate_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    passed: bool | None = Query(None, description="按是否通过筛选"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """查询质量门禁的历史评估结果."""
    gate = db.get(QualityGate, gate_id)
    if not gate:
        raise NotFoundError("质量门禁", gate_id)
    ensure_resource_role(db, current_user, gate, "viewer", owner_field=None)

    query = select(QualityGateResult).where(QualityGateResult.gate_id == gate_id)
    count_query = (
        select(func.count())
        .select_from(QualityGateResult)
        .where(QualityGateResult.gate_id == gate_id)
    )
    if passed is not None:
        query = query.where(QualityGateResult.passed == passed)
        count_query = count_query.where(QualityGateResult.passed == passed)

    total = db.execute(count_query).scalar_one()
    items = (
        db.execute(
            query.order_by(QualityGateResult.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return PageResponse[QualityGateResultResponse](
        data=[_to_result_response(r) for r in items],
        total=total,
        page=page,
        page_size=page_size,
    )
