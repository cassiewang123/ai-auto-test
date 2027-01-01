"""请求构建器：接收 RequestDefinition，用 httpx 发送真实 HTTP 请求，返回 ResponseData.

能力：
    - GET/POST/PUT/PATCH/DELETE 全方法
    - JSON body / form data / 文件上传（multipart）
    - GraphQL 请求（POST，body 含 query 与 variables）
    - {{variable}} 模板变量渲染（url / headers / params / body）
    - 记录请求耗时 elapsed
    - 超时控制（超时/网络异常向上抛出，由编排器捕获）
    - SEC-05: URLPolicy 出站策略校验（SSRF 防护）
    - FIX-03: follow_redirects=False + 手动重定向（每次重新校验 URL）
    - FIX-03: max_response_size 响应体大小限制

构造时可注入 transport（如 httpx.MockTransport）以便单元测试。
"""
from __future__ import annotations

import base64
import json
import re
import time
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

import httpx

from app.core.exceptions import ValidationError
from app.schemas.execution import RequestDefinition, ResponseData
from app.services.security.url_policy import URLPolicy, build_url_policy

_SENSITIVE_REDIRECT_HEADERS = frozenset(
    {"authorization", "cookie", "proxy-authorization"}
)
_BODY_KWARG_KEYS = ("json", "data", "content", "files")
_BODY_HEADER_NAMES = frozenset({"content-length", "content-type", "transfer-encoding"})


def _strip_body_headers(headers: dict[str, Any]) -> dict[str, Any]:
    return {
        k: v
        for k, v in headers.items()
        if str(k).lower() not in _BODY_HEADER_NAMES
    }


def _origin(url: str) -> tuple[str, str, int]:
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower().rstrip(".")
    port = parts.port or (443 if scheme == "https" else 80)
    return (scheme, host, port)


def _strip_sensitive_headers(headers: dict[str, Any]) -> dict[str, Any]:
    return {
        k: v
        for k, v in headers.items()
        if str(k).lower() not in _SENSITIVE_REDIRECT_HEADERS
    }

# 匹配 {{ var }} 形式的占位符
_VAR_PATTERN = re.compile(r"\{\{\s*(\w+)\s*\}\}")
# Postman/OpenAPI 的路径参数：/users/:id 或 /users/{id}
_PATH_VAR_PATTERN = re.compile(
    r"/(?::(?P<colon>[A-Za-z_]\w*)|\{(?P<brace>[A-Za-z_]\w*)\})(?=/|$|\?|#)"
)


class RequestBuilder:
    """基于 httpx 的请求构建与发送."""

    def __init__(
        self,
        transport: httpx.BaseTransport | None = None,
        url_policy: URLPolicy | None = None,
        max_response_size: int = 10 * 1024 * 1024,
        max_redirects: int = 10,
    ) -> None:
        self._transport = transport
        # Fail closed for real network requests; MockTransport tests may omit url_policy.
        if url_policy is None and transport is None:
            self._url_policy: URLPolicy | None = build_url_policy()
        else:
            self._url_policy = url_policy
        self._max_response_size = max_response_size
        self._max_redirects = max_redirects

    # ---------------- 公共 API ----------------
    def send(self, request_def: RequestDefinition, variables: dict | None = None) -> ResponseData:
        """渲染变量并发送请求，返回 ResponseData。网络/超时异常会向上抛出.

        渲染后的 url（已合并查询参数）/ headers / params 会写回 request_def，
        便于调用方记录真实发出的请求。
        """
        variables = variables or {}
        method = request_def.method.upper()

        rendered_url = self._render_url(request_def.url, variables)
        # 只检查路径部分的 {{...}}；URL query 中的未解析变量在合并 params 后
        # 统一按「查询参数」报告，便于区分错误位置。
        url_path_part = rendered_url[: self._url_path_end(rendered_url)]
        missing_url_variables = list(dict.fromkeys(_VAR_PATTERN.findall(url_path_part)))
        if missing_url_variables:
            placeholders = "、".join(
                f"{{{{{name}}}}}" for name in missing_url_variables
            )
            raise ValidationError(
                f"URL 中存在未解析变量: {placeholders}。"
                "请确认变量已配置在当前项目的工作空间或所选环境中，"
                "并处于启用状态后重试"
            )
        missing_path_variables = self._find_unresolved_path_variables(rendered_url)
        if missing_path_variables:
            placeholders = "、".join(
                f":{name}" for name in missing_path_variables
            )
            raise ValidationError(
                f"URL 中存在未解析路径变量: {placeholders}。"
                "请补充实际路径参数，或在当前项目的工作空间/所选环境中配置同名变量后重试"
            )

        headers = self._render_mapping(request_def.headers, variables)
        params = self._render_mapping(request_def.params, variables)

        # 把 params 合并进 URL query，而不是作为 httpx 的 params= 传入：
        # httpx 只要收到 params（哪怕 {}）就会整串替换掉 URL 自带的 query。
        # 同名键由 params 覆盖（保留多值/列表展开），未冲突的 URL query 原样保留。
        # params 置空表示所有查询参数已体现在 url 中，避免调用方/前端二次拼接。
        url = self._merge_query_into_url(rendered_url, params)
        request_def.url = url
        request_def.headers = headers
        request_def.params = {}

        # SEC-05: URL 出站策略校验（对合并后的完整 URL 校验）
        if self._url_policy is not None:
            ok, reason = self._url_policy.validate(url)
            if not ok:
                raise ValidationError(f"URL 策略拒绝: {reason}")

        request_kwargs: dict[str, Any] = {"headers": headers}
        rendered_body_for_check = self._fill_body(request_kwargs, request_def, variables)

        # 未解析变量策略与 URL 对齐：headers / 完整 query / body（含嵌套）发现残留 {{...}}
        # 时明确失败并列出缺失变量名，避免把模板占位符原样发给下游系统。
        locations: list[str] = []
        missing_names: list[str] = []
        for label, value in (
            ("请求头", headers),
            ("查询参数", httpx.URL(url).params.multi_items()),
            ("Body", rendered_body_for_check),
        ):
            names = self._find_unresolved_variables(value)
            if names:
                locations.append(label)
                missing_names.extend(names)
        if missing_names:
            ordered = list(dict.fromkeys(missing_names))
            placeholders = "、".join(f"{{{{{name}}}}}" for name in ordered)
            where = "、".join(locations)
            raise ValidationError(
                f"{where} 中存在未解析变量: {placeholders}。"
                "请确认变量已配置在当前项目的工作空间或所选环境中，"
                "并处于启用状态后重试"
            )

        # FIX-03: follow_redirects=False，手动处理重定向以重新校验 URL
        client_kwargs: dict[str, Any] = {
            "timeout": request_def.timeout,
            "follow_redirects": False,
        }
        if self._transport is not None:
            client_kwargs["transport"] = self._transport

        with httpx.Client(**client_kwargs) as client:
            start = time.perf_counter()
            current_method = method
            current_url = url
            current_headers = dict(headers)
            current_kwargs = request_kwargs
            redirects = 0

            while True:
                with client.stream(
                    method=current_method,
                    url=current_url,
                    **current_kwargs,
                ) as resp:
                    if resp.is_redirect and redirects < self._max_redirects:
                        location = resp.headers.get("location")
                        if not location:
                            content = self._read_bounded(resp)
                            elapsed = time.perf_counter() - start
                            return self._build_response(resp, elapsed, content=content)
                        redirects += 1
                        redirect_url = str(httpx.URL(str(resp.request.url)).join(location))
                        if self._url_policy is not None:
                            ok, reason = self._url_policy.validate(redirect_url)
                            if not ok:
                                raise ValidationError(f"URL 策略拒绝: {reason}")
                        if _origin(redirect_url) != _origin(current_url):
                            current_headers = _strip_sensitive_headers(current_headers)
                        # RFC 9110 redirect semantics:
                        # - 307/308 MUST preserve HTTP method and request body
                        # - 303 converts non-GET/HEAD to GET and strips body
                        # - 301/302 converts POST to GET and strips body
                        status_code = resp.status_code
                        next_kwargs: dict[str, Any] = {}
                        if status_code in (307, 308):
                            next_method = current_method
                            for key in _BODY_KWARG_KEYS:
                                if key in current_kwargs:
                                    next_kwargs[key] = current_kwargs[key]
                        elif status_code == 303:
                            if current_method in ("GET", "HEAD"):
                                next_method = current_method
                            else:
                                next_method = "GET"
                                current_headers = _strip_body_headers(current_headers)
                        elif status_code in (301, 302) and current_method == "POST":
                            next_method = "GET"
                            current_headers = _strip_body_headers(current_headers)
                        else:
                            next_method = current_method
                            if next_method not in ("GET", "HEAD"):
                                for key in _BODY_KWARG_KEYS:
                                    if key in current_kwargs:
                                        next_kwargs[key] = current_kwargs[key]
                        current_method = next_method
                        # query 已合入初始 url，重定向目标 URL 自带自己的 query；
                        # 不额外传 params（见上），避免跨域跳转被重新拼上原始参数。
                        current_url = redirect_url
                        next_kwargs["headers"] = current_headers
                        current_kwargs = next_kwargs
                        continue

                    content = self._read_bounded(resp)
                    elapsed = time.perf_counter() - start
                    return self._build_response(resp, elapsed, content=content)

    def _read_bounded(self, resp: httpx.Response) -> bytes:
        chunks: list[bytes] = []
        total = 0
        for chunk in resp.iter_bytes():
            total += len(chunk)
            if total > self._max_response_size:
                raise ValidationError(
                    f"响应体过大: 超过上限 {self._max_response_size} bytes"
                )
            chunks.append(chunk)
        return b"".join(chunks)

    # ---------------- body 组装 ----------------
    def _fill_body(self, kwargs: dict, request_def: RequestDefinition, variables: dict):
        """组装 body 并返回用于未解析变量检查的渲染结果."""
        # GraphQL 优先：POST，body = {"query": ..., "variables": ...}
        if request_def.graphql_query:
            variables_payload = (
                self._render_obj(request_def.body, variables)
                if isinstance(request_def.body, dict)
                else (request_def.body or {})
            )
            kwargs["json"] = {"query": request_def.graphql_query, "variables": variables_payload}
            return variables_payload

        # 文件上传或显式 multipart/form-data：文件走 files，body 字典作为表单字段
        content_type = self._get_content_type(kwargs.get("headers"))
        if request_def.files or content_type.startswith("multipart/form-data"):
            # 交给 httpx 生成带 boundary 的 multipart Content-Type，
            # 避免用例里残留的 application/json 或手写 multipart 头导致服务端无法解析。
            headers = kwargs.get("headers")
            if isinstance(headers, dict):
                for key in list(headers):
                    if key.lower() == "content-type":
                        headers.pop(key)
            if request_def.files:
                kwargs["files"] = self._convert_files(request_def.files)
                if isinstance(request_def.body, dict):
                    kwargs["data"] = self._render_mapping(request_def.body, variables)
                    return kwargs["data"]
                return None
            else:
                # 仅文本字段的 form-data：用 (None, value) 让 httpx 编码 multipart，
                # 否则空 files 会让请求退化成 JSON，与表单编码不一致。
                rendered_form = (
                    self._render_obj(request_def.body, variables)
                    if isinstance(request_def.body, dict)
                    else {}
                )
                if rendered_form:
                    field_files = []
                    for field, field_value in rendered_form.items():
                        if isinstance(field_value, str):
                            text_value = field_value
                        elif isinstance(field_value, (dict, list)):
                            text_value = json.dumps(field_value, ensure_ascii=False)
                        else:
                            text_value = "" if field_value is None else str(field_value)
                        field_files.append((str(field), (None, text_value)))
                    kwargs["files"] = field_files
                    return rendered_form
                return None
            return rendered_form if "rendered_form" in locals() else None

        # 表单 urlencoded
        if self._is_form_urlencoded(request_def.headers):
            if request_def.body is not None:
                rendered_data = self._render_obj(request_def.body, variables)
                kwargs["data"] = rendered_data
                return rendered_data
            return None

        if request_def.body is not None:
            rendered_body = self._render_obj(request_def.body, variables)
            if self._should_send_raw_text(rendered_body, kwargs.get("headers")):
                kwargs["content"] = (
                    rendered_body
                    if isinstance(rendered_body, str)
                    else json.dumps(rendered_body, ensure_ascii=False)
                )
            else:
                kwargs["json"] = rendered_body
            return rendered_body
        return None

    @staticmethod
    def _convert_files(files: list[dict]) -> list:
        """将文件字典列表转为 httpx 接受的 files 格式.

        每项：{"field": "upload", "filename": "a.txt", "content": "...", "content_type": "text/plain"}
        """
        converted = []
        for f in files:
            field = f.get("field") or f.get("name")
            if not field:
                continue
            filename = f.get("filename", "file")
            content = f.get("content", "")
            encoded = f.get("content_base64")
            if encoded:
                try:
                    content = base64.b64decode(encoded)
                except (ValueError, TypeError):
                    content = ""
            content_type = f.get("content_type")
            if content_type:
                converted.append((field, (filename, content, content_type)))
            else:
                converted.append((field, (filename, content)))
        return converted

    @staticmethod
    def _is_form_urlencoded(headers: dict[str, str]) -> bool:
        for key, value in (headers or {}).items():
            if key.lower() == "content-type":
                return "application/x-www-form-urlencoded" in value.lower()
        return False

    @staticmethod
    def _get_content_type(headers: dict | None) -> str:
        for key, value in (headers or {}).items():
            if str(key).lower() == "content-type":
                return str(value or "").lower()
        return ""

    @classmethod
    def _should_send_raw_text(cls, body: Any, headers: dict | None) -> bool:
        """判断是否以原文发送请求体（httpx content=，不再做 json.dumps 二次编码）.

        - body 为字符串时始终按原文发送（保留 {{变量}} 渲染结果与原始换行，不额外包引号）；
        - Content-Type 显式为非 JSON 类型（如 text/plain、application/xml）时，非字符串 body 也序列化为原文发送。
        """
        if isinstance(body, str):
            return True
        content_type = cls._get_content_type(headers)
        return bool(
            content_type
            and "json" not in content_type
            and not content_type.startswith("multipart/")
        )

    # ---------------- 响应构建 ----------------
    _TEXT_CONTENT_TYPES = (
        "application/json",
        "application/xml",
        "application/javascript",
        "application/x-www-form-urlencoded",
        "application/graphql",
        "application/yaml",
        "application/x-yaml",
    )

    @classmethod
    def _is_textual_response(
        cls,
        resp: httpx.Response,
        content: bytes | None = None,
    ) -> bool:
        content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
        if content_type.startswith("text/"):
            return True
        if any(hint in content_type for hint in cls._TEXT_CONTENT_TYPES):
            return True
        if content_type.endswith(("+json", "+xml", "+yaml")):
            return True
        if not content_type:
            raw = resp.content if content is None else content
            try:
                raw.decode("utf-8")
            except UnicodeDecodeError:
                return False
            return True
        return False

    @staticmethod
    def _clean_filename(raw: str) -> str:
        """解码并清理文件名，避免把 URL 编码或路径直接展示给用户."""
        name = unquote(raw.strip().strip('"')).replace("\\", "/").rsplit("/", 1)[-1]
        name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip()
        if not name:
            return "response.bin"
        if len(name) > 180:
            stem, dot, extension = name.rpartition(".")
            name = (
                f"{stem[:150]}...{dot}{extension}"
                if dot and len(extension) <= 12
                else f"{name[:177]}..."
            )
        return name

    @staticmethod
    def _response_filename(resp: httpx.Response) -> str:
        disposition = resp.headers.get("content-disposition") or ""
        match = re.search(r"filename\*=UTF-8''([^;]+)", disposition, re.IGNORECASE)
        if match:
            return RequestBuilder._clean_filename(match.group(1))
        match = re.search(r'filename="?([^";]+)"?', disposition, re.IGNORECASE)
        if match:
            return RequestBuilder._clean_filename(match.group(1))
        return "response.bin"

    @staticmethod
    def _infer_binary_metadata(
        resp: httpx.Response, content: bytes
    ) -> tuple[str, str]:
        content_type = (resp.headers.get("content-type") or "").split(";")[0].strip()
        filename = RequestBuilder._response_filename(resp)
        extension = ""
        sniff = content[:65536]
        if b"xl/workbook.xml" in sniff:
            extension, inferred_type = ".xlsx", (
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
        elif b"word/document.xml" in sniff:
            extension, inferred_type = ".docx", (
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            )
        elif sniff.startswith(b"%PDF"):
            extension, inferred_type = ".pdf", "application/pdf"
        elif sniff.startswith(b"PK\x03\x04"):
            extension, inferred_type = ".zip", "application/zip"
        else:
            inferred_type = ""
        if extension and filename == "response.bin":
            path_name = urlsplit(str(resp.request.url)).path.rstrip("/").split("/")[-1]
            filename = RequestBuilder._clean_filename(
                f"{unquote(path_name) or 'response'}{extension}"
            )
        if not content_type or content_type == "application/octet-stream":
            content_type = inferred_type or content_type or "application/octet-stream"
        return filename, content_type

    @staticmethod
    def _parse_nested_json_body(body: Any) -> Any:
        """还原被服务端二次序列化成 JSON 字符串的对象/数组。"""
        if not isinstance(body, str):
            return body
        candidate = body.strip()
        if not candidate.startswith(("{", "[")):
            return body
        try:
            parsed = json.loads(candidate)
        except (TypeError, ValueError):
            return body
        return parsed if isinstance(parsed, (dict, list)) else body

    @classmethod
    def _build_response(
        cls,
        resp: httpx.Response,
        elapsed: float,
        content: bytes | None = None,
    ) -> ResponseData:
        raw = resp.content if content is None else content
        if not cls._is_textual_response(resp, raw):
            filename, content_type = cls._infer_binary_metadata(resp, raw)
            body: Any = {
                "__binary__": True,
                "content_type": content_type,
                "filename": filename,
                "size": len(raw),
                "base64": base64.b64encode(raw).decode("ascii"),
            }
            text = ""
        else:
            encoding = resp.encoding or "utf-8"
            try:
                text = raw.decode(encoding)
            except (LookupError, UnicodeDecodeError):
                text = raw.decode("utf-8", errors="replace")
            # 优先按 JSON 解析 body，失败则保留原始文本
            try:
                body = cls._parse_nested_json_body(json.loads(text))
            except Exception:
                body = text
        return ResponseData(
            status_code=resp.status_code,
            headers=dict(resp.headers),
            body=body,
            elapsed=elapsed,
            text=text,
        )

    # ---------------- 模板渲染 ----------------
    @classmethod
    def _render_url(cls, value: str, variables: dict) -> str:
        """渲染 URL 并规范化路径.

        变量值常带前导/尾随斜杠（如 contentContext=/gateway），与模板中的 "/" 叠加后
        会产生 "//gateway" 这类路径，网关通常会路由失败。
        """
        if not isinstance(value, str):
            return value
        rendered = cls._render_str(value, variables)
        rendered = cls._render_path_variables(rendered, variables)
        return cls._collapse_path_slashes(rendered)

    @staticmethod
    def _url_path_end(url: str) -> int:
        """路径变量只可能出现在查询参数和锚点之前."""
        positions = [pos for sep in "?#" if (pos := url.find(sep)) >= 0]
        return min(positions, default=len(url))

    @classmethod
    def _render_path_variables(cls, url: str, variables: dict) -> str:
        end = cls._url_path_end(url)
        path, suffix = url[:end], url[end:]

        def repl(match: re.Match) -> str:
            name = match.group("colon") or match.group("brace")
            value = variables.get(name)
            if value is not None and str(value).strip():
                return "/" + quote(str(value), safe="")
            return match.group(0)

        return _PATH_VAR_PATTERN.sub(repl, path) + suffix

    @classmethod
    def _find_unresolved_path_variables(cls, url: str) -> list[str]:
        path = url[:cls._url_path_end(url)]
        names = (
            match.group("colon") or match.group("brace")
            for match in _PATH_VAR_PATTERN.finditer(path)
        )
        return list(dict.fromkeys(names))

    @staticmethod
    def _collapse_path_slashes(url: str) -> str:
        """合并 URL 路径中的重复斜杠，保留 scheme:// 与查询参数原样."""
        if "://" not in url:
            return re.sub(r"/{2,}", "/", url)
        parts = urlsplit(url)
        path = re.sub(r"/{2,}", "/", parts.path)
        return urlunsplit((parts.scheme, parts.netloc, path, parts.query, parts.fragment))

    @classmethod
    def _render_str(cls, value: str, variables: dict) -> str:
        if not isinstance(value, str):
            return value

        def repl(match: re.Match) -> str:
            key = match.group(1)
            if key in variables and variables[key] is not None:
                return str(variables[key])
            # 未知变量（或值为 None）保持原样，避免把 None 渲染成 "None" 字符串
            return match.group(0)

        return _VAR_PATTERN.sub(repl, value)

    @classmethod
    def _find_unresolved_variables(cls, obj: Any) -> list[str]:
        """递归收集渲染后仍残留的 {{var}} 占位符名称."""
        found: list[str] = []

        def walk(value: Any) -> None:
            if isinstance(value, str):
                for match in _VAR_PATTERN.finditer(value):
                    found.append(match.group(1))
            elif isinstance(value, dict):
                for key, item in value.items():
                    walk(key)
                    walk(item)
            elif isinstance(value, (list, tuple)):
                for item in value:
                    walk(item)

        walk(obj)
        return list(dict.fromkeys(found))

    @staticmethod
    def _merge_query_into_url(url: str, params: dict[str, Any]) -> str:
        """把 params 合并进 URL 自身的 query 字符串.

        - params 中的键覆盖 URL 同名键（params 的同名键移除后再追加，保留列表/多值）；
        - 未在 params 中出现的 URL query 键与重复键原样保留；
        - 不做整串编码归一化，避免破坏原 URL 中已有的转义或参数顺序。
        """
        if not params:
            return url

        parts = urlsplit(url)
        existing_pairs = [
            (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        ]
        override_keys = {str(k) for k in params}
        merged_items: list[tuple[str, Any]] = [
            (k, v) for k, v in existing_pairs if k not in override_keys
        ]
        # 编码规则对齐 httpx.QueryParams（列表/元组展开多值、bool 小写、None 空串）
        merged_items.extend(httpx.QueryParams(params).multi_items())
        new_query = urlencode(merged_items, doseq=True)
        return urlunsplit(
            (parts.scheme, parts.netloc, parts.path, new_query, parts.fragment)
        )

    @classmethod
    def _render_mapping(cls, mapping: dict | None, variables: dict) -> dict:
        if not mapping:
            return {}
        return {k: cls._render_obj(v, variables) for k, v in mapping.items()}

    @classmethod
    def _render_obj(cls, obj: Any, variables: dict) -> Any:
        if isinstance(obj, str):
            # 整体恰好是单个 {{var}} 且变量值为数值/布尔时保留原始 JSON 类型，
            # 仅在嵌入更长字符串（如 "id-{{qty}}"）时按字符串拼接。
            full = _VAR_PATTERN.fullmatch(obj.strip())
            if full:
                key = full.group(1)
                if key in variables:
                    raw = variables[key]
                    if raw is not None and isinstance(raw, (int, float, bool)):
                        return raw
            return cls._render_str(obj, variables)
        if isinstance(obj, dict):
            return {k: cls._render_obj(v, variables) for k, v in obj.items()}
        if isinstance(obj, list):
            return [cls._render_obj(v, variables) for v in obj]
        return obj
