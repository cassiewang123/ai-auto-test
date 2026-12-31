"""Source/database-assisted API data generation and execution.

The service intentionally separates analysis from execution:

* analysis is read-only and can be previewed before any request is sent;
* query-like API requests may run by default;
* write-like requests require an explicit opt-in;
* database assertions are evaluated against the selected database environment;
* every run and all generated data are persisted for reporting/export.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from datetime import time as datetime_time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from sqlalchemy import MetaData, Table, inspect, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from test_engine.executor import TestCaseExecutor
from test_engine.request_builder import RequestBuilder

from app.config import get_settings
from app.core.exceptions import ForbiddenError, ValidationError
from app.database import SessionLocal
from app.models.api_group import ApiGroup
from app.models.auto_test import AutoTestRun
from app.models.environment import Environment
from app.models.test_case import TestCase
from app.models.user import User
from app.schemas.auto_test import AutoTestAnalyzeRequest
from app.schemas.execution import RequestDefinition
from app.services.database_config import build_database_config
from app.services.db_tester import DatabaseConfig, DatabaseTester
from app.services.execution.variables import case_timeout, load_global_variables
from app.services.project_access import (
    ensure_project_role,
    ensure_resource_role,
    scope_project_resources,
)
from app.services.security.data_redaction import redact_sensitive_data
from app.services.security.secret_crypto import decrypt_cookies
from app.services.security.sql_validator import add_limit, validate_sql
from app.services.security.url_policy import URLPolicy, resolve_allow_private
from app.services.url_resolver import resolve_request_url

SOURCE_EXTENSIONS = {".java", ".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".cs"}
SKIP_DIRS = {
    ".git",
    ".idea",
    ".gradle",
    ".mvn",
    "build",
    "dist",
    "node_modules",
    "target",
    "__pycache__",
}
MAX_SOURCE_FILES = 800
MAX_SOURCE_BYTES = 1_500_000
MAX_DB_TABLES = 20
MAX_TABLE_COLUMNS = 80
MAX_SAMPLE_ROWS = 3
logger = logging.getLogger(__name__)

# Indirection so tests can bind helper writes to their own database.
_session_factory = SessionLocal
PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
PATH_PARAM_RE = re.compile(
    r"(?<!\{):([A-Za-z_][A-Za-z0-9_]*)"
    r"|(?<!\{)\{([A-Za-z_][A-Za-z0-9_]*)\}(?!\})"
)
SPRING_CLASS_RE = re.compile(r"@(RestController|Controller)\b")
SPRING_MAPPING_RE = re.compile(r"@RequestMapping\s*(?:\(([^)]*)\))?", re.S)
SPRING_METHOD_RE = re.compile(
    r"@(Get|Post|Put|Patch|Delete)Mapping\s*(?:\(([^)]*)\))?",
    re.S,
)
FASTAPI_METHOD_RE = re.compile(
    r"@(?:router|app)\.(get|post|put|patch|delete)\(\s*['\"]([^'\"]+)['\"]",
    re.I,
)
TABLE_ANNOTATION_RE = re.compile(r"@Table\s*\(\s*name\s*=\s*['\"]([^'\"]+)['\"]")
ENTITY_CLASS_RE = re.compile(r"@Entity\b[\s\S]{0,500}?\bclass\s+([A-Za-z_][A-Za-z0-9_]*)")
COLUMN_ANNOTATION_RE = re.compile(
    r"@Column\s*\(\s*name\s*=\s*['\"]([^'\"]+)['\"][^)]*\)\s*"
    r"(?:private|protected|public)?\s+[\w<>?.,]+\s+([A-Za-z_][A-Za-z0-9_]*)"
)
SQL_CREATE_TABLE_RE = re.compile(
    r"create\s+table\s+(?:if\s+not\s+exists\s+)?[`\"\[]?([A-Za-z_][\w.]*)",
    re.I,
)

READ_PATH_MARKERS = (
    "query",
    "search",
    "list",
    "detail",
    "get",
    "find",
    "check",
    "validate",
    "status",
    "report",
    "tree",
    "latest",
    "page",
    "taxrate",
    "regulation",
    "agreement",
)
WRITE_PATH_MARKERS = (
    "delete",
    "remove",
    "save",
    "create",
    "update",
    "import",
    "export",
    "release",
    "push",
    "send",
    "email",
    "upload",
    "reset",
    "sync",
    "deploy",
    "execute",
    "pull",
    "copy",
)


@dataclass
class SourceEndpoint:
    method: str
    path: str
    file: str
    line: int | None = None


@dataclass
class SourceEntity:
    class_name: str
    table_name: str
    columns: list[str] = field(default_factory=list)
    file: str = ""


@dataclass
class SourceAnalysis:
    source_path: str
    scanned_files: int
    skipped_files: int
    endpoints: list[SourceEndpoint]
    entities: list[SourceEntity]
    warnings: list[str] = field(default_factory=list)
    dto_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "scanned_files": self.scanned_files,
            "skipped_files": self.skipped_files,
            "endpoint_count": len(self.endpoints),
            "entity_count": len(self.entities),
            "dto_count": self.dto_count,
            "endpoints": [
                {
                    "method": item.method,
                    "path": item.path,
                    "file": item.file,
                    "line": item.line,
                }
                for item in self.endpoints[:300]
            ],
            "entities": [
                {
                    "class_name": item.class_name,
                    "table_name": item.table_name,
                    "columns": item.columns[:80],
                    "file": item.file,
                }
                for item in self.entities[:100]
            ],
            "warnings": self.warnings,
        }


@dataclass
class TableAnalysis:
    name: str
    columns: list[dict[str, Any]]
    primary_key: list[str]
    samples: list[dict[str, Any]]
    source: str = "database"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "columns": self.columns,
            "primary_key": self.primary_key,
            "samples": self.samples,
            "source": self.source,
        }


@dataclass
class DatabaseAnalysis:
    db_type: str
    tables: list[TableAnalysis]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "db_type": self.db_type,
            "table_count": len(self.tables),
            "tables": [item.to_dict() for item in self.tables],
            "warnings": self.warnings,
        }


@dataclass
class ExecutionPlan:
    case: TestCase
    related_table: str | None
    variables: dict[str, Any]
    generated_variables: dict[str, Any]
    path_values: dict[str, str]
    unresolved_variables: list[str]
    write_like: bool
    runnable: bool
    skip_reason: str | None = None
    generated_body: Any = None
    corrected_method: str | None = None
    corrected_params: dict[str, Any] | None = None
    has_corrected_body: bool = False
    param_audit: dict[str, Any] | None = None

    def public(self) -> dict[str, Any]:
        body = (
            self.generated_body
            if self.has_corrected_body
            else (self.generated_body if self.generated_body is not None else self.case.body)
        )
        params = (
            self.corrected_params
            if self.corrected_params is not None
            else dict(self.case.params or {})
        )
        return {
            "case_id": self.case.id,
            "title": self.case.title,
            "group_path": self.case.group_path,
            "method": self.case.method,
            "corrected_method": self.corrected_method or self.case.method,
            "url": self.case.url,
            "related_table": self.related_table,
            "generated_variables": redact_sensitive_data(
                self.generated_variables
            ),
            "request_data": {
                "params": redact_sensitive_data(params),
                "body": redact_sensitive_data(body),
            },
            "path_values": self.path_values,
            "unresolved_variables": self.unresolved_variables,
            "write_like": self.write_like,
            "runnable": self.runnable,
            "skip_reason": self.skip_reason,
            "param_audit": self.param_audit,
        }


@dataclass
class AnalysisBundle:
    source: SourceAnalysis
    database: DatabaseAnalysis
    cases: list[TestCase]
    plans: list[ExecutionPlan]
    environment_variables: dict[str, Any]
    code_table_document: dict[str, Any] | None = None
    code_table_values: dict[str, Any] = field(default_factory=dict)

    def public(self) -> dict[str, Any]:
        param_valid_count = sum(
            1
            for item in self.plans
            if (item.param_audit or {}).get("status") == "valid"
        )
        param_mismatch_count = sum(
            1
            for item in self.plans
            if (item.param_audit or {}).get("status") == "mismatch"
        )
        param_unmatched_count = sum(
            1
            for item in self.plans
            if (item.param_audit or {}).get("status", "unmatched") == "unmatched"
        )
        return {
            "source": self.source.to_dict(),
            "database": self.database.to_dict(),
            "case_count": len(self.cases),
            "runnable_count": sum(1 for item in self.plans if item.runnable),
            "write_like_count": sum(1 for item in self.plans if item.write_like),
            "param_valid_count": param_valid_count,
            "param_mismatch_count": param_mismatch_count,
            "param_unmatched_count": param_unmatched_count,
            "code_table_document": self.code_table_document,
            "code_table_field_count": len(self.code_table_values),
            "plans": [item.public() for item in self.plans],
        }


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date, datetime_time)):
        return value.isoformat()
    if isinstance(value, bytes):
        return f"<{len(value)} bytes>"
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(item) for item in value]
    return str(value)


def _normalize_name(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _extract_path(annotation_args: str | None) -> str:
    if not annotation_args:
        return ""
    match = re.search(r"['\"]([^'\"]+)['\"]", annotation_args)
    return match.group(1).strip() if match else ""


def _walk_source_files(path: Path) -> tuple[list[Path], int]:
    files: list[Path] = []
    skipped = 0
    for current_root, directories, names in os.walk(path):
        directories[:] = [
            name for name in directories if name not in SKIP_DIRS
        ]
        for name in names:
            if len(files) >= MAX_SOURCE_FILES:
                return files, skipped
            item = Path(current_root) / name
            if item.suffix.lower() not in SOURCE_EXTENSIONS:
                continue
            try:
                if item.is_symlink() and not item.resolve().is_relative_to(path):
                    skipped += 1
                    continue
                if item.stat().st_size > MAX_SOURCE_BYTES:
                    skipped += 1
                    continue
            except OSError:
                skipped += 1
                continue
            files.append(item)
    return files, skipped


def analyze_source(source_path: str) -> SourceAnalysis:
    """Inspect source files without modifying or executing them."""
    path = Path(source_path).expanduser().resolve()
    settings = get_settings()
    roots = [
        Path(root.strip()).expanduser().resolve()
        for root in settings.AUTO_TEST_ALLOWED_SOURCE_ROOTS.split(",")
        if root.strip()
    ]
    if roots:
        if not any(path.is_relative_to(root) for root in roots):
            raise ForbiddenError(
                "源码路径不在允许的根目录白名单内（AUTO_TEST_ALLOWED_SOURCE_ROOTS）"
            )
    else:
        env_mode = settings.ENVIRONMENT.strip().lower()
        if env_mode not in {"development", "dev", "test", "testing"}:
            raise ForbiddenError(
                "生产/预发环境必须配置 AUTO_TEST_ALLOWED_SOURCE_ROOTS 后才可分析源码目录"
            )
        if path == path.parent:
            raise ForbiddenError("禁止分析文件系统根目录")
        blocked_dirs = [
            Path("/etc"),
            Path("/private/etc"),
            Path("/proc"),
            Path("/sys"),
            Path("/root"),
            Path("/System"),
            Path("/usr"),
            Path("/bin"),
            Path("/sbin"),
            Path.home() / ".ssh",
            Path.home() / ".aws",
            Path.home() / ".gnupg",
        ]
        for blocked in blocked_dirs:
            try:
                resolved_blocked = blocked.resolve()
            except OSError:
                continue
            if path == resolved_blocked or path.is_relative_to(resolved_blocked):
                raise ForbiddenError("禁止分析系统或凭据目录")

    if not path.exists():
        raise ValidationError(f"源码路径不存在: {source_path}")
    if not path.is_dir():
        raise ValidationError("源码路径必须是目录")

    files, skipped = _walk_source_files(path)
    endpoints: list[SourceEndpoint] = []
    entities: list[SourceEntity] = []
    warnings: list[str] = []

    for file_path in files:
        try:
            content = file_path.read_text(encoding="utf-8", errors="ignore")
        except OSError as exc:
            warnings.append(f"无法读取 {file_path.name}: {exc}")
            continue
        relative = str(file_path.relative_to(path))
        spring_base = ""
        request_mapping = SPRING_MAPPING_RE.search(content)
        if request_mapping:
            spring_base = _extract_path(request_mapping.group(1))

        if SPRING_CLASS_RE.search(content):
            for match in SPRING_METHOD_RE.finditer(content):
                method_path = _extract_path(match.group(2)).strip("/")
                base_path = spring_base.strip("/")
                combined = "/" + "/".join(
                    part for part in (base_path, method_path) if part
                )
                endpoints.append(
                    SourceEndpoint(
                        method=match.group(1).upper(),
                        path=combined or "/",
                        file=relative,
                        line=content[: match.start()].count("\n") + 1,
                    )
                )

        for match in FASTAPI_METHOD_RE.finditer(content):
            endpoints.append(
                SourceEndpoint(
                    method=match.group(1).upper(),
                    path=match.group(2),
                    file=relative,
                    line=content[: match.start()].count("\n") + 1,
                )
            )

        table_names = TABLE_ANNOTATION_RE.findall(content)
        entity_names = ENTITY_CLASS_RE.findall(content)
        column_names = [item[0] for item in COLUMN_ANNOTATION_RE.findall(content)]
        for index, table_name in enumerate(table_names):
            class_name = entity_names[index] if index < len(entity_names) else ""
            entities.append(
                SourceEntity(
                    class_name=class_name,
                    table_name=table_name,
                    columns=column_names[:MAX_TABLE_COLUMNS],
                    file=relative,
                )
            )
        for table_name in SQL_CREATE_TABLE_RE.findall(content):
            entities.append(
                SourceEntity(
                    class_name="",
                    table_name=table_name.split(".")[-1],
                    file=relative,
                )
            )

    unique_endpoints = {
        (item.method, item.path, item.file, item.line): item for item in endpoints
    }
    unique_entities = {
        (item.class_name, item.table_name, item.file): item for item in entities
    }
    return SourceAnalysis(
        source_path=str(path),
        scanned_files=len(files),
        skipped_files=skipped,
        endpoints=sorted(
            unique_endpoints.values(), key=lambda item: (item.file, item.line or 0)
        )[:500],
        entities=sorted(unique_entities.values(), key=lambda item: item.table_name)[:200],
        warnings=warnings,
    )


MIN_TABLE_NAME_LENGTH = 4
# 表名里的通用前缀/后缀，不参与语义匹配（NPTS_NO_HEAD -> no_head）
_TABLE_STOP_WORDS = {
    "t",
    "tb",
    "tbl",
    "npts",
    "winx",
    "swgd",
    "std",
    "his",
    "history",
    "data",
    "info",
}


def _table_name_tokens(table_name: str) -> list[str]:
    """Split a table name into meaningful tokens (drop generic prefixes)."""
    parts = [
        part
        for part in re.split(r"[^a-z0-9]+", str(table_name or "").lower())
        if part and part not in _TABLE_STOP_WORDS
    ]
    if not parts:
        return []
    # NPTS_NO_HEAD -> nohead / no_head 都要能对上
    joined = "".join(parts)
    return [part for part in parts if len(part) >= 3] + ([joined] if len(joined) >= 5 else [])


def _candidate_table_names(
    cases: list[TestCase],
    source: SourceAnalysis,
    available: list[str],
    endpoint_tables: list | None = None,
    documented_tables: dict[str, list[str]] | None = None,
) -> list[str]:
    """Pick tables worth analysing.

    优先级：源码里解析出的「接口->表」映射 > 用例里显式写的 tableName >
    表名语义片段与用例文本匹配 > 全量兜底。

    早期实现用裸子串匹配，``reportYear`` 命中 ``PORT``、``DTEST0000001`` 命中
    ``TEST``；后来收紧成"整词完全相同"，又让 ``NPTS_NO_HEAD`` 对不上
    ``noHead``，一张表都选不出来。源码映射解决了这两个极端。
    """
    available_by_norm = {_normalize_name(item): item for item in available}
    explicit: set[str] = set()
    for case in cases:
        for value in (case.body, case.params):
            if isinstance(value, dict) and value.get("tableName"):
                explicit.add(str(value["tableName"]).upper())
    for entity in source.entities:
        explicit.add(entity.table_name.upper())
    explicit_norm = {_normalize_name(item) for item in explicit}

    # 源码映射里出现过的表，优先级最高
    from_source: dict[str, int] = {}
    if endpoint_tables:
        try:
            from app.services.source_table_map import match_endpoint_tables

            for case in cases:
                for table in match_endpoint_tables(
                    case.url or "", case.method or "", endpoint_tables
                ):
                    from_source[table] = from_source.get(table, 0) + 1
        except Exception:  # noqa: BLE001 - mapping is best effort
            from_source = {}
    # 使用者上传的「接口路径 -> 表」文档同样视为权威来源
    if documented_tables:
        try:
            from app.services.code_table_document import match_documented_tables

            for case in cases:
                for table in match_documented_tables(
                    case.url or "", documented_tables
                ):
                    from_source[table] = from_source.get(table, 0) + 1
        except Exception:  # noqa: BLE001 - mapping is best effort
            pass

    case_text = " ".join(
        f"{case.title} {case.url} "
        f"{json.dumps(case.body, ensure_ascii=False, default=str)} "
        f"{json.dumps(case.params, ensure_ascii=False, default=str)}"
        for case in cases
    ).lower()
    tokens = {
        token
        for token in re.split(r"[^a-z0-9]+", case_text)
        if len(token) >= MIN_TABLE_NAME_LENGTH
    }
    normalized_text = _normalize_name(case_text)
    source_norm = {_normalize_name(item) for item in from_source}

    ranked: list[tuple[int, str]] = []
    for table in available:
        normalized = _normalize_name(table)
        if len(normalized) < MIN_TABLE_NAME_LENGTH:
            continue
        score = 0
        if normalized in source_norm:
            score += 2000
        if table.upper() in explicit or normalized in explicit_norm:
            score += 1000
        table_tokens = _table_name_tokens(table)
        # 语义片段命中用例文本（no_head / nohead 都能对上 noHead）
        if any(
            part in tokens
            or (len(part) >= 5 and part in normalized_text)
            for part in table_tokens
        ):
            score += 100
        elif len(normalized) >= 6 and normalized in normalized_text:
            score += 60
        if score:
            ranked.append((score, available_by_norm.get(normalized, table)))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    result: list[str] = []
    for _, table in ranked:
        if table not in result:
            result.append(table)
        if len(result) >= MAX_DB_TABLES:
            break
    if not result:
        # 名字对不上时宁可多分析几张表，也不要一个字段都取不到
        result = available[: min(MAX_DB_TABLES, len(available))]
    return result


def _sample_rows(engine: Engine, table_name: str, columns: list[str]) -> list[dict]:
    metadata = MetaData()
    table = Table(table_name, metadata, autoload_with=engine)
    statement = select(table).limit(MAX_SAMPLE_ROWS)
    with engine.connect() as connection:
        rows = connection.execute(statement).mappings().all()
    return [
        {key: _json_safe(row.get(key)) for key in columns if key in row}
        for row in rows
    ]


def _analyze_mongodb(
    config: DatabaseConfig,
    cases: list[TestCase],
    source: SourceAnalysis,
) -> DatabaseAnalysis:
    from pymongo import MongoClient

    tester = DatabaseTester()
    client = MongoClient(tester.build_url(config), serverSelectionTimeoutMS=5000)
    warnings: list[str] = []
    tables: list[TableAnalysis] = []
    try:
        database = client[config.database or "admin"]
        names = sorted(database.list_collection_names())[:100]
        candidates = [
            name
            for name in names
            if any(
                _normalize_name(name) in _normalize_name(case.title)
                or _normalize_name(name) in _normalize_name(case.url)
                for case in cases
            )
        ][:MAX_DB_TABLES]
        if not candidates:
            candidates = names[: min(5, len(names))]
        for name in candidates:
            docs = [_json_safe(item) for item in database[name].find({}).limit(MAX_SAMPLE_ROWS)]
            keys: list[str] = []
            for doc in docs:
                for key in doc:
                    if key not in keys:
                        keys.append(key)
            tables.append(
                TableAnalysis(
                    name=name,
                    columns=[
                        {"name": key, "type": type(docs[0].get(key)).__name__}
                        for key in keys[:MAX_TABLE_COLUMNS]
                    ]
                    if docs
                    else [],
                    primary_key=["_id"] if docs else [],
                    samples=[
                        redact_sensitive_data(item) for item in docs
                    ],
                    source="mongodb",
                )
            )
    except Exception as exc:  # noqa: BLE001 - surfaced as analysis warning
        warnings.append(f"MongoDB 元数据分析失败: {type(exc).__name__}: {exc}")
    finally:
        client.close()
    return DatabaseAnalysis(
        db_type="mongodb",
        tables=tables,
        warnings=warnings,
    )


def _build_source_endpoint_tables(source_path: str) -> list:
    """Build endpoint -> table mappings from the module's own source code."""
    try:
        from app.services.source_table_map import build_endpoint_table_map

        return build_endpoint_table_map(source_path)
    except Exception as exc:  # noqa: BLE001 - mapping is best effort
        logger.warning("源码接口-表映射解析失败: %s", exc, exc_info=True)
        return []


def analyze_database(
    environment: Environment,
    cases: list[TestCase],
    source: SourceAnalysis,
    endpoint_tables: list | None = None,
    documented_tables: dict[str, list[str]] | None = None,
) -> DatabaseAnalysis:
    """Inspect relevant tables and retain a few sample values for generation."""
    config = build_database_config(environment.db_config)
    if config.db_type == "mongodb":
        return _analyze_mongodb(config, cases, source)

    tester = DatabaseTester()
    engine = None
    warnings: list[str] = []
    tables: list[TableAnalysis] = []
    try:
        engine = tester.create_connection(config)
        inspector = inspect(engine)
        available = list(inspector.get_table_names()) + list(
            inspector.get_view_names()
        )
        candidates = _candidate_table_names(
            cases,
            source,
            available,
            endpoint_tables or [],
            documented_tables or {},
        )
        for table_name in candidates:
            try:
                raw_columns = inspector.get_columns(table_name)
                columns = [
                    {
                        "name": str(item.get("name")),
                        "type": str(item.get("type")),
                        "nullable": bool(item.get("nullable", True)),
                    }
                    for item in raw_columns[:MAX_TABLE_COLUMNS]
                ]
                primary_key = list(
                    inspector.get_pk_constraint(table_name).get(
                        "constrained_columns"
                    )
                    or []
                )
                column_names = [str(item["name"]) for item in raw_columns]
                samples = [
                    redact_sensitive_data(item)
                    for item in _sample_rows(engine, table_name, column_names)
                ]
                tables.append(
                    TableAnalysis(
                        name=table_name,
                        columns=columns,
                        primary_key=primary_key,
                        samples=samples,
                    )
                )
            except Exception as exc:  # noqa: BLE001 - one table must not abort analysis
                warnings.append(
                    f"表 {table_name} 分析失败: {type(exc).__name__}: {exc}"
                )
    except Exception as exc:  # noqa: BLE001 - surfaced as an analysis warning
        warnings.append(f"数据库元数据分析失败: {type(exc).__name__}: {exc}")
    finally:
        if engine is not None:
            engine.dispose()
    return DatabaseAnalysis(
        db_type=config.db_type,
        tables=tables,
        warnings=warnings,
    )


def _iter_strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _iter_strings(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _iter_strings(item)


def _collect_placeholders(case: TestCase) -> list[str]:
    values = [
        case.url or "",
        json.dumps(case.headers or {}, ensure_ascii=False, default=str),
        json.dumps(case.params or {}, ensure_ascii=False, default=str),
        json.dumps(case.body, ensure_ascii=False, default=str) if case.body is not None else "",
    ]
    placeholders: list[str] = []
    for value in values:
        for match in PLACEHOLDER_RE.findall(value):
            if match not in placeholders:
                placeholders.append(match)
    return placeholders


def _sample_for_column(
    table: TableAnalysis | None,
    column_name: str,
    fallback_tables: list[TableAnalysis] | None = None,
) -> Any:
    """Find a real sample value for ``column_name``.

    先查该接口的主表；主表没有该列时（子表接口常见），再到其余已分析的表里
    找同名列，避免字段退回用例里的示例数据。
    """
    normalized = _normalize_name(column_name)
    tables: list[TableAnalysis] = []
    if table is not None:
        tables.append(table)
    for candidate in fallback_tables or []:
        if candidate is not table:
            tables.append(candidate)
    for item in tables:
        for row in item.samples:
            for key, value in row.items():
                if _normalize_name(key) == normalized and value not in (None, ""):
                    return value
    return None


def _matching_table(plan: ExecutionPlan, db: DatabaseAnalysis) -> TableAnalysis | None:
    table_name = plan.related_table
    if not table_name:
        return None
    normalized = _normalize_name(table_name)
    return next(
        (table for table in db.tables if _normalize_name(table.name) == normalized),
        None,
    )


def _table_is_related(table_name: str, normalized_text: str, tokens: set[str]) -> bool:
    """表名的语义片段是否出现在用例文本中（no_head / nohead 都算命中）."""
    normalized = _normalize_name(table_name)
    if len(normalized) < MIN_TABLE_NAME_LENGTH:
        return False
    if table_name.lower() in tokens or normalized in tokens:
        return True
    for part in _table_name_tokens(table_name):
        if part in tokens:
            return True
        if len(part) >= 5 and part in normalized_text:
            return True
    return len(normalized) >= 6 and normalized in normalized_text


def _prefer_resource_table(url: str, table_names: list[str]) -> str | None:
    """Pick the table whose name best matches the URL's resource segment.

    ``/v1/noList/add`` 同时涉及 ``NPTS_NO_HEAD`` 与 ``NPTS_NO_LIST``，应当选中
    子表 ``NPTS_NO_LIST``，否则请求体字段会从主表取，主键/键值对不上。
    """
    if not url or not table_names:
        return None
    segments = [
        segment.lower()
        for segment in re.split(r"[^A-Za-z0-9]+", url)
        if len(segment) >= 4
    ]
    best: tuple[int, str] | None = None
    for name in table_names:
        score = 0
        for segment in segments:
            for part in _table_name_tokens(name):
                if part == segment:
                    score += 100
                elif part.startswith(segment) or segment.startswith(part):
                    score += 40
        if score and (best is None or score > best[0]):
            best = (score, name)
    return best[1] if best else None


def _infer_related_table(
    case: TestCase,
    db: DatabaseAnalysis,
    source: SourceAnalysis,
    endpoint_tables: list | None = None,
    documented_tables: dict[str, list[str]] | None = None,
) -> str | None:
    # 1) 源码映射：Controller -> Service -> DAO -> @Table
    if endpoint_tables:
        try:
            from app.services.source_table_map import match_endpoint_tables

            mapped = match_endpoint_tables(
                case.url or "", case.method or "", endpoint_tables
            )
            matched = [
                table.name
                for table_name in mapped
                for table in db.tables
                if _normalize_name(table.name) == _normalize_name(table_name)
            ]
            if matched:
                # 子资源接口（/noList/add）会同时涉及主表与子表，按 URL 资源名
                # 挑选最贴近的那张，避免总把主表当作唯一关联表
                return _prefer_resource_table(case.url or "", matched) or matched[0]
        except Exception:  # noqa: BLE001 - mapping is best effort
            pass
    # 2) 使用者上传的「接口路径 -> 表」文档
    if documented_tables:
        try:
            from app.services.code_table_document import match_documented_tables

            documented = match_documented_tables(
                case.url or "", documented_tables
            )
            matched = [
                table.name
                for table_name in documented
                for table in db.tables
                if _normalize_name(table.name) == _normalize_name(table_name)
            ]
            if matched:
                return _prefer_resource_table(case.url or "", matched) or matched[0]
        except Exception:  # noqa: BLE001 - mapping is best effort
            pass
    # 2) 用例里显式声明的 tableName
    for container in (case.body, case.params):
        if isinstance(container, dict) and container.get("tableName"):
            target = _normalize_name(container["tableName"])
            for table in db.tables:
                if _normalize_name(table.name) == target:
                    return table.name
    text = " ".join(
        [
            case.title or "",
            case.url or "",
            json.dumps(case.body, ensure_ascii=False, default=str)
            if case.body is not None
            else "",
            json.dumps(case.params, ensure_ascii=False, default=str),
        ]
    )
    normalized_text = _normalize_name(text)
    tokens = {
        token
        for token in re.split(r"[^a-z0-9]+", text.lower())
        if len(token) >= MIN_TABLE_NAME_LENGTH
    }
    best: tuple[int, str] | None = None
    for table in db.tables:
        if not _table_is_related(table.name, normalized_text, tokens):
            continue
        score = 100
        for source_entity in source.entities:
            if (
                _normalize_name(source_entity.table_name) == _normalize_name(table.name)
                and _normalize_name(source_entity.class_name) in normalized_text
            ):
                score += 20
        if best is None or score > best[0]:
            best = (score, table.name)
    return best[1] if best else None


def _generate_scalar(name: str, run_token: str, seed: int = 0) -> Any:
    normalized = _normalize_name(name)
    if normalized in {"page", "pageno", "pagenum"}:
        return 1
    if normalized in {"size", "pagesize", "limit"}:
        return 10
    if normalized in {"offset", "start"}:
        return 0
    if "date" in normalized:
        return date.today().isoformat()
    if "time" in normalized and "stamp" in normalized:
        return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")
    if normalized.endswith("id") or normalized in {"id", "uri"}:
        return f"{run_token}_{seed + 1}"
    if "code" in normalized:
        return f"A{seed + 1:08d}"[-12:]
    if any(word in normalized for word in ("count", "number", "num", "qty")):
        return seed + 1
    if any(word in normalized for word in ("flag", "enabled", "active")):
        return True
    return f"{run_token}_{normalized or 'value'}_{seed + 1}"


def _is_sensitive_column(name: str) -> bool:
    normalized = _normalize_name(name)
    return any(
        marker in normalized
        for marker in (
            "password",
            "passwd",
            "secret",
            "token",
            "authorization",
            "cookie",
        )
    )


def _resolve_variable(
    name: str,
    table: TableAnalysis | None,
    run_token: str,
    seed: int,
    code_table_values: dict[str, Any] | None = None,
) -> tuple[Any, str]:
    normalized = _normalize_name(name)
    # 1) 用户上传的码表优先：业务码值只有文档里才是真的
    if code_table_values:
        from app.services.code_table_document import match_value_for_field

        documented = match_value_for_field(name, code_table_values)
        if documented is not None:
            return documented, "code_table_document"
    # 2) 数据库样例
    if table:
        exact = next(
            (
                column
                for column in table.columns
                if _normalize_name(column["name"]) == normalized
                and not _is_sensitive_column(str(column["name"]))
            ),
            None,
        )
        if exact:
            sample = _sample_for_column(table, exact["name"])
            if sample is not None:
                return sample, "database_sample"
        partial = next(
            (
                column
                for column in table.columns
                if normalized
                and not _is_sensitive_column(str(column["name"]))
                and (
                    normalized in _normalize_name(column["name"])
                    or _normalize_name(column["name"]) in normalized
                )
                and len(normalized) >= 3
            ),
            None,
        )
        if partial:
            sample = _sample_for_column(table, partial["name"])
            if sample is not None:
                return sample, "database_sample"
    return _generate_scalar(name, run_token, seed), "generated"


def _module_base_url_mismatch(
    cases: list[TestCase],
    base_url: str | None,
) -> str | None:
    """Detect a likely environment mismatch between case URL and base_url.

    ``{{baseUrl}}/swgd-custom-phandbook/...`` 需要指向 phandbook 服务；若所选
    环境 base_url 是另一个模块（例如 ``direct/swgd-paradb``），所有请求都会
    404。这里在分析阶段给出可读提示，而不是等到执行后逐个失败。
    """
    if not base_url:
        return None
    normalized_base = base_url.rstrip("/").lower()
    for case in cases:
        url = (case.url or "").strip()
        if not url.startswith("{{"):
            continue
        remainder = re.sub(r"^\{\{[^}]+\}\}", "", url).lstrip("/")
        module = remainder.split("/", 1)[0].lower()
        if len(module) < 4:
            continue
        if module and module not in normalized_base:
            return (
                f"用例路径含模块 {module}，但接口环境 base_url 为 {base_url}，"
                f"两者可能不匹配；请在接口环境变量中显式配置 baseUrl"
            )
    return None


def _fallback_path_value(
    case: TestCase,
    name: str,
    code_table_values: dict[str, Any] | None,
) -> Any | None:
    """Fallback for path parameters that have no matching table column.

    优先用码表里第一个"像编码"的列；再退回到用例标题/URL 中出现、且看起来
    像业务编码的片段（``/find/D010121A0019`` 里的编号）。纯单词（如路径里的
    ``custom``）不会被当成 ID，否则会生成明显无效的请求。
    """
    if code_table_values:
        from app.services.code_table_document import is_code_like_field

        for column, values in code_table_values.items():
            if values and is_code_like_field(column):
                return values[0]
    text = " ".join([case.title or "", case.url or ""])
    for token in re.findall(r"[A-Za-z0-9]{6,}", text):
        if not any(char.isdigit() for char in token):
            continue
        if token.isdigit():
            continue
        lowered = token.lower()
        if any(part in lowered for part in ("controller", "swgd", "nohead")):
            continue
        return token
    return None


def _is_write_like(method: str, path: str) -> bool:
    if method.upper() in {"GET", "HEAD", "OPTIONS"}:
        return False
    normalized = path.lower()
    if any(marker in normalized for marker in WRITE_PATH_MARKERS):
        return True
    return not any(marker in normalized for marker in READ_PATH_MARKERS)


def authorize_auto_test_access(
    db: Session,
    current_user: User,
    payload: AutoTestAnalyzeRequest,
    *,
    minimum_role: str = "viewer",
) -> None:
    """Enforce fail-closed authz over environments, code table, project, and group."""
    db_env = db.get(Environment, payload.db_environment_id)
    if db_env is not None:
        ensure_resource_role(db, current_user, db_env, "viewer", owner_field="created_by")

    api_env = db.get(Environment, payload.api_environment_id)
    if api_env is not None:
        ensure_resource_role(db, current_user, api_env, "viewer", owner_field="created_by")

    if payload.code_table_document_id:
        from app.models.code_table_document import CodeTableDocument

        doc = db.get(CodeTableDocument, payload.code_table_document_id)
        if doc is not None and not current_user.is_superuser and doc.created_by != current_user.id:
            raise ForbiddenError("无权访问该码表文档")

    if payload.project_id:
        ensure_project_role(db, current_user, payload.project_id, minimum_role)
        return

    if current_user.is_superuser:
        return

    normalized = payload.group_path.strip().strip("/")
    if payload.case_ids:
        for case_id in payload.case_ids:
            case = db.get(TestCase, case_id)
            if case is not None:
                ensure_resource_role(db, current_user, case, minimum_role, owner_field=None)

    base_case_stmt = select(TestCase).where(
        TestCase.is_active.is_(True),
        (TestCase.group_path == normalized)
        | TestCase.group_path.startswith(f"{normalized}/"),
    )
    if payload.case_ids:
        base_case_stmt = base_case_stmt.where(TestCase.id.in_(payload.case_ids))
    all_case_exists = db.execute(base_case_stmt.limit(1)).first() is not None

    base_group_stmt = select(ApiGroup).where(ApiGroup.path == normalized)
    all_group_exists = db.execute(base_group_stmt.limit(1)).first() is not None

    if not all_case_exists and not all_group_exists:
        raise ValidationError(f"接口分组不存在或没有用例: {normalized}")

    scoped_case_exists = (
        db.execute(
            scope_project_resources(
                base_case_stmt,
                TestCase,
                current_user,
                minimum_role,
                owner_field=None,
            ).limit(1)
        ).first()
        is not None
    )
    scoped_group_exists = (
        db.execute(
            scope_project_resources(
                base_group_stmt,
                ApiGroup,
                current_user,
                minimum_role,
                owner_field=None,
            ).limit(1)
        ).first()
        is not None
    )

    if (all_case_exists and not scoped_case_exists) or (
        not scoped_case_exists and not scoped_group_exists
    ):
        raise ForbiddenError("无权访问该分组下的私有项目用例")


def _case_cases(
    db: Session,
    payload: AutoTestAnalyzeRequest,
    *,
    current_user: User | None = None,
    minimum_role: str = "viewer",
) -> list[TestCase]:
    query = select(TestCase).where(TestCase.is_active.is_(True))
    group_path = payload.group_path.rstrip("/")
    query = query.where(
        (TestCase.group_path == group_path)
        | TestCase.group_path.startswith(f"{group_path}/")
    )
    if payload.project_id:
        query = query.where(TestCase.project_id == payload.project_id)
    if payload.case_ids:
        query = query.where(TestCase.id.in_(payload.case_ids))
    if current_user is not None and not current_user.is_superuser:
        query = scope_project_resources(
            query,
            TestCase,
            current_user,
            minimum_role,
            owner_field=None,
        )
    cases = list(
        db.execute(query.order_by(TestCase.sort_order.asc(), TestCase.title.asc()))
        .scalars()
        .all()
    )
    return cases[: payload.max_cases]


def _load_environment(
    db: Session,
    env_id: str,
    label: str,
    *,
    require_database: bool = False,
) -> Environment:
    environment = db.get(Environment, env_id)
    if not environment:
        raise ValidationError(f"{label}环境不存在: {env_id}")
    if not environment.is_active:
        raise ValidationError(f"{label}环境已停用: {environment.name}")
    if require_database and not environment.db_config:
        raise ValidationError(f"{label}环境未配置数据库连接")
    return environment


def _load_code_table_values(
    db: Session,
    payload: AutoTestAnalyzeRequest,
) -> tuple[dict[str, Any], dict[str, Any] | None, dict[str, list[str]]]:
    """Merge documented code-table values and endpoint-table mappings."""
    values: dict[str, Any] = dict(payload.code_table_values or {})
    document_summary: dict[str, Any] | None = None
    documented_tables: dict[str, list[str]] = {}
    if not payload.code_table_document_id:
        return values, document_summary, documented_tables

    from app.models.code_table_document import CodeTableDocument

    document = db.get(CodeTableDocument, payload.code_table_document_id)
    if not document:
        raise ValidationError(
            f"码表文档不存在: {payload.code_table_document_id}"
        )
    documented = document.column_values or {}
    for column, candidates in documented.items():
        if candidates:
            values.setdefault(column, candidates[0])
    # 文档若含「接口路径 -> 达梦表」列，直接作为关联表映射（比命名猜测可靠）
    documented_tables: dict[str, list[str]] = {}
    raw_mapping = (document.parsed or {}).get("endpoint_tables")
    if isinstance(raw_mapping, dict):
        documented_tables = {
            str(key): [str(item) for item in value]
            for key, value in raw_mapping.items()
            if value
        }
    document_summary = {
        "id": document.id,
        "filename": document.filename,
        "sheet_count": document.sheet_count,
        "total_rows": document.total_rows,
        "columns": sorted(documented.keys())[:200],
        "endpoint_table_count": len(documented_tables),
    }
    return values, document_summary, documented_tables


def build_analysis(
    db: Session,
    payload: AutoTestAnalyzeRequest,
    *,
    run_token: str = "AITEST",
    current_user: User | None = None,
    minimum_role: str = "viewer",
) -> AnalysisBundle:
    cases = _case_cases(
        db,
        payload,
        current_user=current_user,
        minimum_role=minimum_role,
    )
    if not cases:
        raise ValidationError("所选分组没有可执行接口用例")
    db_environment = _load_environment(
        db,
        payload.db_environment_id,
        "数据库",
        require_database=True,
    )
    api_environment = _load_environment(db, payload.api_environment_id, "接口")
    # 先读上传文档：它同时可能包含「接口 -> 表」映射，需要在分析数据库之前就绪
    code_table_values, code_table_document, documented_tables = (
        _load_code_table_values(db, payload)
    )
    source = analyze_source(payload.source_path)
    # 提取源码传参契约（Java/Spring Boot DTO 与 Python/FastAPI Pydantic）
    from app.services.param_audit import audit_and_synthesize_plan
    from app.services.source_param_extractor import (
        build_source_contract_index,
        match_endpoint_contract,
    )

    try:
        contract_index = build_source_contract_index(payload.source_path)
    except Exception as exc:  # noqa: BLE001 - best effort
        logger.warning("源码传参契约提取失败: %s", exc, exc_info=True)
        from app.services.source_param_extractor import SourceContractIndex

        contract_index = SourceContractIndex()
    source.dto_count = contract_index.dto_count
    # 源码里的 Controller -> Service -> DAO -> @Table 是「接口用了哪张表」的
    # 权威依据，优先于按名字猜测
    endpoint_tables = _build_source_endpoint_tables(payload.source_path)
    database = analyze_database(
        db_environment,
        cases,
        source,
        endpoint_tables,
        documented_tables,
    )
    environment_variables = {
        **load_global_variables(db, payload.project_id),
        **dict(api_environment.variables or {}),
    }
    # 环境显式配置的 baseUrl 优先；未配置时才用环境 base_url 兜底。
    configured_base = any(
        key in environment_variables
        for key in ("baseUrl", "base_url", "baseUrlParam")
    )
    environment_variables.setdefault("baseUrl", api_environment.base_url)
    environment_variables.setdefault("base_url", api_environment.base_url)
    environment_variables.setdefault("baseUrlParam", api_environment.base_url)
    if not configured_base:
        mismatch = _module_base_url_mismatch(cases, api_environment.base_url)
        if mismatch:
            source.warnings.append(mismatch)
    plans: list[ExecutionPlan] = []
    for index, case in enumerate(cases):
        related_table = _infer_related_table(
            case, database, source, endpoint_tables, documented_tables
        )
        table = next(
            (
                item
                for item in database.tables
                if _normalize_name(item.name) == _normalize_name(related_table)
            ),
            None,
        )
        variables = dict(environment_variables)
        generated_variables: dict[str, Any] = {}
        unresolved: list[str] = []
        for placeholder_index, name in enumerate(_collect_placeholders(case)):
            if name in variables:
                continue
            value, origin = _resolve_variable(
                name,
                table,
                run_token,
                index + placeholder_index,
                code_table_values,
            )
            variables[name] = value
            generated_variables[name] = value
            variables.setdefault(f"_auto_source_{name}", origin)
        for name in _collect_placeholders(case):
            if name not in variables:
                unresolved.append(name)

        path_values: dict[str, str] = {}
        for match in PATH_PARAM_RE.finditer(case.url or ""):
            name = match.group(1) or match.group(2)
            if not name or name.startswith("{"):
                continue
            # 路径参数是 URL 里的占位符（:id），不是 {{变量}}，不能先拿
            # 全局变量里的同名值（Postman 环境变量 id=1000001 会盖掉
            # 数据库里的真实 ID）。优先用码表和数据库样例，环境变量垫底。
            value = None
            if code_table_values:
                from app.services.code_table_document import (
                    match_value_for_field,
                )

                value = match_value_for_field(name, code_table_values)
            if value is None and table:
                if name.lower() in {"id", "pk"} and table.primary_key:
                    value = _sample_for_column(table, table.primary_key[0])
                elif table.samples:
                    value = _sample_for_column(table, name)
            if value is None:
                value = variables.get(name)
            if value is None:
                # 路径参数没有对应码表时，用用例里出现的业务码值兜底
                # （例如 /search/:id 的 id 其实是申报单位编号）
                value = _fallback_path_value(case, name, code_table_values)
            if value is None:
                unresolved.append(name)
            else:
                path_values[name] = str(value)

        write_like = _is_write_like(case.method, case.url or "")
        create_like = _is_create_like(case.method, case.url or "")
        other_tables = [item for item in database.tables if item is not table]
        contract = match_endpoint_contract(
            case.url or "", case.method or "", contract_index.contracts
        )
        audit_result = audit_and_synthesize_plan(
            case=case,
            contract=contract,
            table=table,
            fallback_tables=other_tables,
            code_table_values=code_table_values,
            variables=variables,
            existing_path_values=path_values,
            run_token=run_token,
            seed=index,
            create_like=create_like,
        )
        if audit_result.corrected_path_values:
            path_values = audit_result.corrected_path_values
            unresolved = [
                name for name in unresolved if name not in path_values
            ]

        skip_reason = None
        runnable = True
        if unresolved:
            skip_reason = "缺少可生成的路径/模板变量: " + ", ".join(sorted(set(unresolved)))
            runnable = False
        elif write_like and not getattr(payload, "allow_write", True):
            skip_reason = "已禁用写操作（allow_write=False）"
            runnable = False

        generated_body = audit_result.corrected_body
        has_corrected_body = audit_result.has_corrected_body
        # 若未匹配源码契约且是写接口或原用例无 body 时，保留原造数兜底
        if contract is None and not has_corrected_body and (write_like or case.body is not None):
            generated_body = _generate_write_body(
                case.body,
                table,
                run_token,
                index,
                code_table_values,
                create_like=create_like,
                fallback_tables=other_tables,
            )
            has_corrected_body = generated_body is not None

        plans.append(
            ExecutionPlan(
                case=case,
                related_table=related_table,
                variables=variables,
                generated_variables=generated_variables,
                path_values=path_values,
                unresolved_variables=sorted(set(unresolved)),
                write_like=write_like,
                runnable=runnable,
                skip_reason=skip_reason,
                generated_body=generated_body,
                corrected_method=audit_result.corrected_method,
                corrected_params=audit_result.corrected_params,
                has_corrected_body=has_corrected_body,
                param_audit=audit_result.param_audit,
            )
        )
    return AnalysisBundle(
        source=source,
        database=database,
        cases=cases,
        plans=plans,
        environment_variables=environment_variables,
        code_table_document=code_table_document,
        code_table_values=code_table_values,
    )


def _to_camel(name: str) -> str:
    parts = [part for part in re.split(r"[_\W]+", name.lower()) if part]
    return parts[0] + "".join(part.title() for part in parts[1:]) if parts else "value"


def _generated_identifier(
    name: str,
    run_token: str,
    seed: int,
    table: TableAnalysis | None = None,
) -> Any:
    normalized = _normalize_name(name)
    if normalized in {"id", "pk"} or normalized.endswith("id"):
        value = 9_000_000_000 + seed
        return f"AITEST_{value}" if table and table.source == "mongodb" else value
    if "time" in normalized:
        return datetime.now().isoformat(sep=" ", timespec="seconds")
    if normalized in {"datasource", "source", "tenant"}:
        return run_token[-12:]
    if "user" in normalized:
        return f"AITEST_{seed + 1}"
    return _generate_scalar(name, run_token, seed)


def _generate_write_body(
    body: Any,
    table: TableAnalysis | None,
    run_token: str,
    seed: int,
    code_table_values: dict[str, Any] | None = None,
    create_like: bool = False,
    fallback_tables: list[TableAnalysis] | None = None,
) -> Any:
    """Generate a write request body, preferring real values over fake ones.

    取值优先级（逐字段）：
        1. 用户上传的码表文档
        2. 所选数据库里该字段的真实样例值
        3. 用例原有的示例值（保留）
        4. 兜底生成

    早期实现只处理 ``id``/空值字段，其余保留用例里的 ``BTEST0000001``
    这类示例数据，导致接口校验失败（"请输入正确的申报单位"）。
    """
    from app.services.code_table_document import match_value_for_field

    def documented_value(key_text: str) -> Any | None:
        if not code_table_values:
            return None
        return match_value_for_field(key_text, code_table_values)

    primary_keys = {
        _normalize_name(item) for item in (table.primary_key if table else [])
    }

    def is_primary_key(key_text: str) -> bool:
        return _normalize_name(key_text) in primary_keys

    def pick(key_text: str, original: Any, index: int) -> Any:
        normalized = _normalize_name(key_text)
        documented = documented_value(key_text)
        sample = _sample_for_column(table, key_text, fallback_tables)
        # 新建记录时主键必须重新生成，否则会与已有行冲突
        if create_like and is_primary_key(key_text):
            return documented if documented is not None else _generated_identifier(
                key_text, run_token, seed + index, table
            )
        if documented is not None:
            return documented
        if sample is not None and not _is_sensitive_column(key_text):
            return sample
        needs_value = (
            normalized.endswith("id")
            or original is None
            or original == ""
            or (
                isinstance(original, str)
                and original.lower()
                in {"string", "string1", "string2", "string11", "null", "none"}
            )
        )
        if needs_value:
            return _generated_identifier(key_text, run_token, seed + index, table)
        return original

    if body is None:
        if table is None:
            return None
        generated = {}
        for index, column in enumerate(table.columns[:20]):
            name = str(column["name"])
            if _is_sensitive_column(name):
                continue
            generated[_to_camel(name)] = pick(name, None, index)
        return generated

    generated = copy.deepcopy(body)

    def walk(value: Any, parent_key: str = "") -> Any:
        if isinstance(value, dict):
            result = {}
            for index, (key, item) in enumerate(value.items()):
                key_text = str(key)
                normalized = _normalize_name(key_text)
                # 结构字段原样保留，改了会让接口无法识别
                if normalized in {"tablename", "uri", "versionname"}:
                    result[key] = item
                    continue
                if isinstance(item, (dict, list)):
                    result[key] = walk(item, key_text)
                    continue
                documented = documented_value(key_text)
                sample = _sample_for_column(table, key_text, fallback_tables)
                has_real_value = documented is not None or (
                    sample is not None and not _is_sensitive_column(key_text)
                )
                if has_real_value or normalized.endswith("id") or item in (None, ""):
                    result[key] = pick(key_text, item, index)
                else:
                    result[key] = item
            return result
        if isinstance(value, list):
            return [walk(item, parent_key) for item in value]
        return value

    return walk(generated)


def _is_create_like(method: str, path: str) -> bool:
    """Whether the call creates a new record (主键需重新生成)."""
    text = f"{method} {path}".lower()
    if any(
        marker in text
        for marker in ("/update", "/modify", "/delete", "/remove", "/audit", "/saveorupdate")
    ):
        return False
    return any(
        marker in text
        for marker in ("/add", "/save", "/create", "/insert", "/declare", "/submit")
    )


def _replace_path_values(url: str, values: dict[str, str]) -> str:
    result = url
    for name, value in values.items():
        encoded = quote(str(value), safe="")
        result = re.sub(
            rf":{re.escape(name)}(?=/|$|\?)",
            lambda _m, v=encoded: v,
            result,
        )
        result = re.sub(
            rf"\{{{re.escape(name)}\}}",
            lambda _m, v=encoded: v,
            result,
        )
    return result


def _merge_cookie_headers(headers: dict, cookies: list[dict]) -> dict:
    merged = dict(headers or {})
    pairs = [
        f"{item.get('name')}={item.get('value', '')}"
        for item in cookies
        if item.get("name")
    ]
    if pairs:
        existing = merged.get("Cookie") or merged.get("cookie") or ""
        merged["Cookie"] = f"{existing}; {'; '.join(pairs)}".strip("; ")
        merged.pop("cookie", None)
    return merged


def _build_executor(environment: Environment) -> TestCaseExecutor:
    settings = get_settings()
    policy = URLPolicy(
        allow_private=resolve_allow_private(
            bool(environment.allow_private), settings.URL_ALLOW_PRIVATE
        ),
        allowed_domains=[
            item.strip()
            for item in settings.URL_ALLOWED_DOMAINS.split(",")
            if item.strip()
        ],
        blocked_domains=[
            item.strip()
            for item in settings.URL_BLOCKED_DOMAINS.split(",")
            if item.strip()
        ],
    )
    return TestCaseExecutor(
        request_builder=RequestBuilder(
            url_policy=policy,
            max_response_size=settings.URL_MAX_RESPONSE_SIZE,
        )
    )


def _render_template_string(value: str, variables: dict[str, Any]) -> str:
    rendered = value
    for name, item in variables.items():
        rendered = rendered.replace("{{" + name + "}}", str(item))
    return rendered


def _request_url(case_url: str, base_url: str) -> str:
    """Resolve a rendered case URL without duplicating an absolute address."""
    return resolve_request_url(case_url, base_url)


def _bind_assertion_sql(template: str, variables: dict[str, Any]) -> tuple[str, dict]:
    params: dict[str, Any] = {}
    missing: list[str] = []

    def replacer(match: re.Match) -> str:
        name = match.group(1)
        if name not in variables:
            missing.append(name)
            return match.group(0)
        params[name] = variables[name]
        return f":{name}"

    result = re.sub(r"\{\{\s*(\w+)\s*\}\}", replacer, template)
    if missing:
        raise ValueError("数据库断言变量缺失: " + ", ".join(sorted(set(missing))))
    return result, params


def _evaluate_assertion(rows: list[dict], expected: dict) -> tuple[bool, Any]:
    operator = expected.get("operator", "equals")
    field = expected.get("field")
    value = expected.get("value")
    if operator == "count":
        actual = len(rows)
        return actual == value, actual
    if operator == "exists":
        actual = bool(rows)
        return actual, actual
    if not rows:
        return False, None
    actual = (
        list(rows[0].values())[0]
        if not field
        else rows[0].get(field)
    )
    if operator == "equals":
        return actual == value, actual
    if operator == "contains":
        return value in (actual or ""), actual
    if operator == "greater_than":
        return actual > value, actual
    if operator == "less_than":
        return actual < value, actual
    return False, actual


def _persist_call_history(
    run: AutoTestRun,
    case: TestCase,
    request: RequestDefinition,
    *,
    status: str,
    duration: float,
    status_code: int | None = None,
    response_headers: dict | None = None,
    response_body: Any = None,
    response_text: str | None = None,
    assertion_results: list | None = None,
    error_message: str | None = None,
) -> tuple[str | None, str | None]:
    """Write an auto-test request into the shared call history.

    ``save_history`` commits internally, so it runs in its own session to keep
    the caller's transaction and the run row intact.
    """
    try:
        from app.api.v1.history import save_history

        with _session_factory() as history_db:
            history = save_history(
                history_db,
                method=request.method,
                url=request.url,
                status=status,
                duration=duration,
                headers=request.headers,
                params=request.params,
                body=request.body,
                status_code=status_code,
                response_headers=response_headers,
                response_body=response_body,
                response_text=response_text,
                assertion_results=assertion_results,
                error_message=error_message,
                has_files=bool(case.files),
                source="auto_test",
                test_case_id=case.id,
                # 项目归属只用于「可见范围」判定：自动造数运行可能借用
                # 其他项目的接口用例，若把用例项目写进历史，运行者会因为
                # 不是该项目成员而看不到自己的调用记录。
                project_id=run.project_id,
                created_by=run.created_by,
            )
            return history.id, None
    except Exception as exc:  # noqa: BLE001 - never lose the API result
        logger.exception("auto test history write failed: case=%s", case.id)
        return None, redact_sensitive_data(
            f"history write failed: {type(exc).__name__}: {exc}"
        )


def _update_run_progress(run_id: str, progress: str) -> None:
    """Update progress via a standalone UPDATE so a deleted run cannot abort."""
    from sqlalchemy import update

    try:
        with _session_factory() as progress_db:
            progress_db.execute(
                update(AutoTestRun)
                .where(AutoTestRun.id == run_id)
                .values(progress=progress)
            )
            progress_db.commit()
    except Exception:  # noqa: BLE001 - progress is best effort
        logger.warning("auto test progress update failed: %s", run_id, exc_info=True)


def _run_db_assertions(
    case: TestCase,
    db_config: DatabaseConfig,
    variables: dict[str, Any],
) -> list[dict[str, Any]]:
    tester = DatabaseTester()
    results: list[dict[str, Any]] = []
    for assertion in case.db_assertions:
        try:
            sql, params = _bind_assertion_sql(assertion.sql_template, variables)
            sql = add_limit(validate_sql(sql), 1000)
            rows = tester.execute_query(db_config, sql, params)
            passed, actual = _evaluate_assertion(
                rows, assertion.expected_result or {}
            )
            results.append(
                {
                    "name": assertion.name,
                    "passed": passed,
                    "actual": _json_safe(actual),
                    "expected": assertion.expected_result,
                }
            )
        except Exception as exc:  # noqa: BLE001 - assertion failures belong in report
            results.append(
                {
                    "name": assertion.name,
                    "passed": False,
                    "error": redact_sensitive_data(
                        f"{type(exc).__name__}: {exc}"
                    ),
                }
            )
    return results


def execute_analysis(
    db: Session,
    run: AutoTestRun,
    payload: AutoTestAnalyzeRequest,
    analysis: AnalysisBundle,
) -> dict[str, Any]:
    api_environment = _load_environment(db, payload.api_environment_id, "接口")
    db_environment = _load_environment(
        db,
        payload.db_environment_id,
        "数据库",
        require_database=True,
    )
    db_config = build_database_config(db_environment.db_config)
    cookies = decrypt_cookies(api_environment.cookies)
    executor = _build_executor(api_environment)
    started = time.perf_counter()
    results: list[dict[str, Any]] = []

    for position, plan in enumerate(analysis.plans, 1):
        case = plan.case
        run.progress = f"执行接口 {position}/{len(analysis.plans)}: {case.title}"
        _update_run_progress(run.id, run.progress)
        if not plan.runnable:
            results.append(
                {
                    "case_id": case.id,
                    "title": case.title,
                    "group_path": case.group_path,
                    "method": case.method,
                    "url": case.url,
                    "status": "skipped",
                    "related_table": plan.related_table,
                    "generated_variables": redact_sensitive_data(
                        plan.generated_variables
                    ),
                    "skip_reason": plan.skip_reason,
                }
            )
            continue

        variables = dict(plan.variables)
        rendered_case_url = _render_template_string(case.url, variables)
        url = _replace_path_values(
            rendered_case_url,
            plan.path_values,
        )
        url = _request_url(url, api_environment.base_url)
        # 根据配置决定是否应用基于源码契约修正后的传参（默认开启）
        use_fixed = bool(payload.use_corrected_params)
        orig_method = str(case.method or "GET").upper()
        req_method = (
            (plan.corrected_method or orig_method) if use_fixed else orig_method
        )
        req_params = (
            dict(plan.corrected_params)
            if use_fixed and plan.corrected_params is not None
            else dict(case.params or {})
        )
        if use_fixed:
            if plan.has_corrected_body or plan.generated_body is not None:
                body = copy.deepcopy(plan.generated_body)
            else:
                body = copy.deepcopy(case.body)
        else:
            body = copy.deepcopy(case.body)
        audit_info = plan.param_audit or {}
        audit_status = audit_info.get("status", "unmatched")
        param_fixed = bool(
            use_fixed and (audit_status == "mismatch" or bool(audit_info.get("field_diffs")))
        )
        request = RequestDefinition(
            method=req_method,
            url=url,
            headers=_merge_cookie_headers(dict(case.headers or {}), cookies),
            params=req_params,
            body=body,
            graphql_query=case.graphql_query,
            files=list(getattr(case, "files", None) or []) or None,
            extract_rules=case.extract_rules or [],
            timeout=case_timeout(case),
        )
        assertions = [
            {
                "assertion_type": item.assertion_type,
                "expression": item.expression,
                "operator": item.operator,
                "expected": item.expected,
                "priority": item.priority,
                "order": item.order,
            }
            for item in sorted(case.assertions, key=lambda item: item.order)
        ]
        try:
            result = executor.execute(
                request_def=request,
                assertions=assertions,
                variables=variables,
                test_case_id=case.id,
            )
            db_variables = dict(variables)
            for ext in result.extracted_variables or []:
                if ext.value is not None:
                    db_variables[ext.name] = ext.value
            db_assertion_results = _run_db_assertions(
                case, db_config, db_variables
            )
            db_passed = all(item.get("passed") for item in db_assertion_results)
            if result.status == "passed" and db_passed:
                final_status = "passed"
            elif result.status == "error":
                final_status = "error"
            else:
                final_status = "failed"
            response = result.response
            history_id, history_error = _persist_call_history(
                run,
                case,
                result.request or request,
                status=final_status,
                duration=result.duration,
                status_code=response.status_code if response else None,
                response_headers=response.headers if response else None,
                response_body=response.body if response else None,
                response_text=response.text if response else None,
                assertion_results=[
                    item.model_dump() for item in result.assertion_results
                ],
                error_message=result.error_message,
            )
            results.append(
                {
                    "case_id": case.id,
                    "title": case.title,
                    "group_path": case.group_path,
                    "method": req_method,
                    "original_method": orig_method,
                    "url": url,
                    "status": final_status,
                    "param_audit_status": audit_status,
                    "param_fixed": param_fixed,
                    "related_table": plan.related_table,
                    "generated_variables": redact_sensitive_data(
                        plan.generated_variables
                    ),
                    "request": redact_sensitive_data(
                        result.request.model_dump() if result.request else request.model_dump()
                    ),
                    "response": {
                        "status_code": response.status_code if response else None,
                        "elapsed": round(response.elapsed, 4) if response else None,
                        "body_preview": redact_sensitive_data(
                            response.body
                            if isinstance(response.body, (dict, list))
                            else (response.text[:5000] if response else None)
                        ),
                    }
                    if response
                    else None,
                    "assertions": [
                        item.model_dump() for item in result.assertion_results
                    ],
                    "db_assertions": db_assertion_results,
                    "error": result.error_message,
                    "duration": round(result.duration, 4),
                    "history_id": history_id,
                    "history_error": history_error,
                }
            )
        except Exception as exc:  # noqa: BLE001 - one case must not abort the run
            error_text = redact_sensitive_data(
                f"{type(exc).__name__}: {exc}"
            )
            history_id, history_error = _persist_call_history(
                run,
                case,
                request,
                status="error",
                duration=0.0,
                error_message=error_text,
            )
            results.append(
                {
                    "case_id": case.id,
                    "title": case.title,
                    "group_path": case.group_path,
                    "method": case.method,
                    "url": url,
                    "status": "error",
                    "related_table": plan.related_table,
                    "generated_variables": redact_sensitive_data(
                        plan.generated_variables
                    ),
                    "error": error_text,
                    "history_id": history_id,
                    "history_error": history_error,
                }
            )

    passed = sum(1 for item in results if item["status"] == "passed")
    failed = sum(1 for item in results if item["status"] == "failed")
    errors = sum(1 for item in results if item["status"] == "error")
    skipped = sum(1 for item in results if item["status"] == "skipped")
    param_mismatch_count = sum(
        1 for plan in analysis.plans if (plan.param_audit or {}).get("status") == "mismatch"
    )
    param_fixed_count = sum(1 for item in results if item.get("param_fixed"))
    summary = {
        "total": len(results),
        "passed": passed,
        "failed": failed,
        "error": errors,
        "skipped": skipped,
        "param_mismatch_count": param_mismatch_count,
        "param_fixed_count": param_fixed_count,
        "duration": round(time.perf_counter() - started, 4),
    }
    return {
        "summary": summary,
        "results": results,
        "environment": {
            "name": api_environment.name,
            "base_url": api_environment.base_url,
        },
        "database_environment": {
            "name": db_environment.name,
            "db_type": db_config.db_type,
            "database": db_config.database,
        },
    }


def run_auto_test_job(run_id: str) -> None:
    """Background entry point with its own database session."""
    try:
        with SessionLocal() as db:
            execute_auto_test_run(db, run_id)
    except Exception:
        # The failed status and redacted error are already persisted. Do not
        # re-raise after the HTTP response has started.
        logger.exception("自动造数测试任务失败: %s", run_id)


def recover_interrupted_auto_test_runs(stale_after_seconds: int = 600) -> int:
    """Mark runs left running by a previous process as failed.

    ``stale_after_seconds`` protects tasks that a concurrently starting
    process did not actually interrupt: only rows whose heartbeat is older
    than the threshold are taken over.
    """
    from sqlalchemy import or_, update

    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(
        seconds=stale_after_seconds
    )
    with SessionLocal() as db:
        result = db.execute(
            update(AutoTestRun)
            .where(AutoTestRun.status.in_(("queued", "running")))
            .where(
                or_(
                    AutoTestRun.updated_at.is_(None),
                    AutoTestRun.updated_at < cutoff,
                )
            )
            .values(
                status="failed",
                progress="服务重启，任务已中断",
                error_message="服务重启导致自动造数任务中断，请重新运行",
                finished_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        db.commit()
        return int(result.rowcount or 0)


def _payload_from_run(run: AutoTestRun) -> AutoTestAnalyzeRequest:
    options = dict(run.options or {})
    return AutoTestAnalyzeRequest(
        group_path=run.group_path,
        source_path=run.source_path,
        db_environment_id=run.db_environment_id or "",
        api_environment_id=run.api_environment_id or "",
        project_id=run.project_id,
        max_cases=int(options.get("max_cases", 100)),
        case_ids=list(options.get("case_ids") or []),
        code_table_document_id=options.get("code_table_document_id") or None,
        code_table_values=dict(options.get("code_table_values") or {}),
        use_corrected_params=bool(options.get("use_corrected_params", True)),
        allow_write=bool(options.get("allow_write", True)),
    )


def execute_auto_test_run(db: Session, run_id: str) -> AutoTestRun:
    """Execute and persist all phases of an automated API test run."""
    run = db.get(AutoTestRun, run_id)
    if not run:
        raise ValidationError(f"自动化测试运行不存在: {run_id}")
    if run.status not in {"queued", "running"}:
        return run

    run.status = "running"
    run.started_at = datetime.now(timezone.utc).replace(tzinfo=None)
    run.progress = "分析源码和数据库"
    run.error_message = None
    db.commit()
    db.refresh(run)
    try:
        payload = _payload_from_run(run)
        owner = db.get(User, run.created_by) if run.created_by else None
        if run.created_by and owner is None:
            raise ForbiddenError("测试运行创建者不存在，拒绝执行")
        if owner is not None:
            authorize_auto_test_access(
                db,
                owner,
                payload,
                minimum_role="developer",
            )
        analysis = build_analysis(
            db,
            payload,
            run_token=f"AUTO_{run.id.replace('-', '')[:10]}",
            current_user=owner,
            minimum_role="developer",
        )
        run.analysis = analysis.public()
        run.progress = "执行生成的数据计划"
        db.commit()
        execution = execute_analysis(db, run, payload, analysis)
        run.summary = execution["summary"]
        run.report = {
            "run": {
                "id": run.id,
                "name": run.name,
                "group_path": run.group_path,
                "source_path": run.source_path,
                "options": run.options,
            },
            "analysis": analysis.public(),
            "execution": execution,
        }
        run.status = (
            "succeeded"
            if execution["summary"]["failed"] == 0
            and execution["summary"]["error"] == 0
            else "failed"
        )
        run.progress = "完成"
        run.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()
        db.refresh(run)
        return run
    except Exception as exc:  # noqa: BLE001 - persisted as a failed run
        db.rollback()
        run = db.get(AutoTestRun, run_id)
        if run:
            run.status = "failed"
            run.error_message = redact_sensitive_data(
                f"{type(exc).__name__}: {exc}"
            )
            run.progress = "失败"
            run.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
            db.commit()
        raise


def ensure_group_exists(db: Session, group_path: str, project_id: str | None) -> None:
    """Validate selected group against explicit or derived groups."""
    normalized = group_path.strip().strip("/")
    query = select(ApiGroup).where(ApiGroup.path == normalized)
    if project_id:
        query = query.where(ApiGroup.project_id == project_id)
    explicit = db.execute(query).scalars().first()
    if explicit:
        return
    case_query = select(TestCase.id).where(
        (TestCase.group_path == normalized)
        | TestCase.group_path.startswith(f"{normalized}/")
    )
    if project_id:
        case_query = case_query.where(TestCase.project_id == project_id)
    if db.execute(case_query.limit(1)).first() is None:
        raise ValidationError(f"接口分组不存在或没有用例: {normalized}")


def _query_params(url: str) -> dict[str, str]:
    """Extract query string parameters from a rendered request URL."""
    from urllib.parse import parse_qsl, urlsplit

    query = urlsplit(url).query
    return dict(parse_qsl(query, keep_blank_values=True)) if query else {}


def run_report_workbook(run: AutoTestRun) -> bytes:
    """Render a run to a two-sheet Excel report in memory."""
    from io import BytesIO

    from app.core.tempdir import ensure_usable_tempdir

    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    # 启动兜底后 TEMP 仍可能被清理（如宿主会话结束），openpyxl 的
    # NamedTemporaryFile 会 FileNotFoundError 500，用前再验一次。
    ensure_usable_tempdir()

    report = run.report or {}
    analysis = report.get("analysis") or {}
    execution = report.get("execution") or {}
    summary = execution.get("summary") or run.summary or {}
    results = execution.get("results") or []

    workbook = Workbook()
    summary_sheet = workbook.active
    summary_sheet.title = "测试报告"
    summary_sheet.append(["自动化造数测试报告"])
    summary_sheet.append(["运行名称", run.name])
    summary_sheet.append(["分组", run.group_path])
    summary_sheet.append(["源码路径", run.source_path])
    summary_sheet.append(["状态", run.status])
    # 失败/错误任务在摘要页直接给出失败原因（可能含 =/+ 开头的外部文本，需防公式注入）
    failure_reason = (run.error_message or "").strip() or "-"
    if failure_reason.startswith(("=", "+", "-", "@", "\t", "\r")) and failure_reason != "-":
        failure_reason = "'" + failure_reason
    summary_sheet.append(["失败原因", failure_reason])
    summary_sheet.append(["总数", summary.get("total", 0)])
    summary_sheet.append(["通过", summary.get("passed", 0)])
    summary_sheet.append(["失败", summary.get("failed", 0)])
    summary_sheet.append(["错误", summary.get("error", 0)])
    summary_sheet.append(["跳过", summary.get("skipped", 0)])
    summary_sheet.append(["耗时(秒)", summary.get("duration", 0)])
    summary_sheet.append(["源码文件数", (analysis.get("source") or {}).get("scanned_files", 0)])
    summary_sheet.append(["数据库表数", (analysis.get("database") or {}).get("table_count", 0)])
    summary_sheet.append(["生成时间", datetime.now().isoformat(timespec="seconds")])
    summary_sheet.column_dimensions["A"].width = 22
    summary_sheet.column_dimensions["B"].width = 100
    for cell in summary_sheet[1]:
        cell.font = Font(bold=True, size=14)
    for row in summary_sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    details = workbook.create_sheet("接口明细")
    details.append(
        [
            "序号",
            "分组",
            "接口",
            "方法",
            "URL",
            "关联表",
            "传参校验",
            "传参修正说明",
            "状态",
            "HTTP",
            "耗时",
            "测试数据",
            "自动生成变量",
            "请求参数",
            "请求体",
            "实际请求",
            "响应摘要",
            "断言",
            "数据库断言",
            "调用记录ID",
            "错误",
        ]
    )
    plan_by_case = {
        str(plan.get("case_id")): plan
        for plan in (analysis.get("plans") or [])
    }
    def _safe_excel_cell(value: Any) -> Any:
        if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
            return "'" + value
        return value

    for index, item in enumerate(results, 1):
        plan = plan_by_case.get(str(item.get("case_id"))) or {}
        request = item.get("request") or {}
        request_data = plan.get("request_data") or {}
        generated = item.get("generated_variables") or {}
        params = request.get("params") or request_data.get("params") or {}
        body = request.get("body")
        if body is None:
            body = request_data.get("body")
        merged_params = {**_query_params(item.get("url") or ""), **params}
        related_table = item.get("related_table") or plan.get("related_table")
        audit_info = plan.get("param_audit") or {}
        audit_status = item.get("param_audit_status") or audit_info.get("status") or "unmatched"
        audit_issues = audit_info.get("issues") or []
        audit_note = "；".join(
            str(issue.get("message") or "")
            for issue in audit_issues
            if issue.get("message")
        )
        details.append(
            [
                index,
                _safe_excel_cell(item.get("group_path")),
                _safe_excel_cell(item.get("title")),
                _safe_excel_cell(item.get("method")),
                _safe_excel_cell(item.get("url")),
                _safe_excel_cell(related_table or "未匹配"),
                _safe_excel_cell(audit_status),
                _safe_excel_cell(audit_note),
                _safe_excel_cell(item.get("status")),
                (item.get("response") or {}).get("status_code"),
                item.get("duration"),
                _safe_excel_cell(
                    json.dumps(
                        {
                            "自动生成": generated,
                            "请求参数": merged_params,
                            "请求体": body,
                        },
                        ensure_ascii=False,
                    )
                ),
                _safe_excel_cell(json.dumps(generated, ensure_ascii=False)),
                _safe_excel_cell(json.dumps(merged_params, ensure_ascii=False)),
                _safe_excel_cell(json.dumps(body, ensure_ascii=False) if body is not None else ""),
                _safe_excel_cell(json.dumps(request, ensure_ascii=False) if request else ""),
                _safe_excel_cell(json.dumps(item.get("response") or {}, ensure_ascii=False)),
                _safe_excel_cell(json.dumps(item.get("assertions") or [], ensure_ascii=False)),
                _safe_excel_cell(json.dumps(item.get("db_assertions") or [], ensure_ascii=False)),
                item.get("history_id") or "",
                item.get("error") or item.get("skip_reason"),
            ]
        )
    details.freeze_panes = "A2"
    details.auto_filter.ref = details.dimensions
    widths = [
        7, 28, 45, 10, 55, 22, 12, 48, 10, 9, 10,
        70, 45, 45, 55, 70, 70, 55, 55, 38, 70,
    ]
    for index, width in enumerate(widths, 1):
        details.column_dimensions[get_column_letter(index)].width = width
    for row in details.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")

    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()
