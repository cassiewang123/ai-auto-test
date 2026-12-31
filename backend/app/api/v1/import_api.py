"""接口导入 API：从 OpenAPI/Swagger、HAR、Postman Collection 批量生成测试用例.

端点：
    POST /api/v1/import/openapi          — 解析 OpenAPI JSON 并批量创建用例
    POST /api/v1/import/preview          — 预览 OpenAPI 解析结果（不创建）
    POST /api/v1/import/har/preview      — 预览 HAR 抓包解析结果
    POST /api/v1/import/har/import       — 将选中的 HAR 接口创建为用例
    POST /api/v1/import/postman/preview  — 预览 Postman Collection 解析结果
    POST /api/v1/import/postman/import   — 将选中的 Postman 请求创建为用例
    POST /api/v1/import/document/preview — 上传 Word/Excel 并预览解析结果
    POST /api/v1/import/document/import  — 将选中的 Word/Excel 接口创建为用例
"""
from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, File, Form, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, or_
from sqlalchemy.orm import Session

from app.core.exceptions import AppException
from app.database import get_db
from app.models.test_case import AssertionRule, TestCase
from app.models.test_plan import TestPlanItem
from app.models.test_result import TestResult
from app.models.user import User
from app.schemas.common import DataResponse
from app.services.auth_service import get_current_user
from app.services.document_importer import (
    HTTP_METHODS,
    MAX_DOCUMENT_BYTES,
    UnsupportedDocumentError,
    parse_interface_document,
)
from app.services.project_access import ensure_project_assignment
from app.services.security.url_policy import fetch_url_bytes

router = APIRouter()


class ImportRequest(BaseModel):
    """导入请求：提供 URL 或直接提供 OpenAPI JSON."""

    # OpenAPI 文档的 URL（与 spec 二选一）
    url: str | None = None
    # 直接提供 OpenAPI JSON 字典（与 url 二选一）
    spec: dict | None = None
    # 基础 URL：用于测试用例的请求地址前缀（如 http://localhost:8000）
    base_url: str = "http://localhost:8000"
    # 是否只预览不创建
    preview_only: bool = False
    # 要导入的路径前缀筛选（空则全部导入）
    path_prefix: str = ""
    # 目标项目 ID（可选）
    project_id: str | None = None
    # 可选：仅导入前端预览勾选的接口列表
    selected_endpoints: list[dict] | None = None
    # 可选：挂载的根分组前缀
    root_group_path: str | None = None


class ParsedEndpoint:
    """从 OpenAPI 解析出的单个端点信息."""

    def __init__(self, method: str, path: str, operation: dict, spec: dict):
        self.method = method.upper()
        self.path = path
        self.operation = operation
        self.spec = spec
        self.summary = operation.get("summary", "")
        self.description = operation.get("description", "")
        self.tags = operation.get("tags", [])
        self.parameters = operation.get("parameters", [])
        self.request_body = operation.get("requestBody", {})
        self.responses = operation.get("responses", {})

    def build_url(self, base_url: str) -> str:
        """构建完整 URL，路径参数用占位符替换."""
        url = self.path
        # 路径参数 {id} → {{id}}（模板变量语法）
        for param in self.parameters:
            if param.get("in") == "path":
                name = param.get("name", "id")
                url = url.replace(f"{{{name}}}", f"{{{{{name}}}}}")
        return f"{base_url.rstrip('/')}{url}"

    def build_headers(self) -> dict[str, str]:
        """根据参数生成默认 headers."""
        headers = {"Content-Type": "application/json"}
        for param in self.parameters:
            if param.get("in") == "header":
                pass  # 保留默认
        return headers

    def build_params(self) -> dict[str, Any]:
        """根据 query 参数生成默认 params."""
        params = {}
        for param in self.parameters:
            if param.get("in") == "query":
                name = param.get("name", "")
                schema = param.get("schema", {})
                # 根据类型给默认值
                if schema.get("type") == "integer":
                    params[name] = 1
                elif schema.get("type") == "string":
                    params[name] = "test"
                elif schema.get("type") == "boolean":
                    params[name] = True
                else:
                    params[name] = ""
        return params

    def _generate_example_from_schema(
        self,
        schema: dict,
        spec: dict,
        _seen_refs: frozenset[str] | None = None,
        _depth: int = 0,
    ) -> Any:
        """根据 JSON Schema 递归生成示例值（含循环 $ref 与深度保护）."""
        if not schema or _depth > 20:
            return {}
        if "$ref" in schema:
            ref_str = str(schema["$ref"])
            seen = _seen_refs or frozenset()
            if ref_str in seen:
                return {}
            # 解析 $ref 引用
            ref_path = ref_str.lstrip("#/").split("/")
            ref_schema: Any = spec
            for part in ref_path:
                if isinstance(ref_schema, dict):
                    ref_schema = ref_schema.get(part, {})
                else:
                    ref_schema = {}
                    break
            return self._generate_example_from_schema(
                ref_schema if isinstance(ref_schema, dict) else {},
                spec,
                _seen_refs=seen | {ref_str},
                _depth=_depth + 1,
            )

        schema_type = schema.get("type", "object")

        if schema.get("example") is not None:
            return schema["example"]

        if schema_type == "string":
            fmt = schema.get("format", "")
            if fmt == "email":
                return "test@example.com"
            if fmt in ("uuid",):
                return "00000000-0000-0000-0000-000000000000"
            if fmt in ("date",):
                return "2026-01-01"
            if fmt in ("date-time",):
                return "2026-01-01T00:00:00Z"
            return "test_string"
        elif schema_type == "integer":
            return 1
        elif schema_type == "number":
            return 1.0
        elif schema_type == "boolean":
            return True
        elif schema_type == "array":
            item_schema = schema.get("items", {})
            return [
                self._generate_example_from_schema(
                    item_schema,
                    spec,
                    _seen_refs=_seen_refs,
                    _depth=_depth + 1,
                )
            ]
        elif schema_type == "object":
            result = {}
            properties = schema.get("properties", {})
            for prop_name, prop_schema in properties.items():
                result[prop_name] = self._generate_example_from_schema(
                    prop_schema,
                    spec,
                    _seen_refs=_seen_refs,
                    _depth=_depth + 1,
                )
            return result
        return {}

    def build_body(self) -> dict | None:
        """根据 requestBody 生成默认 body."""
        if not self.request_body:
            return None
        content = self.request_body.get("content", {})
        json_content = content.get("application/json", {})
        if json_content:
            schema = json_content.get("schema", {})
            if schema:
                return self._generate_example_from_schema(schema, self.spec)
        return None

    def build_assertions(self) -> list[dict]:
        """根据响应定义生成默认断言规则."""
        assertions = []
        # 取第一个 2xx 响应码作为期望
        for code, _resp in self.responses.items():
            if code.startswith("2"):
                assertions.append({
                    "assertion_type": "status_code",
                    "expression": None,
                    "operator": "eq",
                    "expected": str(code),
                    "priority": "P0",
                    "order": 0,
                })
                break
        if not assertions:
            assertions.append({
                "assertion_type": "status_code",
                "expression": None,
                "operator": "eq",
                "expected": "200",
                "priority": "P0",
                "order": 0,
            })
        return assertions

    def build_group_path(self) -> str:
        """根据 tags 或 path 前缀生成分组路径."""
        if self.tags:
            return "/".join(self.tags)
        # 从 path 提取前两级作为分组
        parts = [p for p in self.path.strip("/").split("/") if not p.startswith("{")]
        if len(parts) >= 2:
            return f"{parts[0]}/{parts[1]}"
        return parts[0] if parts else "未分组"

    def to_case_dict(self, base_url: str) -> dict:
        """转换为测试用例字典."""
        title = self.summary or f"{self.method} {self.path}"
        return {
            "title": title,
            "description": self.description or f"{self.method} {self.path}",
            "group_path": self.build_group_path(),
            "markers": ["api", "imported"],
            "method": self.method,
            "url": self.build_url(base_url),
            "headers": self.build_headers(),
            "params": self.build_params(),
            "body": self.build_body(),
            "assertions": self.build_assertions(),
        }


def parse_openapi(spec: dict, base_url: str, path_prefix: str = "") -> list[dict]:
    """解析 OpenAPI 规范，返回测试用例字典列表."""
    paths = spec.get("paths", {})
    cases = []
    for path, methods in paths.items():
        if path_prefix and not path.startswith(path_prefix):
            continue
        for method, operation in methods.items():
            if method.upper() not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
                continue
            endpoint = ParsedEndpoint(method, path, operation, spec)
            cases.append(endpoint.to_case_dict(base_url))
    return cases


@router.post("/preview", response_model=DataResponse[dict])
def preview_import(req: ImportRequest):
    """预览解析结果，不创建用例."""
    # 获取 spec
    if req.spec:
        spec = req.spec
    elif req.url:
        try:
            raw, _ = fetch_url_bytes(req.url, timeout=15.0)
            spec = json.loads(raw.decode("utf-8"))
        except Exception as exc:
            return DataResponse(data={"error": f"获取 OpenAPI 文档失败: {exc}"})
    else:
        return DataResponse(data={"error": "请提供 url 或 spec"})

    cases = parse_openapi(spec, req.base_url, req.path_prefix)
    if req.root_group_path:
        for case in cases:
            case["group_path"] = _apply_group_prefix(
                case.get("group_path"), req.root_group_path
            )
    return DataResponse(data={
        "total": len(cases),
        "endpoints": cases,
    })


def _sanitize_openapi_case(raw: dict, root_group_path: str | None) -> tuple[dict, list[dict]]:
    """按白名单提取 OpenAPI 接口字段，避免前端表格辅助字段传入 TestCase."""
    raw_assertions = raw.get("assertions")
    assertions = raw_assertions if isinstance(raw_assertions, list) else []
    method = str(raw.get("method") or "GET").upper()
    url = str(raw.get("url") or "").strip()
    title = str(raw.get("title") or f"{method} {url}")[:256]
    group_path = _apply_group_prefix(raw.get("group_path"), root_group_path)
    markers = raw.get("markers")
    case_kwargs = {
        "title": title,
        "description": raw.get("description") or f"{method} {url}",
        "group_path": group_path,
        "markers": list(markers) if isinstance(markers, list) and markers else ["api", "imported"],
        "method": method,
        "url": url,
        "headers": raw.get("headers") if isinstance(raw.get("headers"), dict) else {},
        "params": raw.get("params") if isinstance(raw.get("params"), dict) else {},
        "body": raw.get("body"),
    }
    return case_kwargs, assertions


@router.post("/openapi", response_model=DataResponse[dict])
def import_openapi(
    req: ImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """解析 OpenAPI 规范并批量创建测试用例."""
    target_project_id = (req.project_id or "").strip() or None
    if not req.preview_only:
        ensure_project_assignment(db, current_user, target_project_id, "developer")

    if req.selected_endpoints is not None and not req.preview_only:
        cases = list(req.selected_endpoints)
    else:
        # 获取 spec
        if req.spec:
            spec = req.spec
        elif req.url:
            try:
                raw, _ = fetch_url_bytes(req.url, timeout=15.0)
                spec = json.loads(raw.decode("utf-8"))
            except Exception as exc:
                return DataResponse(data={"error": f"获取 OpenAPI 文档失败: {exc}"})
        else:
            return DataResponse(data={"error": "请提供 url 或 spec"})

        cases = parse_openapi(spec, req.base_url, req.path_prefix)
        if req.root_group_path:
            for case in cases:
                case["group_path"] = _apply_group_prefix(
                    case.get("group_path"), req.root_group_path
                )

    if req.preview_only:
        return DataResponse(data={"total": len(cases), "endpoints": cases, "created": 0})

    # 批量创建
    created_ids = []
    saved_endpoints: list[dict] = []
    for raw_case in cases:
        case_data, assertions_data = _sanitize_openapi_case(raw_case, req.root_group_path)
        case = TestCase(project_id=target_project_id, **case_data)
        db.add(case)
        db.flush()  # 获取 case.id

        for a in assertions_data:
            if not isinstance(a, dict):
                continue
            expected = a.get("expected")
            assertion = AssertionRule(
                test_case_id=case.id,
                assertion_type=a.get("assertion_type", a.get("type", "status_code")),
                expression=a.get("expression"),
                operator=a.get("operator", "eq"),
                expected=str(expected) if expected is not None else "200",
                priority=a.get("priority", "P1"),
                order=a.get("order", 0),
            )
            db.add(assertion)

        created_ids.append(case.id)
        saved_endpoints.append(case_data)

    db.commit()

    return DataResponse(data={
        "total": len(cases),
        "created": len(created_ids),
        "case_ids": created_ids,
        "endpoints": saved_endpoints,
    })


# ---------------------------------------------------------------------------
# HAR 抓包导入
# ---------------------------------------------------------------------------
_HAR_STATIC_EXTS = (
    ".js", ".css", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".ico",
    ".woff", ".woff2", ".ttf", ".eot", ".map", ".webp", ".mp4", ".mp3", ".wasm",
)
_HAR_STATIC_MIME_PREFIXES = ("text/css", "image/", "font/", "video/", "audio/")
_HAR_NON_HTTP_SCHEMES = ("data:", "blob:", "chrome-extension:", "moz-extension:", "about:")


def _is_static_har_entry(entry: dict) -> bool:
    """判断 HAR 记录是否为静态资源 / 预检请求 / 非 HTTP 请求."""
    req = entry.get("request", {})
    resp = entry.get("response", {})
    method = str(req.get("method") or "GET").upper()
    if method == "OPTIONS":
        return True
    url = str(req.get("url") or "").strip()
    lower_url = url.lower()
    if lower_url.startswith(_HAR_NON_HTTP_SCHEMES):
        return True
    path = urlparse(url).path.lower()
    if path.endswith(_HAR_STATIC_EXTS):
        return True
    mime = str((resp.get("content") or {}).get("mimeType") or "").lower()
    if mime.startswith(_HAR_STATIC_MIME_PREFIXES) or "javascript" in mime or "wasm" in mime:
        return True
    return False


class HarPreviewRequest(BaseModel):
    har_content: dict          # HAR 文件 JSON 内容
    domain_filter: str | None = None
    method_filter: str | None = None
    exclude_static: bool = True


class HarImportRequest(BaseModel):
    selected_interfaces: list[dict]  # 选中的接口列表
    project_id: str | None = None
    root_group_path: str | None = None
    use_full_url: bool = False


def _parse_path(url: str) -> str:
    """从完整 URL 中提取路径部分."""
    parsed = urlparse(url)
    return parsed.path


def _parse_headers(headers_list: list) -> dict:
    """HAR headers 是 [{name, value}] 列表，转为 dict.
    过滤掉 cookie 和 content-length."""
    return {h["name"]: h["value"] for h in headers_list
            if h.get("name", "").lower() not in ("cookie", "content-length")}


def _parse_query(query_string_list: list) -> dict:
    """HAR queryString 是 [{name, value}] 列表，转为 dict."""
    return {q["name"]: q["value"] for q in query_string_list}


def _parse_body(post_data: dict) -> dict | None:
    """解析 HAR postData 为 body dict."""
    if not post_data:
        return None
    text = post_data.get("text", "")
    if not text:
        return None
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return {"text": text}


def _parse_response_body(response: dict) -> dict | None:
    """解析 HAR response body."""
    content = response.get("content", {})
    text = content.get("text", "")
    if not text:
        return None
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None


def _suggest_name(method: str, path: str) -> str:
    """根据方法和路径推断接口名称."""
    path_map = {
        "login": "登录", "logout": "登出", "register": "注册",
        "users": "用户", "orders": "订单", "products": "商品",
        "create": "创建", "delete": "删除", "update": "更新",
        "list": "列表", "detail": "详情", "search": "搜索",
    }
    name_parts = []
    for key, cn in path_map.items():
        if key in path.lower():
            name_parts.append(cn)
    method_map = {"GET": "查询", "POST": "创建", "PUT": "更新", "DELETE": "删除", "PATCH": "修改"}
    action = method_map.get(method, method)
    return f"{action}{''.join(name_parts) or '接口'}"


def _auto_generate_assertions(iface: dict) -> list[dict]:
    """根据 HAR 响应状态码自动生成基础断言."""
    status = iface.get("response_status", 200)
    return [{
        "assertion_type": "status_code",
        "operator": "eq",
        "expected": str(status) if status else "200",
        "priority": "P0",
        "order": 0,
    }]


def _build_iface(entry: dict) -> dict:
    """从 HAR entry 构建接口预览字典."""
    req = entry.get("request", {})
    resp = entry.get("response", {})
    url = req.get("url", "")
    method = req.get("method", "GET")
    path = _parse_path(url)
    return {
        "key": f"{method} {path}",
        "method": method,
        "path": path,
        "full_url": url,
        "headers": _parse_headers(req.get("headers", [])),
        "params": _parse_query(req.get("queryString", [])),
        "body": _parse_body(req.get("postData", {})),
        "response_status": resp.get("status", 0),
        "response_body": _parse_response_body(resp),
        "suggested_name": _suggest_name(method, path),
    }


@router.post("/har/preview", response_model=DataResponse[dict])
def preview_har(payload: HarPreviewRequest, db: Session = Depends(get_db)):
    """解析 HAR 文件，返回接口预览列表."""
    entries = payload.har_content.get("log", {}).get("entries", [])
    interfaces = []
    seen_urls = set()
    filtered_out_count = 0
    for entry in entries:
        if payload.exclude_static and _is_static_har_entry(entry):
            filtered_out_count += 1
            continue
        req = entry.get("request", {})
        url = req.get("url", "")
        method = req.get("method", "GET")
        # 域名筛选
        if payload.domain_filter and payload.domain_filter not in url:
            continue
        if payload.method_filter and method != payload.method_filter:
            continue
        # 去重（同 method+path 只保留最后一次）
        key = f"{method} {_parse_path(url)}"
        iface = _build_iface(entry)
        if key in seen_urls:
            # 更新已有记录为最后一次出现
            for i, existing in enumerate(interfaces):
                if existing.get("key") == key:
                    interfaces[i] = iface
                    break
            continue
        seen_urls.add(key)
        interfaces.append(iface)
    return DataResponse(
        data={
            "interfaces": interfaces,
            "total": len(interfaces),
            "filtered_out_count": filtered_out_count,
        }
    )


@router.post("/har/import", response_model=DataResponse[dict])
def import_har(
    payload: HarImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """将选中的 HAR 接口批量创建为 TestCase."""
    target_project_id = (payload.project_id or "").strip() or None
    ensure_project_assignment(db, current_user, target_project_id, "developer")
    created_ids = []
    for iface in payload.selected_interfaces:
        resolved_url = (
            iface.get("url")
            or (iface.get("full_url") if payload.use_full_url else None)
            or iface.get("path")
            or iface.get("full_url")
            or ""
        )
        group_path = _apply_group_prefix(
            iface.get("group_path"), payload.root_group_path
        )
        case = TestCase(
            title=iface.get("suggested_name") or iface.get("title") or iface.get("path", "未命名接口"),
            method=iface["method"],
            url=resolved_url,
            group_path=group_path,
            headers=iface.get("headers", {}),
            params=iface.get("params", {}),
            body=iface.get("body"),
            project_id=target_project_id,
            markers=["api", "har_imported"],
        )
        db.add(case)
        db.flush()
        # 自动生成基础断言
        for a in _auto_generate_assertions(iface):
            db.add(AssertionRule(test_case_id=case.id, **a))
        created_ids.append(case.id)
    db.commit()
    return DataResponse(data={"created_count": len(created_ids), "case_ids": created_ids})


# ---------------------------------------------------------------------------
# Postman Collection 导入
# ---------------------------------------------------------------------------
class PostmanPreviewRequest(BaseModel):
    collection: dict
    variables: dict | None = None
    default_headers: dict | None = None
    # 导入到指定分组时，作为根分组前缀；Postman 的文件夹层级保留在其下
    root_group_path: str | None = None


class PostmanImportRequest(BaseModel):
    selected_interfaces: list[dict]
    project_id: str | None = None
    # 是否把集合变量写入工作区全局变量（已存在的同名变量不覆盖）
    import_variables: bool = True
    root_group_path: str | None = None


def _apply_group_prefix(
    group_path: str | None, root_group_path: str | None
) -> str | None:
    """把接口分组挂到指定根分组下，保留原有子层级.

    例：根分组 ``swgd-imap-content``、接口原分组 ``ApiType 码表``
    → ``swgd-imap-content/ApiType 码表``。
    该函数幂等：已经带该前缀时不会重复拼接。
    """
    root = (root_group_path or "").strip().strip("/")
    if not root:
        return group_path or None

    current = (group_path or "").strip().strip("/")
    if current == root or current.startswith(f"{root}/"):
        return current
    return f"{root}/{current}" if current else root


def _postman_case_kwargs(iface: dict, project_id: str | None) -> dict:
    """将 Postman 预览项转换为 TestCase 字段."""
    return {
        "title": iface.get("suggested_name") or iface.get("name") or iface.get("path", "未命名接口"),
        "description": f"Postman 导入：{iface.get('group_path') or '未分组'}",
        "group_path": iface.get("group_path") or None,
        "method": iface["method"],
        "url": iface.get("url") or iface.get("full_url") or iface.get("path", ""),
        "headers": iface.get("headers", {}),
        "params": iface.get("params", {}),
        "body": iface.get("body"),
        "files": iface.get("files"),
        "project_id": project_id,
        "markers": ["api", "postman_imported"],
    }


@router.post("/postman/preview", response_model=DataResponse[dict])
def preview_postman(payload: PostmanPreviewRequest, db: Session = Depends(get_db)):
    """解析 Postman Collection，返回接口预览、分组、变量缺口."""
    from app.services.postman_importer import parse_postman_collection

    try:
        endpoints, warnings, merged_variables = parse_postman_collection(
            payload.collection,
            variables=payload.variables,
            default_headers=payload.default_headers,
        )
    except ValueError as exc:
        raise AppException(status_code=422, message=str(exc)) from exc

    # 导入到指定分组：把该分组作为根前缀，保留 Postman 原文件夹层级
    for endpoint in endpoints:
        endpoint["group_path"] = _apply_group_prefix(
            endpoint.get("group_path"), payload.root_group_path
        )

    groups = sorted({item.get("group_path") or "未分组" for item in endpoints})
    methods: dict[str, int] = {}
    unresolved: list[str] = []
    for endpoint in endpoints:
        methods[endpoint["method"]] = methods.get(endpoint["method"], 0) + 1
        for variable in endpoint.get("variables", []):
            if variable not in unresolved:
                unresolved.append(variable)

    return DataResponse(
        data={
            "interfaces": [
                {**endpoint, "resolved_variables": merged_variables}
                for endpoint in endpoints
            ],
            "total": len(endpoints),
            "groups": groups,
            "methods": methods,
            "warnings": warnings,
            "variables": merged_variables,
            "unresolved_variables": unresolved,
            "upload_count": sum(1 for item in endpoints if item.get("has_upload")),
        }
    )


@router.post("/postman/import", response_model=DataResponse[dict])
def import_postman(
    payload: PostmanImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """导入选中的 Postman 请求；仅覆盖所选项目中的指定根分组.

    未选择根分组时只新增，不删除任何历史用例，避免误清空整个项目。
    """
    if not payload.selected_interfaces:
        raise AppException(status_code=422, message="请至少选择一个接口")

    target_project_id = (payload.project_id or "").strip() or None
    ensure_project_assignment(db, current_user, target_project_id, "developer")

    replaced_count = 0
    root_group = (payload.root_group_path or "").strip().strip("/")
    if target_project_id and root_group:
        escaped_root = (
            root_group.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        )
        old_cases = (
            db.query(TestCase)
            .filter(
                TestCase.project_id == target_project_id,
                or_(
                    TestCase.group_path == root_group,
                    TestCase.group_path.like(f"{escaped_root}/%", escape="\\"),
                ),
            )
            .all()
        )
        old_ids = [case.id for case in old_cases]
        if old_ids:
            # test_results.test_case_id 没有数据库级联，需先显式清理
            db.execute(delete(TestResult).where(TestResult.test_case_id.in_(old_ids)))
            # 计划项关系未配置 ORM 级联，删除前同样显式清理
            db.execute(delete(TestPlanItem).where(TestPlanItem.test_case_id.in_(old_ids)))
            for case in old_cases:
                db.delete(case)
            db.flush()
        replaced_count = len(old_ids)

    created_ids = []
    variables: dict[str, str] = {}
    for iface in payload.selected_interfaces:
        # 兼容直接调用导入接口（不经过预览）的情况：同样按根分组挂载
        iface = {
            **iface,
            "group_path": _apply_group_prefix(
                iface.get("group_path"), payload.root_group_path
            ),
        }
        case = TestCase(**_postman_case_kwargs(iface, target_project_id))
        db.add(case)
        db.flush()
        # Postman 集合不携带响应定义，默认生成 200 状态码断言
        for assertion in _auto_generate_assertions(iface):
            db.add(AssertionRule(test_case_id=case.id, **assertion))
        created_ids.append(case.id)
        for name, value in (iface.get("resolved_variables") or {}).items():
            if value != "":
                variables.setdefault(name, value)

    imported_variables = 0
    if payload.import_variables and variables:
        from app.models.global_variable import GlobalVariable

        for name, value in variables.items():
            exists = (
                db.query(GlobalVariable)
                .filter(
                    GlobalVariable.name == name,
                    GlobalVariable.scope == "workspace",
                    GlobalVariable.project_id == target_project_id,
                )
                .first()
            )
            if exists:
                continue
            db.add(
                GlobalVariable(
                    name=name,
                    value=value,
                    var_type="string",
                    description="Postman 集合导入",
                    scope="workspace",
                    project_id=target_project_id,
                )
            )
            imported_variables += 1

    db.commit()
    return DataResponse(
        data={
            "created_count": len(created_ids),
            "case_ids": created_ids,
            "replaced_count": replaced_count,
            "imported_variables": imported_variables,
        }
    )


# ---------------------------------------------------------------------------
# Word / Excel 文档导入
# ---------------------------------------------------------------------------
class DocumentImportRequest(BaseModel):
    selected_interfaces: list[dict]
    project_id: str | None = None
    root_group_path: str | None = None


def _document_case_kwargs(iface: dict, project_id: str | None) -> dict:
    """将 Word/Excel 预览项转换为 TestCase 字段."""
    method = str(iface.get("method", "")).upper()
    if method not in HTTP_METHODS:
        raise AppException(status_code=422, message=f"不支持的请求方法: {method or '空'}")
    url = str(iface.get("url") or iface.get("path") or "").strip()
    if not url:
        raise AppException(status_code=422, message="导入接口缺少 URL")

    return {
        "title": str(iface.get("suggested_name") or f"{method} {url}")[:256],
        "description": iface.get("description") or f"Word/Excel 文档导入：{method} {url}",
        "group_path": iface.get("group_path") or None,
        "method": method,
        "url": url,
        "headers": iface.get("headers") or {},
        "params": iface.get("params") or {},
        "body": iface.get("body"),
        "project_id": project_id,
        "markers": ["api", "document_imported"],
    }


@router.post("/document/preview", response_model=DataResponse[dict])
async def preview_document(
    file: UploadFile = File(...),
    base_url: str = Form(""),
    path_prefix: str = Form(""),
):
    """上传 .docx/.xlsx 文档，返回可勾选导入的接口列表."""
    data = await file.read(MAX_DOCUMENT_BYTES + 1)
    await file.close()
    try:
        interfaces, warnings = parse_interface_document(
            file.filename or "",
            data,
            base_url=base_url,
            path_prefix=path_prefix,
        )
    except UnsupportedDocumentError as exc:
        raise AppException(status_code=422, message=str(exc)) from exc
    except Exception as exc:
        raise AppException(
            status_code=422,
            message=f"文档解析失败: {exc}",
        ) from exc

    groups = sorted({item.get("group_path") or "未分组" for item in interfaces})
    methods: dict[str, int] = {}
    for interface in interfaces:
        method = interface["method"]
        methods[method] = methods.get(method, 0) + 1

    extension = (file.filename or "").rsplit(".", 1)[-1].lower()
    return DataResponse(
        data={
            "interfaces": interfaces,
            "total": len(interfaces),
            "file_type": extension,
            "groups": groups,
            "methods": methods,
            "warnings": warnings,
        }
    )


@router.post("/document/import", response_model=DataResponse[dict])
def import_document(
    payload: DocumentImportRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """将用户勾选的 Word/Excel 接口批量创建为 TestCase."""
    target_project_id = (payload.project_id or "").strip() or None
    ensure_project_assignment(db, current_user, target_project_id, "developer")
    created_ids: list[str] = []
    for iface in payload.selected_interfaces:
        merged_iface = {
            **iface,
            "group_path": _apply_group_prefix(
                iface.get("group_path"), payload.root_group_path
            ),
        }
        case = TestCase(**_document_case_kwargs(merged_iface, target_project_id))
        db.add(case)
        db.flush()

        expected_status = iface.get("expected_status", 200)
        try:
            expected = str(int(expected_status))
        except (TypeError, ValueError):
            expected = "200"
        db.add(
            AssertionRule(
                test_case_id=case.id,
                assertion_type="status_code",
                expression=None,
                operator="eq",
                expected=expected,
                priority="P0",
                order=0,
            )
        )
        created_ids.append(case.id)

    db.commit()
    return DataResponse(
        data={
            "created_count": len(created_ids),
            "case_ids": created_ids,
        }
    )
