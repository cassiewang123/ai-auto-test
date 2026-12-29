"""历史调用记录 API：记录快速测试与用例执行的全部调用历史.

端点：
    GET /api/v1/history              — 分页查询历史记录（支持按状态/方法/URL 筛选）
    GET /api/v1/history/{record_id}  — 获取单条历史记录详情
    DELETE /api/v1/history/{record_id} — 删除单条历史记录
    DELETE /api/v1/history            — 清空全部历史记录
    GET /api/v1/history/stats         — 统计信息（总数、通过率、平均耗时）
"""

from __future__ import annotations

from typing import Any, cast

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.database import get_db
from app.models.call_history import CallHistory
from app.models.execution_job import ExecutionJob
from app.models.job_artifact import JobArtifact
from app.models.test_case import TestCase
from app.models.user import User
from app.schemas.common import DataResponse, PageResponse
from app.services.auth_service import get_current_user
from app.services.execution.job_reporting import (
    normalize_job_run,
    scoped_execution_jobs,
    sort_created_at,
)
from app.services.project_access import (
    ensure_project_role,
    ensure_resource_role,
    scope_project_resources,
)
from app.services.security.data_redaction import redact_sensitive_data

router = APIRouter()


def _serialize(record: CallHistory) -> dict[str, Any]:
    """序列化历史记录."""
    return cast(
        dict[str, Any],
        redact_sensitive_data(
            {
                "id": record.id,
                "record_kind": "call_history",
                "deletable": True,
                "method": record.method,
                "url": record.url,
                "status_code": record.status_code,
                "status": record.status,
                "duration": record.duration,
                "has_files": record.has_files,
                "source": record.source,
                "test_case_id": record.test_case_id,
                "project_id": record.project_id,
                "created_by": record.created_by,
                "error_message": record.error_message,
                "executed_at": (record.executed_at.isoformat() if record.executed_at else None),
                # 详情字段
                "headers": record.headers,
                "params": record.params,
                "body": record.body,
                "response_headers": record.response_headers,
                "response_body": record.response_body,
                "response_text": record.response_text,
                "assertion_results": record.assertion_results,
                "pre_request_results": record.pre_request_results,
            }
        ),
    )


def _serialize_job(
    job: ExecutionJob,
    run: dict[str, Any],
    *,
    has_files: bool = False,
) -> dict[str, Any]:
    """将统一执行任务转换为历史记录响应结构."""
    created_at = run.get("created_at")
    response_body = {
        "summary": run.get("summary"),
        "metrics": run.get("metrics"),
    }
    if "results" in run:
        response_body["results"] = run["results"]

    return cast(
        dict[str, Any],
        redact_sensitive_data(
            {
                "id": job.id,
                "record_kind": "execution_job",
                "deletable": False,
                "method": run.get("method") or job.job_type.upper(),
                "url": run.get("url") or f"job://{job.id}",
                "status_code": run.get("status_code"),
                "status": run.get("status"),
                "duration": float(run.get("duration") or 0.0),
                "has_files": has_files,
                "source": job.job_type,
                "test_case_id": job.resource_id,
                "project_id": job.project_id,
                "created_by": job.created_by,
                "error_message": run.get("error_message"),
                "executed_at": created_at.isoformat() if created_at else None,
                "headers": run.get("headers"),
                "params": run.get("params"),
                "body": run.get("body"),
                "response_headers": None,
                "response_body": response_body,
                "response_text": run.get("summary"),
                "assertion_results": [],
                "pre_request_results": [],
                "title": run.get("title"),
            }
        ),
    )


def _collect_history_items(
    db: Session,
    current_user: User,
    *,
    status: str | None = None,
    method: str | None = None,
    url: str | None = None,
    project_id: str | None = None,
    source: str | None = None,
    test_case_id: str | None = None,
) -> list[dict[str, Any]]:
    """聚合当前用户可见的调用历史和终态执行任务.

    ``test_case_id`` 用于查看单条接口用例的执行历史（接口管理页的「执行历史」）。
    """
    call_stmt = scope_project_resources(
        select(CallHistory),
        CallHistory,
        current_user,
    )
    if status:
        call_stmt = call_stmt.where(CallHistory.status == status)
    if method:
        call_stmt = call_stmt.where(CallHistory.method == method.upper())
    if url:
        call_stmt = call_stmt.where(CallHistory.url.ilike(f"%{url}%"))
    if project_id is not None:
        call_stmt = call_stmt.where(CallHistory.project_id == project_id)
    if source:
        call_stmt = call_stmt.where(CallHistory.source == source)
    if test_case_id:
        call_stmt = call_stmt.where(CallHistory.test_case_id == test_case_id)

    sortable_items = [
        {
            "created_at": record.executed_at,
            "data": _serialize(record),
        }
        for record in db.execute(call_stmt).scalars().all()
    ]

    job_stmt = scoped_execution_jobs(
        current_user,
        project_id=project_id,
    )
    normalized_method = method.upper() if method else None
    normalized_url = url.casefold() if url else None
    jobs = list(db.execute(job_stmt).scalars().all())
    artifact_job_ids = (
        set(
            db.execute(
                select(JobArtifact.job_id)
                .where(JobArtifact.job_id.in_([job.id for job in jobs]))
                .distinct()
            ).scalars()
        )
        if jobs
        else set()
    )
    for job in jobs:
        # 按用例筛选时，执行任务也要匹配——否则会把无关任务的记录混进来
        if test_case_id and job.resource_id != test_case_id:
            continue
        run = normalize_job_run(db, job)
        if status and run.get("status") != status:
            continue
        if source and job.job_type != source:
            continue
        if normalized_method and str(run.get("method") or "").upper() != normalized_method:
            continue
        if normalized_url and normalized_url not in str(run.get("url") or "").casefold():
            continue
        sortable_items.append(
            {
                "created_at": run.get("created_at"),
                "data": _serialize_job(
                    job,
                    run,
                    has_files=job.id in artifact_job_ids,
                ),
            }
        )

    sortable_items.sort(key=sort_created_at, reverse=True)
    return sortable_items


def save_history(
    db: Session,
    *,
    method: str,
    url: str,
    status: str,
    duration: float,
    headers: dict | None = None,
    params: dict | None = None,
    body: dict | None = None,
    status_code: int | None = None,
    response_headers: dict | None = None,
    response_body: Any | None = None,
    response_text: str | None = None,
    assertion_results: list | None = None,
    error_message: str | None = None,
    pre_request_results: list | None = None,
    has_files: bool = False,
    source: str = "quick_test",
    test_case_id: str | None = None,
    project_id: str | None = None,
    created_by: str | None = None,
) -> CallHistory:
    """保存一条历史调用记录（供 execution API 调用）."""
    safe_data = redact_sensitive_data(
        {
            "headers": headers,
            "params": params,
            "body": body,
            "response_headers": response_headers,
            "response_body": response_body,
            "response_text": response_text[:5000] if response_text else None,
            "assertion_results": assertion_results,
            "error_message": error_message,
            "pre_request_results": pre_request_results,
        }
    )
    record = CallHistory(
        method=method,
        url=url,
        status=status,
        duration=round(duration, 4),
        headers=safe_data["headers"],
        params=safe_data["params"],
        body=safe_data["body"],
        status_code=status_code,
        response_headers=safe_data["response_headers"],
        response_body=safe_data["response_body"],
        response_text=safe_data["response_text"],
        assertion_results=safe_data["assertion_results"],
        error_message=safe_data["error_message"],
        pre_request_results=safe_data["pre_request_results"],
        has_files=has_files,
        source=source,
        test_case_id=test_case_id,
        project_id=project_id,
        created_by=created_by,
    )
    db.add(record)
    if test_case_id:
        case = db.get(TestCase, test_case_id)
        # “已处理”只持续到下次执行；新结果产生后恢复自动状态判定。
        if case is not None and case.color_tag == "blue":
            case.color_tag = None
    db.commit()
    db.refresh(record)
    return record


@router.get("", response_model=PageResponse[dict])
def list_history(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = Query(None),
    method: str | None = Query(None),
    url: str | None = Query(None),
    project_id: str | None = Query(None),
    source: str | None = Query(None),
    test_case_id: str | None = Query(
        None, description="只看某个接口用例的执行历史"
    ),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """分页查询历史调用记录."""
    if project_id is not None:
        ensure_project_role(db, current_user, project_id, "viewer")

    items = _collect_history_items(
        db,
        current_user,
        status=status,
        method=method,
        url=url,
        project_id=project_id,
        source=source,
        test_case_id=test_case_id,
    )
    total = len(items)
    start = (page - 1) * page_size
    records = items[start : start + page_size]

    return PageResponse(
        data=[item["data"] for item in records],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/stats", response_model=DataResponse[dict])
def get_stats(
    project_id: str | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """统计信息：总数、各状态数、平均耗时."""
    if project_id is not None:
        ensure_project_role(db, current_user, project_id, "viewer")

    records = [
        item["data"]
        for item in _collect_history_items(
            db,
            current_user,
            project_id=project_id,
        )
    ]
    total = len(records)
    passed = sum(record.get("status") == "passed" for record in records)
    failed = sum(record.get("status") == "failed" for record in records)
    errored = sum(record.get("status") == "error" for record in records)
    skipped = sum(record.get("status") == "skipped" for record in records)
    avg_duration = (
        sum(float(record.get("duration") or 0.0) for record in records) / total
        if total
        else 0.0
    )

    return DataResponse(
        data={
            "total": total,
            "passed": passed,
            "failed": failed,
            "error": errored,
            "skipped": skipped,
            "pass_rate": round(passed / total * 100, 1) if total else 0,
            "avg_duration": round(float(avg_duration), 4),
        }
    )


@router.get("/recent-summary", response_model=DataResponse[list[dict]])
def recent_history_summary(
    limit: int = Query(100, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    project_id: str | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """每条用例最近一次执行的精简摘要（只含状态与时间）.

    为什么单独开接口：接口列表页只需要「这条用例最近跑没跑过、结果如何」，
    但 /history 会返回完整的请求体、响应体与响应文本——实测 100 条记录
    的响应体高达 16.86MB。浏览器下载并保活这些数据，多开几个标签页就会
    撞上前端 30 秒超时。

    性能要点：不能复用 _collect_history_items——它会把每条记录（含大字段）
    全部取出再序列化，即使最后只留 200 条摘要也要花 6 秒以上。这里直接在
    SQL 层按用例分组取最新一条，只查 5 个轻量列。
    """
    if project_id is not None:
        ensure_project_role(db, current_user, project_id, "viewer")

    # 每个用例的最新一条：按 test_case_id 分组取 executed_at 最大者
    latest_subq = scope_project_resources(
        select(
            CallHistory.test_case_id.label("case_id"),
            func.max(CallHistory.executed_at).label("latest_at"),
        )
        .where(CallHistory.test_case_id.is_not(None))
        .group_by(CallHistory.test_case_id),
        CallHistory,
        current_user,
    )
    if project_id is not None:
        latest_subq = latest_subq.where(CallHistory.project_id == project_id)
    # 先按「每条用例一行」分组结果分页，再回连 CallHistory：
    # 保证 limit/offset 以用例为单位且翻页稳定（同一 executed_at 用 case_id 兜底排序），
    # 避免直接对 join 结果分页时同时间戳用例跨页重复或漏取。
    grouped = latest_subq.subquery()
    latest = (
        select(grouped)
        .order_by(grouped.c.latest_at.desc(), grouped.c.case_id.asc())
        .offset(offset)
        .limit(limit)
        .subquery()
    )

    stmt = (
        select(
            CallHistory.test_case_id,
            CallHistory.status,
            CallHistory.duration,
            CallHistory.status_code,
            CallHistory.executed_at,
        )
        .join(
            latest,
            and_(
                CallHistory.test_case_id == latest.c.case_id,
                CallHistory.executed_at == latest.c.latest_at,
            ),
        )
        # 只查轻量列，绝不 SELECT *（大字段在 ORM 里会被整体载入）
        .order_by(CallHistory.executed_at.desc(), CallHistory.test_case_id.asc())
    )

    rows = db.execute(stmt).all()
    data = [
        {
            "test_case_id": row.test_case_id,
            "status": row.status,
            "duration": row.duration,
            "status_code": row.status_code,
            "created_at": row.executed_at,
        }
        for row in rows
    ]
    return DataResponse[list[dict]](data=data)


@router.get("/{record_id}", response_model=DataResponse[dict])
def get_history(
    record_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取单条历史记录详情."""
    record = db.query(CallHistory).filter(CallHistory.id == record_id).first()
    if record:
        ensure_resource_role(db, current_user, record, "viewer")
        return DataResponse(data=_serialize(record))

    job = (
        db.execute(
            scoped_execution_jobs(current_user).where(ExecutionJob.id == record_id)
        )
        .scalars()
        .one_or_none()
    )
    if not job:
        raise NotFoundError("HistoryRecord", record_id)
    run = normalize_job_run(db, job, include_results=True)
    has_files = db.execute(
        select(JobArtifact.id).where(JobArtifact.job_id == job.id).limit(1)
    ).scalar_one_or_none() is not None
    return DataResponse(data=_serialize_job(job, run, has_files=has_files))


@router.delete("/{record_id}", response_model=DataResponse[dict])
def delete_history(
    record_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除单条历史记录."""
    record = db.query(CallHistory).filter(CallHistory.id == record_id).first()
    if not record:
        raise NotFoundError("CallHistory", record_id)
    ensure_resource_role(db, current_user, record, "admin")
    db.delete(record)
    db.commit()
    return DataResponse(data={"deleted": True})


@router.delete("", response_model=DataResponse[dict])
def clear_history(
    project_id: str | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """清空当前用户可管理的历史记录."""
    if project_id is not None:
        ensure_project_role(db, current_user, project_id, "admin")

    stmt = scope_project_resources(
        select(CallHistory.id),
        CallHistory,
        current_user,
        minimum_role="admin",
    )
    if project_id is not None:
        stmt = stmt.where(CallHistory.project_id == project_id)
    record_ids = list(db.execute(stmt).scalars().all())
    deleted = 0
    if record_ids:
        deleted = db.query(CallHistory).filter(CallHistory.id.in_(record_ids)).delete(synchronize_session=False)
    db.commit()
    return DataResponse(data={"deleted_count": deleted})
