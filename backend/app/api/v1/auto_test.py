"""Automated data generation and API testing endpoints."""

from __future__ import annotations

import copy
from typing import Any
from urllib.parse import quote

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Query,
    Response,
    UploadFile,
)
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.exceptions import ForbiddenError, NotFoundError, ValidationError
from app.database import get_db
from app.models.auto_test import AutoTestRun
from app.models.change_log import InterfaceChangeLog
from app.models.code_table_document import CodeTableDocument
from app.models.project_member import ProjectMember
from app.models.test_case import TestCase
from app.models.user import User
from app.schemas.auto_test import (
    AutoTestAnalyzeRequest,
    AutoTestApplyFixesRequest,
    AutoTestApplyFixesResponse,
    AutoTestRunCreate,
    AutoTestRunDetail,
    AutoTestRunResponse,
    CodeTableDocumentResponse,
)
from app.schemas.common import DataResponse, PageResponse, ResponseBase
from app.services.auth_service import get_current_user
from app.services.auto_test_service import (
    _load_environment,
    authorize_auto_test_access,
    build_analysis,
    ensure_group_exists,
    run_auto_test_job,
    run_report_workbook,
)
from app.services.code_table_document import (
    parse_code_table_document,
    parse_endpoint_table_mapping,
)
from app.services.project_access import ensure_project_role, ensure_resource_role
from app.services.security.data_redaction import REDACTED_VALUE, redact_sensitive_data

router = APIRouter()


MAX_CODE_TABLE_UPLOAD_BYTES = 10 * 1024 * 1024


def _run_or_404(db: Session, run_id: str) -> AutoTestRun:
    run = db.get(AutoTestRun, run_id)
    if not run:
        raise NotFoundError("自动化测试运行", run_id)
    return run


def _ensure_run_access(
    db: Session,
    run: AutoTestRun,
    current_user: User,
    minimum_role: str = "viewer",
) -> None:
    if current_user.is_superuser or run.created_by == current_user.id:
        return
    if run.project_id:
        ensure_project_role(db, current_user, run.project_id, minimum_role)
        return
    raise ForbiddenError("无权访问该自动化测试运行")


@router.post(
    "/code-table/documents",
    response_model=DataResponse[CodeTableDocumentResponse],
)
async def upload_code_table_document(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload a code-table document (xlsx / csv / docx) for data generation."""
    content = await file.read(MAX_CODE_TABLE_UPLOAD_BYTES + 1)
    if len(content) > MAX_CODE_TABLE_UPLOAD_BYTES:
        raise ValidationError("码表文档大小不能超过 10MB")
    if not content:
        raise ValidationError("上传文件为空")
    filename = file.filename or "code-table"
    document = parse_code_table_document(filename, content)
    if not document.sheets:
        detail = "；".join(document.warnings) or "未解析到数据"
        raise ValidationError("码表文档解析失败", detail=detail)

    column_values = document.column_values()
    parsed = document.to_dict()
    # 文档里可能含「接口路径 -> 达梦表」映射，需完整保存（样例只存前几行）
    documented_tables = parse_endpoint_table_mapping(document)
    if documented_tables:
        parsed["endpoint_tables"] = documented_tables
    record = CodeTableDocument(
        filename=filename[:256],
        parsed=parsed,
        column_values=column_values,
        sheet_count=len(document.sheets),
        total_rows=sum(len(sheet.rows) for sheet in document.sheets),
        created_by=current_user.id,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return DataResponse[CodeTableDocumentResponse](
        data=CodeTableDocumentResponse(
            id=record.id,
            filename=record.filename,
            sheet_count=record.sheet_count,
            total_rows=record.total_rows,
            sheets=record.parsed.get("sheets", []),
            warnings=record.parsed.get("warnings", []),
            variable_count=len(column_values),
            created_at=record.created_at,
        )
    )


@router.get(
    "/code-table/documents",
    response_model=DataResponse[list[CodeTableDocumentResponse]],
)
def list_code_table_documents(
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List code-table documents uploaded by the current user."""
    query = select(CodeTableDocument)
    if not current_user.is_superuser:
        query = query.where(CodeTableDocument.created_by == current_user.id)
    records = list(
        db.execute(
            query.order_by(CodeTableDocument.created_at.desc()).limit(limit)
        )
        .scalars()
        .all()
    )
    return DataResponse[list[CodeTableDocumentResponse]](
        data=[
            CodeTableDocumentResponse(
                id=record.id,
                filename=record.filename,
                sheet_count=record.sheet_count,
                total_rows=record.total_rows,
                sheets=record.parsed.get("sheets", []),
                warnings=record.parsed.get("warnings", []),
                variable_count=len(record.column_values or {}),
                created_at=record.created_at,
            )
            for record in records
        ]
    )


@router.delete(
    "/code-table/documents/{document_id}", response_model=ResponseBase
)
def delete_code_table_document(
    document_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete an uploaded code-table document."""
    record = db.get(CodeTableDocument, document_id)
    if not record:
        raise NotFoundError("码表文档", document_id)
    if not current_user.is_superuser and record.created_by != current_user.id:
        raise ValidationError("无权删除该码表文档")
    db.delete(record)
    db.commit()
    return ResponseBase()


@router.post("/analyze", response_model=DataResponse[dict])
def analyze_auto_test(
    payload: AutoTestAnalyzeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Analyze source and database metadata without executing API requests."""
    authorize_auto_test_access(db, current_user, payload, minimum_role="viewer")
    ensure_group_exists(db, payload.group_path, payload.project_id)
    analysis = build_analysis(
        db,
        payload,
        current_user=current_user,
        minimum_role="viewer",
    )
    return DataResponse(data=analysis.public())


def _get_at_path(container: Any, parts: list[str]) -> tuple[bool, Any]:
    cur = container
    for part in parts:
        if isinstance(cur, dict):
            if part not in cur:
                return False, None
            cur = cur[part]
        elif isinstance(cur, list):
            if not part.isdigit():
                return False, None
            idx = int(part)
            if idx < 0 or idx >= len(cur):
                return False, None
            cur = cur[idx]
        else:
            return False, None
    return True, cur


def _set_at_path(container: Any, parts: list[str], value: Any) -> None:
    if not parts:
        return
    cur = container
    for i, part in enumerate(parts[:-1]):
        next_part = parts[i + 1]
        if isinstance(cur, dict):
            if part not in cur or not isinstance(cur[part], (dict, list)):
                cur[part] = [] if next_part.isdigit() else {}
            cur = cur[part]
        elif isinstance(cur, list):
            if not part.isdigit():
                return
            idx = int(part)
            if idx < 0 or idx >= len(cur):
                return
            if not isinstance(cur[idx], (dict, list)):
                return
            cur = cur[idx]
        else:
            return
    last = parts[-1]
    if isinstance(cur, dict):
        cur[last] = value
    elif isinstance(cur, list) and last.isdigit():
        idx = int(last)
        if 0 <= idx < len(cur):
            cur[idx] = value


def _merge_preserving_masked(
    incoming: Any,
    existing: Any,
    *,
    has_existing: bool = True,
    preserved_paths: list[str] | tuple[str, ...] = (),
) -> Any:
    """Merge incoming request payload without overwriting real values with ****."""

    def _walk(node: Any, orig: Any, orig_exists: bool) -> Any:
        if node == REDACTED_VALUE:
            if orig_exists:
                return copy.deepcopy(orig)
            raise ValidationError("请求包含脱敏占位符 ****，不能直接写回用例")
        if isinstance(node, dict):
            orig_dict = orig if orig_exists and isinstance(orig, dict) else {}
            merged_dict: dict[str, Any] = {}
            for key, value in node.items():
                merged_dict[key] = _walk(
                    value,
                    orig_dict.get(key),
                    key in orig_dict,
                )
            return merged_dict
        if isinstance(node, list):
            orig_list = orig if orig_exists and isinstance(orig, list) else []
            return [
                _walk(
                    item,
                    orig_list[idx] if idx < len(orig_list) else None,
                    idx < len(orig_list),
                )
                for idx, item in enumerate(node)
            ]
        return copy.deepcopy(node)

    merged = _walk(incoming, existing, has_existing)
    if preserved_paths and isinstance(merged, (dict, list)):
        for raw_path in preserved_paths:
            path = str(raw_path or "").strip()
            if not path:
                continue
            parts = path.split(".")
            found, orig_val = _get_at_path(existing, parts)
            if found:
                _set_at_path(merged, parts, copy.deepcopy(orig_val))
    return merged


@router.post(
    "/apply-fixes",
    response_model=DataResponse[AutoTestApplyFixesResponse],
)
def apply_auto_test_param_fixes(
    payload: AutoTestApplyFixesRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Apply source-verified parameter fixes back to test cases."""
    # 先加载并完成权限校验，确保任一用例无权时整批原子失败
    targets: list[tuple[TestCase, object]] = []
    for fix in payload.fixes:
        case = db.get(TestCase, fix.case_id)
        if not case:
            raise NotFoundError("测试用例", fix.case_id)
        ensure_resource_role(db, current_user, case, "developer", owner_field=None)
        targets.append((case, fix))

    updated_case_ids: list[str] = []
    for case, fix in targets:
        changed_fields: list[str] = []
        before = {
            "method": case.method,
            "params": case.params,
            "body": case.body,
        }
        if fix.method and fix.method.upper() != (case.method or "").upper():
            case.method = fix.method.upper()
            changed_fields.append("method")
        if fix.params is not None:
            merged_params = _merge_preserving_masked(
                fix.params,
                case.params or {},
                has_existing=True,
                preserved_paths=fix.preserved_param_keys,
            )
            if merged_params != (case.params or {}):
                case.params = dict(merged_params)
                changed_fields.append("params")
        if fix.update_body:
            merged_body = _merge_preserving_masked(
                fix.body,
                case.body,
                has_existing=case.body is not None,
                preserved_paths=fix.preserved_body_paths,
            )
            if merged_body != case.body:
                case.body = merged_body
                changed_fields.append("body")
        if changed_fields:
            after = {
                "method": case.method,
                "params": case.params,
                "body": case.body,
            }
            db.add(
                InterfaceChangeLog(
                    test_case_id=case.id,
                    action="auto_test_fix",
                    before=redact_sensitive_data(before),
                    after=redact_sensitive_data(after),
                    changed_fields=changed_fields,
                )
            )
            updated_case_ids.append(case.id)

    if updated_case_ids:
        db.commit()
    return DataResponse[AutoTestApplyFixesResponse](
        data=AutoTestApplyFixesResponse(
            updated_count=len(updated_case_ids),
            updated_case_ids=updated_case_ids,
        )
    )


@router.post("/runs", response_model=DataResponse[AutoTestRunResponse])
def create_auto_test_run(
    payload: AutoTestRunCreate,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Queue code/database-assisted API testing in the background."""
    authorize_auto_test_access(db, current_user, payload, minimum_role="developer")
    ensure_group_exists(db, payload.group_path, payload.project_id)
    _load_environment(
        db,
        payload.db_environment_id,
        "数据库",
        require_database=True,
    )
    _load_environment(db, payload.api_environment_id, "接口")
    if payload.code_table_document_id and not db.get(
        CodeTableDocument, payload.code_table_document_id
    ):
        raise ValidationError(f"码表文档不存在: {payload.code_table_document_id}")
    name = (payload.name or "").strip() or f"{payload.group_path} 自动造数测试"
    run = AutoTestRun(
        name=name,
        group_path=payload.group_path.strip().strip("/"),
        project_id=payload.project_id,
        source_path=payload.source_path,
        db_environment_id=payload.db_environment_id,
        api_environment_id=payload.api_environment_id,
        status="queued",
        progress="等待执行",
        options={
            "max_cases": payload.max_cases,
            "case_ids": payload.case_ids,
            "code_table_document_id": payload.code_table_document_id,
            "code_table_values": payload.code_table_values,
            "use_corrected_params": payload.use_corrected_params,
            "allow_write": payload.allow_write,
        },
        created_by=current_user.id,
    )
    db.add(run)
    db.commit()
    db.refresh(run)
    background_tasks.add_task(run_auto_test_job, run.id)
    return DataResponse[AutoTestRunResponse](data=run)


@router.get("/runs", response_model=PageResponse[AutoTestRunResponse])
def list_auto_test_runs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    project_id: str | None = Query(None),
    status: str | None = Query(None),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """List automated test runs visible to the current user."""
    query = select(AutoTestRun)
    if not current_user.is_superuser:
        member_projects = select(ProjectMember.project_id).where(
            ProjectMember.user_id == current_user.id
        )
        query = query.where(
            or_(
                AutoTestRun.created_by == current_user.id,
                AutoTestRun.project_id.in_(member_projects),
            )
        )
    if project_id:
        ensure_project_role(db, current_user, project_id, "viewer")
        query = query.where(AutoTestRun.project_id == project_id)
    if status:
        query = query.where(AutoTestRun.status == status)
    count = db.execute(
        select(func.count()).select_from(query.subquery())
    ).scalar_one()
    runs = list(
        db.execute(
            query.order_by(AutoTestRun.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        .scalars()
        .all()
    )
    return PageResponse[AutoTestRunResponse](
        data=runs,
        total=count,
        page=page,
        page_size=page_size,
    )


@router.get("/runs/{run_id}", response_model=DataResponse[AutoTestRunDetail])
def get_auto_test_run(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Get one run including its full case-level report."""
    run = _run_or_404(db, run_id)
    _ensure_run_access(db, run, current_user)
    return DataResponse[AutoTestRunDetail](data=run)


@router.get("/runs/{run_id}/report", response_model=DataResponse[dict])
def get_auto_test_report(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Return the persisted summary and interface-level report."""
    run = _run_or_404(db, run_id)
    _ensure_run_access(db, run, current_user)
    return DataResponse(
        data={
            "run": {
                "id": run.id,
                "name": run.name,
                "status": run.status,
                "progress": run.progress,
                "group_path": run.group_path,
                "source_path": run.source_path,
            },
            "analysis": run.analysis,
            "summary": run.summary,
            "report": run.report,
            "error_message": run.error_message,
        }
    )


@router.get("/runs/{run_id}/export")
def export_auto_test_report(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Export the persisted run report and interface details as XLSX."""
    run = _run_or_404(db, run_id)
    _ensure_run_access(db, run, current_user, minimum_role="admin")
    if run.status in {"queued", "running"}:
        raise ValidationError("运行尚未完成，暂不能导出")
    payload = run_report_workbook(run)
    filename = quote(f"自动造数测试报告_{run.id[:8]}.xlsx")
    return Response(
        content=payload,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}"
        },
    )


@router.delete("/runs/{run_id}", response_model=ResponseBase)
def delete_auto_test_run(
    run_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Delete a completed run."""
    run = _run_or_404(db, run_id)
    _ensure_run_access(db, run, current_user, minimum_role="admin")
    if run.status in {"queued", "running"}:
        raise ValidationError("运行中的任务不能删除")
    db.delete(run)
    db.commit()
    return ResponseBase()
