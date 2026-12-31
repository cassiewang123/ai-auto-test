"""契约校验与差异对比：路径模板匹配、请求/响应体 schema 校验、字段级破坏性变更检测.

仅依赖标准库与 jsonschema；支持本地 ``$ref``（``#/components/...``、``#/definitions/...``）。
"""
from __future__ import annotations

import re
from typing import Any

from jsonschema import Draft7Validator

HTTP_METHODS = ("get", "put", "post", "delete", "options", "head", "patch", "trace")
_MAX_DEPTH = 8
_MAX_SCHEMA_ISSUES = 20
_INT_RE = re.compile(r"^-?\d+$")
_NUM_RE = re.compile(r"^-?\d+(\.\d+)?$")


# ---------------------------------------------------------------------------
# $ref 解析
# ---------------------------------------------------------------------------
def deref(spec: dict[str, Any], obj: Any) -> Any:
    """解析对象顶层的本地 $ref（最多 10 层，防环）；非本地引用原样返回."""
    seen = 0
    while isinstance(obj, dict) and isinstance(obj.get("$ref"), str) and seen < 10:
        ref = obj["$ref"]
        if not ref.startswith("#/"):
            return obj
        node: Any = spec
        for part in ref[2:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            if isinstance(node, dict) and part in node:
                node = node[part]
            else:
                return {}
        obj = node
        seen += 1
    return obj


def _json_schema_of(spec: dict[str, Any], container: Any) -> dict[str, Any] | None:
    """从 requestBody / response 对象取 JSON schema（OpenAPI 3 content 或 Swagger 2 schema）."""
    container = deref(spec, container)
    if not isinstance(container, dict):
        return None
    content = container.get("content")
    if isinstance(content, dict) and content:
        media = None
        for key, value in content.items():
            if "json" in key.lower():
                media = value
                break
        if media is None:
            media = next(iter(content.values()))
        if isinstance(media, dict) and isinstance(media.get("schema"), dict):
            return media["schema"]
        return None
    schema = container.get("schema")
    return schema if isinstance(schema, dict) else None


# ---------------------------------------------------------------------------
# 路径匹配
# ---------------------------------------------------------------------------
def match_openapi_path(
    paths: dict[str, Any], raw_path: str
) -> tuple[str, dict[str, str]] | None:
    """将实际路径匹配到契约路径模板，返回 (模板路径, {路径参数名: 实际值})."""
    path = (raw_path or "").split("?", 1)[0].split("#", 1)[0]
    if len(path) > 1:
        path = path.rstrip("/")
    if path in paths:
        return path, {}
    actual = [s for s in path.split("/")]
    best: tuple[int, str, dict[str, str]] | None = None
    for template in paths:
        tpl_clean = template.rstrip("/") if len(template) > 1 else template
        tpl_segments = tpl_clean.split("/")
        if len(tpl_segments) != len(actual):
            continue
        params: dict[str, str] = {}
        ok = True
        for tpl_seg, act_seg in zip(tpl_segments, actual, strict=True):
            m = re.fullmatch(r"\{([^}/]+)\}", tpl_seg)
            if m:
                if not act_seg:
                    ok = False
                    break
                params[m.group(1)] = act_seg
            elif tpl_seg != act_seg:
                ok = False
                break
        if not ok:
            continue
        if best is None or len(params) < best[0]:
            best = (len(params), template, params)
    if best is None:
        return None
    return best[1], best[2]


def _collect_parameters(
    spec: dict[str, Any], path_item: dict[str, Any], operation: dict[str, Any]
) -> dict[tuple[str, str], dict[str, Any]]:
    """合并路径级与操作级参数，键为 (in, name)."""
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for source in (path_item.get("parameters"), operation.get("parameters")):
        for raw in source or []:
            param = deref(spec, raw)
            if isinstance(param, dict) and param.get("name") and param.get("in"):
                merged[(str(param["in"]), str(param["name"]))] = param
    return merged


def _param_type(spec: dict[str, Any], param: dict[str, Any]) -> str | None:
    schema = deref(spec, param.get("schema")) if isinstance(param.get("schema"), dict) else None
    if isinstance(schema, dict) and schema.get("type"):
        return str(schema["type"])
    if param.get("type"):
        return str(param["type"])
    return None


def _check_path_param(
    spec: dict[str, Any], param: dict[str, Any], value: str
) -> str | None:
    ptype = _param_type(spec, param)
    schema = deref(spec, param.get("schema")) if isinstance(param.get("schema"), dict) else {}
    enum = schema.get("enum") if isinstance(schema, dict) else None
    if ptype == "integer" and not _INT_RE.fullmatch(value):
        return f"路径参数 {param['name']}={value!r} 应为 integer"
    if ptype == "number" and not _NUM_RE.fullmatch(value):
        return f"路径参数 {param['name']}={value!r} 应为 number"
    if ptype == "boolean" and value.lower() not in {"true", "false"}:
        return f"路径参数 {param['name']}={value!r} 应为 boolean"
    if isinstance(enum, list) and enum and value not in {str(e) for e in enum}:
        return f"路径参数 {param['name']}={value!r} 不在枚举 {enum} 内"
    return None


# ---------------------------------------------------------------------------
# 响应定义选择与 schema 校验
# ---------------------------------------------------------------------------
def _pick_response(
    responses: dict[str, Any], status_code: int
) -> tuple[str | None, Any]:
    code_key = str(status_code)
    if code_key in responses:
        return code_key, responses[code_key]
    for wildcard in (f"{status_code // 100}XX", f"{status_code // 100}xx"):
        if wildcard in responses:
            return wildcard, responses[wildcard]
    if "default" in responses:
        return "default", responses["default"]
    return None, None


def _json_pointer(path_parts: list[Any]) -> str:
    out = "$"
    for part in path_parts:
        out += f"[{part}]" if isinstance(part, int) else f".{part}"
    return out


def _schema_errors(
    spec: dict[str, Any], schema: dict[str, Any], instance: Any
) -> list[tuple[str, str]]:
    wrapper = dict(schema)
    if "components" in spec:
        wrapper.setdefault("components", spec["components"])
    if "definitions" in spec:
        wrapper.setdefault("definitions", spec["definitions"])
    try:
        validator = Draft7Validator(wrapper)
        errors = sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))
    except Exception as exc:  # noqa: BLE001 - 非法 schema 不应导致 500
        return [("$", f"契约 schema 无法解析: {exc}")]
    return [(_json_pointer(list(e.absolute_path)), e.message) for e in errors[:_MAX_SCHEMA_ISSUES]]


def validate_against_spec(
    spec: dict[str, Any] | None,
    *,
    method: str,
    path: str,
    status_code: int | None,
    request_body: Any,
    response_body: Any,
) -> tuple[bool, list[dict[str, Any]]]:
    """校验实际请求/响应是否符合契约，返回 (是否通过, 问题列表)."""
    issues: list[dict[str, Any]] = []
    spec = spec or {}
    paths = spec.get("paths", {}) or {}
    matched = match_openapi_path(paths, path)
    if matched is None:
        return False, [{"type": "path_not_found", "message": f"路径 {path} 未在契约中定义"}]
    template, path_values = matched
    path_item = deref(spec, paths.get(template)) or {}
    operation = deref(spec, path_item.get(method.lower()))
    if not operation or not isinstance(operation, dict):
        return False, [
            {
                "type": "method_not_found",
                "message": f"方法 {method} 未在契约路径 {template} 中定义",
            }
        ]

    # 路径参数类型
    params = _collect_parameters(spec, path_item, operation)
    for name, value in path_values.items():
        param = params.get(("path", name))
        if param is None:
            continue
        err = _check_path_param(spec, param, value)
        if err:
            issues.append({"type": "path_param_invalid", "message": err, "param": name})

    # 请求体
    request_body_def = deref(spec, operation.get("requestBody"))
    req_schema = _json_schema_of(spec, request_body_def) if request_body_def else None
    if isinstance(request_body_def, dict):
        if request_body is None:
            if request_body_def.get("required"):
                issues.append(
                    {"type": "request_body_missing", "message": "契约要求必填请求体，但实际未提供"}
                )
        elif req_schema is not None:
            for ptr, msg in _schema_errors(spec, req_schema, request_body):
                issues.append(
                    {"type": "request_body_invalid", "message": f"请求体 {ptr}: {msg}", "path": ptr}
                )

    # 响应状态码与响应体
    responses = operation.get("responses", {}) or {}
    chosen_key: str | None = None
    chosen: Any = None
    if status_code is not None and responses:
        chosen_key, chosen = _pick_response(responses, status_code)
        if chosen_key is None:
            issues.append(
                {
                    "type": "status_code_not_defined",
                    "message": f"状态码 {status_code} 未在契约中定义",
                }
            )
    elif status_code is None and responses:
        for key in sorted(responses):
            if str(key).startswith("2"):
                chosen_key, chosen = key, responses[key]
                break

    if chosen is not None:
        resp_schema = _json_schema_of(spec, chosen)
        if resp_schema is not None:
            if response_body is None:
                if status_code is not None:
                    issues.append(
                        {
                            "type": "response_body_missing",
                            "message": f"契约为状态码 {chosen_key} 定义了响应体，但实际响应体为空",
                        }
                    )
            else:
                for ptr, msg in _schema_errors(spec, resp_schema, response_body):
                    issues.append(
                        {
                            "type": "response_body_invalid",
                            "message": f"响应体 {ptr}: {msg}",
                            "path": ptr,
                        }
                    )
    return len(issues) == 0, issues


# ---------------------------------------------------------------------------
# 差异对比
# ---------------------------------------------------------------------------
def _schema_type(spec: dict[str, Any], schema: Any) -> str | None:
    schema = deref(spec, schema)
    if not isinstance(schema, dict):
        return None
    if schema.get("type"):
        return str(schema["type"])
    if "properties" in schema:
        return "object"
    if "items" in schema:
        return "array"
    return None


def _diff_schema(
    old_spec: dict[str, Any],
    new_spec: dict[str, Any],
    old: Any,
    new: Any,
    *,
    pointer: str,
    direction: str,  # "request" | "response"
    ctx: dict[str, Any],
    breaking: list[dict[str, Any]],
    non_breaking: list[dict[str, Any]],
    depth: int = 0,
) -> None:
    if depth > _MAX_DEPTH:
        return
    old = deref(old_spec, old)
    new = deref(new_spec, new)
    if not isinstance(old, dict) or not isinstance(new, dict):
        return
    old_type = _schema_type(old_spec, old)
    new_type = _schema_type(new_spec, new)
    if old_type and new_type and old_type != new_type:
        breaking.append(
            {
                "type": f"{direction}_field_type_changed",
                **ctx,
                "location": pointer,
                "from": old_type,
                "to": new_type,
            }
        )
        return

    if (old_type or new_type) == "array":
        _diff_schema(
            old_spec, new_spec, old.get("items"), new.get("items"),
            pointer=f"{pointer}[]", direction=direction, ctx=ctx,
            breaking=breaking, non_breaking=non_breaking, depth=depth + 1,
        )
        return

    old_props = old.get("properties") or {}
    new_props = new.get("properties") or {}
    if not isinstance(old_props, dict) or not isinstance(new_props, dict):
        return
    old_required = set(old.get("required") or [])
    new_required = set(new.get("required") or [])

    for name in old_props:
        if name not in new_props:
            breaking.append(
                {
                    "type": f"{direction}_field_removed",
                    **ctx,
                    "location": f"{pointer}.{name}",
                    "field": name,
                }
            )
    for name in new_props:
        if name not in old_props:
            if direction == "request" and name in new_required:
                breaking.append(
                    {
                        "type": "request_field_required_added",
                        **ctx,
                        "location": f"{pointer}.{name}",
                        "field": name,
                    }
                )
            else:
                non_breaking.append(
                    {
                        "type": f"{direction}_field_added",
                        **ctx,
                        "location": f"{pointer}.{name}",
                        "field": name,
                    }
                )
            continue
        if direction == "request" and name in new_required and name not in old_required:
            breaking.append(
                {
                    "type": "request_field_became_required",
                    **ctx,
                    "location": f"{pointer}.{name}",
                    "field": name,
                }
            )
        _diff_schema(
            old_spec, new_spec, old_props[name], new_props[name],
            pointer=f"{pointer}.{name}", direction=direction, ctx=ctx,
            breaking=breaking, non_breaking=non_breaking, depth=depth + 1,
        )


def _diff_operation(
    old_spec: dict[str, Any],
    new_spec: dict[str, Any],
    path: str,
    method: str,
    old_item: dict[str, Any],
    new_item: dict[str, Any],
    old_op: dict[str, Any],
    new_op: dict[str, Any],
    breaking: list[dict[str, Any]],
    non_breaking: list[dict[str, Any]],
) -> None:
    ctx = {"path": path, "method": method}

    # 参数
    old_params = _collect_parameters(old_spec, old_item, old_op)
    new_params = _collect_parameters(new_spec, new_item, new_op)
    for key, old_p in old_params.items():
        loc, name = key
        if key not in new_params:
            breaking.append(
                {"type": "parameter_removed", **ctx, "name": name, "location": loc}
            )
            continue
        new_p = new_params[key]
        if not old_p.get("required") and new_p.get("required"):
            breaking.append(
                {"type": "parameter_became_required", **ctx, "name": name, "location": loc}
            )
        old_t, new_t = _param_type(old_spec, old_p), _param_type(new_spec, new_p)
        if old_t and new_t and old_t != new_t:
            breaking.append(
                {
                    "type": "parameter_type_changed",
                    **ctx, "name": name, "location": loc, "from": old_t, "to": new_t,
                }
            )
    for key, new_p in new_params.items():
        if key in old_params:
            continue
        loc, name = key
        if new_p.get("required"):
            breaking.append(
                {"type": "required_parameter_added", **ctx, "name": name, "location": loc}
            )
        else:
            non_breaking.append(
                {"type": "parameter_added", **ctx, "name": name, "location": loc}
            )

    # 请求体
    old_rb = deref(old_spec, old_op.get("requestBody"))
    new_rb = deref(new_spec, new_op.get("requestBody"))
    if isinstance(new_rb, dict) and new_rb.get("required"):
        if not (isinstance(old_rb, dict) and old_rb.get("required")):
            breaking.append({"type": "request_body_became_required", **ctx})
    if isinstance(old_rb, dict) and isinstance(new_rb, dict):
        _diff_schema(
            old_spec, new_spec,
            _json_schema_of(old_spec, old_rb), _json_schema_of(new_spec, new_rb),
            pointer="$.requestBody", direction="request", ctx=ctx,
            breaking=breaking, non_breaking=non_breaking,
        )
    elif isinstance(old_rb, dict) and new_rb is None:
        non_breaking.append({"type": "request_body_removed", **ctx})

    # 响应
    old_resp = old_op.get("responses", {}) or {}
    new_resp = new_op.get("responses", {}) or {}
    for code in old_resp:
        if code not in new_resp:
            breaking.append({"type": "response_removed", **ctx, "status_code": str(code)})
            continue
        _diff_schema(
            old_spec, new_spec,
            _json_schema_of(old_spec, old_resp[code]), _json_schema_of(new_spec, new_resp[code]),
            pointer=f"$.responses[{code}]", direction="response",
            ctx={**ctx, "status_code": str(code)},
            breaking=breaking, non_breaking=non_breaking,
        )
    for code in new_resp:
        if code not in old_resp:
            non_breaking.append({"type": "response_added", **ctx, "status_code": str(code)})


def compute_diff(
    from_spec: dict[str, Any] | None,
    to_spec: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """对比两个 OpenAPI spec，返回 (破坏性变更, 非破坏性变更).

    破坏性：删除路径/方法、删除参数、新增必填参数、参数变必填/类型变更、
    请求体变必填、请求/响应字段删除或类型变更、新增必填请求字段、响应状态码被删除。
    非破坏性：新增路径/方法/可选参数/响应状态码/字段。
    """
    breaking: list[dict[str, Any]] = []
    non_breaking: list[dict[str, Any]] = []
    old_spec = from_spec or {}
    new_spec = to_spec or {}
    from_paths = old_spec.get("paths", {}) or {}
    to_paths = new_spec.get("paths", {}) or {}

    for path, old_item_raw in from_paths.items():
        if path not in to_paths:
            breaking.append({"type": "path_removed", "path": path})
            continue
        old_item = deref(old_spec, old_item_raw) or {}
        new_item = deref(new_spec, to_paths[path]) or {}
        for method in old_item:
            if method.lower() not in HTTP_METHODS:
                continue
            if method not in new_item:
                breaking.append({"type": "method_removed", "path": path, "method": method})
                continue
            old_op = deref(old_spec, old_item[method])
            new_op = deref(new_spec, new_item[method])
            if isinstance(old_op, dict) and isinstance(new_op, dict):
                _diff_operation(
                    old_spec, new_spec, path, method,
                    old_item, new_item, old_op, new_op, breaking, non_breaking,
                )

    for path, new_item_raw in to_paths.items():
        if path not in from_paths:
            non_breaking.append({"type": "path_added", "path": path})
            continue
        old_item = deref(old_spec, from_paths[path]) or {}
        new_item = deref(new_spec, new_item_raw) or {}
        for method in new_item:
            if method.lower() in HTTP_METHODS and method not in old_item:
                non_breaking.append({"type": "method_added", "path": path, "method": method})

    return breaking, non_breaking
