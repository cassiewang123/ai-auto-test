"""定时任务管理 API."""
from __future__ import annotations

import time
import uuid as _uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.database import SessionLocal, get_db
from app.models import TestCase
from app.models.scheduled_task import ScheduledTask
from app.models.test_run_summary import TestRunSummary
from app.models.user import User
from app.schemas.common import DataResponse, PageResponse
from app.services.auth_service import get_current_user
from app.services.execution.variables import (
    case_timeout,
    load_case_variables,
    load_environment_context,
)
from app.services.project_access import (
    ensure_project_assignment,
    ensure_resource_role,
    scope_project_resources,
)
from app.services.scheduler_service import validate_schedule_config
from app.services.url_resolver import resolve_request_url

router = APIRouter()


class ScheduledTaskCreate(BaseModel):
    name: str
    mode: str = "interval"
    schedule_config: str
    case_ids: list[str] = []
    project_id: str | None = None
    is_enabled: bool = True


class ScheduledTaskUpdate(BaseModel):
    name: str | None = None
    mode: str | None = None
    schedule_config: str | None = None
    case_ids: list[str] | None = None
    project_id: str | None = None
    is_enabled: bool | None = None


def _iso_utc(value: datetime | None) -> str | None:
    """库内时间戳为 UTC naive；序列化时显式带 +00:00，避免前端按本地时间误读."""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def _serialize_task(t: ScheduledTask) -> dict:
    return {
        "id": t.id,
        "name": t.name,
        "mode": t.mode,
        "schedule_config": t.schedule_config,
        "case_ids": t.case_ids,
        "project_id": t.project_id,
        "is_enabled": t.is_enabled,
        "last_run_at": _iso_utc(t.last_run_at),
        "last_run_status": t.last_run_status,
        "created_at": _iso_utc(t.created_at),
        "case_count": len(t.case_ids) if t.case_ids else 0,
    }


def _authorize_task_cases(
    db: Session,
    current_user: User,
    case_ids: list[str] | None,
    project_id: str | None,
    minimum_role: str = "tester",
) -> None:
    for cid in case_ids or []:
        case = db.get(TestCase, cid)
        if not case:
            continue
        ensure_resource_role(db, current_user, case, minimum_role, owner_field=None)
        if project_id and case.project_id != project_id and not current_user.is_superuser:
            raise ValidationError("定时任务包含不属于当前项目的用例")


@router.get("", response_model=PageResponse[dict])
def list_tasks(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """定时任务列表分页."""
    count_stmt = scope_project_resources(
        select(func.count()).select_from(ScheduledTask),
        ScheduledTask,
        current_user,
        owner_field=None,
    )
    items_stmt = scope_project_resources(
        select(ScheduledTask),
        ScheduledTask,
        current_user,
        owner_field=None,
    )
    total = db.execute(count_stmt).scalar_one()
    tasks = (
        db.execute(
            items_stmt
            .order_by(ScheduledTask.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    data = [_serialize_task(t) for t in tasks]
    return PageResponse(data=data, total=total, page=page, page_size=page_size)


@router.post("", response_model=DataResponse[dict])
def create_task(
    payload: ScheduledTaskCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """创建定时任务."""
    ensure_project_assignment(db, current_user, payload.project_id, "developer")
    norm_mode, norm_cfg = validate_schedule_config(
        payload.mode, payload.schedule_config
    )
    _authorize_task_cases(db, current_user, payload.case_ids, payload.project_id, "developer")
    data = payload.model_dump()
    data["mode"] = norm_mode
    data["schedule_config"] = norm_cfg
    task = ScheduledTask(**data)
    db.add(task)
    db.commit()
    db.refresh(task)
    return DataResponse(data={"id": task.id, "name": task.name})


@router.put("/{task_id}", response_model=DataResponse[dict])
def update_task(
    task_id: str,
    payload: ScheduledTaskUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """更新定时任务."""
    task = db.get(ScheduledTask, task_id)
    if not task:
        raise NotFoundError("定时任务", task_id)
    ensure_resource_role(db, current_user, task, "developer", owner_field=None)
    update_data = payload.model_dump(exclude_unset=True)
    if "mode" in update_data or "schedule_config" in update_data:
        eff_mode = update_data.get("mode", task.mode)
        eff_cfg = update_data.get("schedule_config", task.schedule_config)
        norm_mode, norm_cfg = validate_schedule_config(eff_mode, eff_cfg)
        update_data["mode"] = norm_mode
        update_data["schedule_config"] = norm_cfg
    if "project_id" in update_data:
        ensure_project_assignment(db, current_user, update_data["project_id"], "developer")
    effective_project_id = update_data.get("project_id", task.project_id)
    effective_case_ids = update_data.get("case_ids", task.case_ids)
    if "case_ids" in update_data or "project_id" in update_data:
        _authorize_task_cases(db, current_user, effective_case_ids, effective_project_id, "developer")
    for field, value in update_data.items():
        setattr(task, field, value)
    db.commit()
    return DataResponse(data={"id": task.id, "name": task.name})


@router.delete("/{task_id}", response_model=DataResponse[dict])
def delete_task(
    task_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """删除定时任务."""
    task = db.get(ScheduledTask, task_id)
    if not task:
        raise NotFoundError("定时任务", task_id)
    ensure_resource_role(db, current_user, task, "admin", owner_field=None)
    db.delete(task)
    db.commit()
    return DataResponse(data={"id": task_id, "deleted": True})


@router.post("/{task_id}/toggle", response_model=DataResponse[dict])
def toggle_task(
    task_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """启用/停用定时任务."""
    task = db.get(ScheduledTask, task_id)
    if not task:
        raise NotFoundError("定时任务", task_id)
    ensure_resource_role(db, current_user, task, "developer", owner_field=None)
    task.is_enabled = not task.is_enabled
    db.commit()
    return DataResponse(data={"id": task.id, "is_enabled": task.is_enabled})


def _prepare_task_execution(
    db: Session,
    task: ScheduledTask,
    current_user: User | None,
) -> list[dict]:
    """Snapshot case definitions & env context on the calling thread."""
    from app.api.v1.execution import _build_cookie_header
    from app.schemas.execution import RequestDefinition

    snapshots: list[dict] = []
    for case_id in task.case_ids or []:
        case = db.get(TestCase, case_id)
        if not case:
            snapshots.append({
                "case_id": case_id,
                "title": "(已删除)",
                "error_result": {
                    "case_id": case_id,
                    "title": "(已删除)",
                    "status": "error",
                    "error": "用例不存在",
                },
            })
            continue
        try:
            if current_user is not None:
                ensure_resource_role(db, current_user, case, "tester", owner_field=None)
            elif task.project_id and case.project_id != task.project_id:
                raise ValidationError("定时任务包含不属于当前项目的用例")
            variables = load_case_variables(db, case)
            env_vars, env_cookies, base_url, env_allow_private = load_environment_context(
                db, case
            )
            variables.update(env_vars)
            headers = dict(case.headers or {})
            if env_cookies:
                headers = _build_cookie_header(env_cookies, headers)
            resolved_url = resolve_request_url(case.url, base_url, variables)
            req_def = RequestDefinition(
                method=case.method,
                url=resolved_url,
                headers=headers,
                params=dict(case.params or {}),
                body=case.body,
                graphql_query=case.graphql_query,
                files=list(case.files) if case.files else None,
                extract_rules=list(case.extract_rules or []),
                timeout=case_timeout(case),
            )
            assertions = [
                {
                    "assertion_type": a.assertion_type,
                    "expression": a.expression,
                    "operator": a.operator,
                    "expected": a.expected,
                    "priority": a.priority,
                }
                for a in case.assertions
            ]
            snapshots.append({
                "case_id": case_id,
                "title": case.title,
                "method": case.method,
                "url": resolved_url,
                "request_def": req_def,
                "assertions": assertions,
                "variables": variables,
                "allow_private": bool(env_allow_private),
            })
        except Exception as exc:  # noqa: BLE001 - single case failure shouldn't abort batch
            snapshots.append({
                "case_id": case_id,
                "title": case.title,
                "error_result": {
                    "case_id": case_id,
                    "title": case.title,
                    "status": "error",
                    "error": str(exc),
                },
            })
    return snapshots


def _prepare_task_execution_system(db: Session, task: ScheduledTask) -> list[dict]:
    """Snapshot case definitions for background scheduler execution."""
    return _prepare_task_execution(db, task, None)


def _execute_single_snapshot(snapshot: dict) -> dict:
    """Execute one detached case snapshot with its own URLPolicy & client."""
    if "error_result" in snapshot:
        return dict(snapshot["error_result"])

    from test_engine.executor import TestCaseExecutor
    from test_engine.request_builder import RequestBuilder

    from app.config import get_settings
    from app.services.security.url_policy import build_url_policy

    settings = get_settings()
    executor = TestCaseExecutor(
        request_builder=RequestBuilder(
            url_policy=build_url_policy(snapshot["allow_private"]),
            max_response_size=settings.URL_MAX_RESPONSE_SIZE,
        )
    )
    try:
        result = executor.execute(
            request_def=snapshot["request_def"],
            assertions=snapshot["assertions"],
            variables=snapshot["variables"],
        )
        return {
            "case_id": snapshot["case_id"],
            "title": snapshot["title"],
            "method": snapshot["method"],
            "url": snapshot["url"],
            "status": result.status,
            "duration": round(result.duration, 4),
            "status_code": result.response.status_code if result.response else None,
            "error": result.error_message,
        }
    except Exception as exc:  # noqa: BLE001 - isolate single case errors
        return {
            "case_id": snapshot["case_id"],
            "title": snapshot["title"],
            "status": "error",
            "error": str(exc),
        }


def _execute_task_snapshots(snapshots: list[dict]) -> tuple[list[dict], int, int, int, float]:
    """Run prepared snapshots concurrently and preserve input order."""
    from app.config import get_settings

    started = time.monotonic()
    if not snapshots:
        return [], 0, 0, 0, 0.0

    max_workers = max(1, min(get_settings().BATCH_EXECUTE_MAX_WORKERS, len(snapshots)))
    if max_workers == 1:
        results = [_execute_single_snapshot(item) for item in snapshots]
    else:
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            results = list(pool.map(_execute_single_snapshot, snapshots))

    wall_duration = round(time.monotonic() - started, 4)
    passed = sum(1 for r in results if r.get("status") == "passed")
    failed = sum(1 for r in results if r.get("status") == "failed")
    errored = len(results) - passed - failed
    return results, passed, failed, errored, wall_duration


def _persist_task_run(
    db: Session,
    task_id: str,
    task_name: str,
    project_id: str | None,
    run_id: str,
    total: int,
    passed: int,
    failed: int,
    errored: int,
    duration: float,
    results: list[dict],
) -> str:
    if total == 0:
        final_status = "skipped"
    elif passed == total:
        final_status = "passed"
    else:
        final_status = "failed"

    task = db.get(ScheduledTask, task_id)
    if task:
        task.last_run_at = datetime.now(timezone.utc).replace(tzinfo=None)
        task.last_run_status = final_status

    summary = TestRunSummary(
        run_id=run_id,
        source="scheduled",
        project_id=project_id,
        total=total,
        passed=passed,
        failed=failed,
        error=errored,
        skipped=0,
        duration=duration,
        triggered_by=f"scheduled_task:{task_name}",
        scheduled_task_id=task_id,
        summary={"results": results},
    )
    db.add(summary)
    db.commit()
    return final_status


def _run_scheduled_task_background(
    task_id: str,
    task_name: str,
    project_id: str | None,
    run_id: str,
    snapshots: list[dict],
) -> None:
    results, passed, failed, errored, wall_duration = _execute_task_snapshots(snapshots)
    db = SessionLocal()
    try:
        _persist_task_run(
            db,
            task_id,
            task_name,
            project_id,
            run_id,
            len(snapshots),
            passed,
            failed,
            errored,
            wall_duration,
            results,
        )
    finally:
        db.close()


@router.post("/{task_id}/run", response_model=DataResponse[dict])
def run_task_now(
    task_id: str,
    async_mode: bool = False,
    background_tasks: BackgroundTasks = None,  # type: ignore[assignment]
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """手动触发执行定时任务（默认同步并发，支持 async_mode=true 后台异步）."""
    task = db.get(ScheduledTask, task_id)
    if not task:
        raise NotFoundError("定时任务", task_id)
    ensure_resource_role(db, current_user, task, "tester", owner_field=None)

    run_id = str(_uuid.uuid4())
    snapshots = _prepare_task_execution(db, task, current_user)
    total = len(snapshots)

    if async_mode and total > 0 and background_tasks is not None:
        task.last_run_at = datetime.now(timezone.utc).replace(tzinfo=None)
        task.last_run_status = "running"
        db.commit()
        background_tasks.add_task(
            _run_scheduled_task_background,
            task.id,
            task.name,
            task.project_id,
            run_id,
            snapshots,
        )
        return DataResponse(data={
            "run_id": run_id,
            "status": "queued",
            "execution_mode": "async_background",
            "total": total,
            "passed": 0,
            "failed": 0,
            "error": 0,
            "duration": 0.0,
            "message": "任务已提交后台异步执行，请稍后刷新查看最终结果",
            "results": [],
        })

    results, passed, failed, errored, wall_duration = _execute_task_snapshots(snapshots)
    final_status = _persist_task_run(
        db,
        task.id,
        task.name,
        task.project_id,
        run_id,
        total,
        passed,
        failed,
        errored,
        wall_duration,
        results,
    )
    msg = (
        "任务未包含可执行用例，已跳过"
        if final_status == "skipped"
        else f"执行完成（通过 {passed}，失败 {failed}，错误 {errored}，耗时 {wall_duration}s）"
    )
    return DataResponse(data={
        "run_id": run_id,
        "status": final_status,
        "execution_mode": "sync_parallel",
        "total": total,
        "passed": passed,
        "failed": failed,
        "error": errored,
        "duration": wall_duration,
        "message": msg,
        "results": results,
    })
