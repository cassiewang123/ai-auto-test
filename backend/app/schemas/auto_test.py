"""Schemas for code/database-assisted automated API testing."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, field_validator


class AutoTestAnalyzeRequest(BaseModel):
    """Inputs used to inspect source code and database metadata."""

    group_path: str = Field(..., min_length=1, max_length=256)
    source_path: str = Field(..., min_length=1, max_length=1024)
    db_environment_id: str = Field(..., min_length=1, max_length=36)
    api_environment_id: str = Field(..., min_length=1, max_length=36)
    project_id: str | None = Field(default=None, max_length=36)
    max_cases: int = Field(default=100, ge=1, le=500)
    case_ids: list[str] = Field(default_factory=list, max_length=500)
    # 可选：已上传的码表文档 ID（先调 /code-table/documents 上传）
    code_table_document_id: str | None = Field(default=None, max_length=36)
    # 可选：直接把码表值注入为变量，形如 {"dclEtpsNo": "3122260001"}
    code_table_values: dict[str, Any] = Field(default_factory=dict)
    # 是否在执行测试时应用基于源码契约修正后的传参（默认开启）
    use_corrected_params: bool = Field(default=True)
    # 是否允许执行写操作接口（默认允许以兼容现有流程，设为 False 可仅跑查询接口）
    allow_write: bool = Field(default=True)

    @field_validator("group_path", "source_path")
    @classmethod
    def strip_path(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("不能为空")
        return stripped


class AutoTestRunCreate(AutoTestAnalyzeRequest):
    """Create and queue an automated test run."""

    name: str | None = Field(default=None, max_length=256)


class CodeTableDocumentResponse(BaseModel):
    """Uploaded code-table document summary."""

    id: str
    filename: str
    sheet_count: int
    total_rows: int
    sheets: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    variable_count: int = 0
    created_at: datetime | None = None


class AutoTestCaseFixItem(BaseModel):
    """单个用例待回写的修正传参."""

    case_id: str = Field(..., min_length=1, max_length=36)
    method: str | None = Field(default=None, max_length=16)
    params: dict[str, Any] | None = None
    body: Any = None
    update_body: bool = Field(default=False)
    preserved_param_keys: list[str] = Field(default_factory=list)
    preserved_body_paths: list[str] = Field(default_factory=list)


class AutoTestApplyFixesRequest(BaseModel):
    """批量把源码校验修正后的传参写回用例."""

    fixes: list[AutoTestCaseFixItem] = Field(..., min_length=1, max_length=500)


class AutoTestApplyFixesResponse(BaseModel):
    """批量回写修正传参的结果."""

    updated_count: int
    updated_case_ids: list[str] = Field(default_factory=list)


class AutoTestRunResponse(BaseModel):
    """Run summary returned by the API."""

    model_config = {"from_attributes": True}

    id: str
    name: str
    group_path: str
    project_id: str | None = None
    source_path: str
    db_environment_id: str | None = None
    api_environment_id: str | None = None
    status: str
    progress: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)
    analysis: dict[str, Any] | None = None
    summary: dict[str, Any] | None = None
    error_message: str | None = None
    created_by: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AutoTestRunDetail(AutoTestRunResponse):
    """Run with full per-case report."""

    report: dict[str, Any] | None = None
