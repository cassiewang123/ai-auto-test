"""DAG 工作流真实执行引擎.

按拓扑顺序逐节点执行，并如实记录状态 / 耗时 / 错误：

- ``test_case`` / ``api_case``：加载并真实执行已存在的测试用例（含环境 Cookie / base_url / 内网放行）；
  用例不存在、无权限或断言失败均判 failed。
- ``http_request`` / ``http`` / ``api``：真实发出 HTTP 请求（默认状态码须 < 400）。
- ``delay`` / ``wait``：真实等待（上限 10 秒）。
- ``condition`` / ``assert``：基于上下文变量判断，不成立判 failed。
- ``set_variable``：写入上下文变量。
- 其它类型：判 failed（不再假装成功）。

任一前置节点非 ``succeeded`` 时，下游节点标记 ``skipped``；节点配置
``run_on_upstream_failure=true`` 时仍会执行。
"""
from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

from sqlalchemy.orm import Session

from app.models.user import User
from app.services.security.data_redaction import redact_sensitive_data

MAX_DELAY_SECONDS = 10.0
_OUTPUT_TEXT_LIMIT = 2000

_CASE_TYPES = {"test_case", "api_case"}
_HTTP_TYPES = {"http_request", "http", "api"}
_DELAY_TYPES = {"delay", "wait"}
_CONDITION_TYPES = {"condition", "assert"}


def _node_config(node: dict[str, Any]) -> dict[str, Any]:
    cfg = node.get("config")
    merged: dict[str, Any] = dict(cfg) if isinstance(cfg, dict) else {}
    for key, value in node.items():
        if key not in {"id", "type", "config", "label", "position", "data"}:
            merged.setdefault(key, value)
    data = node.get("data")
    if isinstance(data, dict):
        for key, value in data.items():
            merged.setdefault(key, value)
    return merged


def _predecessors(edges: list[dict[str, Any]]) -> dict[str, list[str]]:
    preds: dict[str, list[str]] = {}
    for edge in edges or []:
        src = edge.get("source") or edge.get("from")
        tgt = edge.get("target") or edge.get("to")
        if src and tgt:
            preds.setdefault(tgt, []).append(src)
    return preds


def _snapshot_result_to_output(result: dict[str, Any]) -> tuple[bool, dict[str, Any], str | None]:
    status = result.get("status")
    output = {
        "http_status": result.get("status_code"),
        "method": result.get("method"),
        "url": result.get("url"),
        "case_status": status,
        "case_duration": result.get("duration"),
    }
    error = result.get("error")
    if status == "passed":
        return True, output, None
    return False, output, error or f"执行结果为 {status}"


def _run_case_node(
    db: Session, current_user: User, cfg: dict[str, Any], ctx: dict[str, Any]
) -> tuple[bool, dict[str, Any], str | None]:
    from app.api.v1.execution import _build_cookie_header
    from app.api.v1.scheduled_tasks import _execute_single_snapshot
    from app.models import TestCase
    from app.schemas.execution import RequestDefinition
    from app.services.execution.variables import (
        case_timeout,
        load_case_variables,
        load_environment_context,
    )
    from app.services.project_access import ensure_resource_role
    from app.services.url_resolver import resolve_request_url

    case_id = cfg.get("test_case_id") or cfg.get("case_id")
    if not case_id:
        return False, {}, "节点缺少 test_case_id"
    case = db.get(TestCase, case_id)
    if not case:
        return False, {}, f"测试用例不存在: {case_id}"
    ensure_resource_role(db, current_user, case, "tester", owner_field=None)

    variables = load_case_variables(db, case)
    env_vars, env_cookies, base_url, allow_private = load_environment_context(
        db, case, cfg.get("environment_id")
    )
    variables.update(env_vars)
    variables.update(ctx)
    headers = dict(case.headers or {})
    if env_cookies:
        headers = _build_cookie_header(env_cookies, headers)
    resolved_url = resolve_request_url(case.url, base_url, variables)
    request_def = RequestDefinition(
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
    result = _execute_single_snapshot(
        {
            "case_id": case.id,
            "title": case.title,
            "method": case.method,
            "url": resolved_url,
            "request_def": request_def,
            "assertions": assertions,
            "variables": variables,
            "allow_private": bool(allow_private),
        }
    )
    ok, output, err = _snapshot_result_to_output(result)
    output["case_id"] = case.id
    output["title"] = case.title
    return ok, output, err


def _run_http_node(
    db: Session, cfg: dict[str, Any], ctx: dict[str, Any]
) -> tuple[bool, dict[str, Any], str | None]:
    from app.api.v1.execution import _build_cookie_header
    from app.api.v1.scheduled_tasks import _execute_single_snapshot
    from app.schemas.execution import RequestDefinition
    from app.services.execution.variables import load_environment_context
    from app.services.url_resolver import resolve_request_url

    raw_url = cfg.get("url")
    if not raw_url or not isinstance(raw_url, str):
        return False, {}, "http_request 节点缺少 url"
    method = str(cfg.get("method") or "GET").upper()
    env_ref = SimpleNamespace(environment_id=cfg.get("environment_id"))
    env_vars, env_cookies, base_url, allow_private = load_environment_context(db, env_ref)
    variables = {**env_vars, **ctx}
    headers = {str(k): str(v) for k, v in (cfg.get("headers") or {}).items()}
    if env_cookies:
        headers = _build_cookie_header(env_cookies, headers)
    resolved_url = resolve_request_url(raw_url, base_url, variables)
    assertions = list(cfg.get("assertions") or [])
    expected_status = cfg.get("expected_status")
    if expected_status is not None and not assertions:
        assertions = [
            {
                "assertion_type": "status_code",
                "operator": "eq",
                "expected": expected_status,
            }
        ]
    timeout = float(cfg.get("timeout") or 30)
    request_def = RequestDefinition(
        method=method,
        url=resolved_url,
        headers=headers,
        params=dict(cfg.get("params") or {}),
        body=cfg.get("body"),
        timeout=min(max(timeout, 1.0), 120.0),
    )
    result = _execute_single_snapshot(
        {
            "case_id": "",
            "title": cfg.get("name") or resolved_url,
            "method": method,
            "url": resolved_url,
            "request_def": request_def,
            "assertions": assertions,
            "variables": variables,
            "allow_private": bool(allow_private),
        }
    )
    return _snapshot_result_to_output(result)


def _run_delay_node(cfg: dict[str, Any]) -> tuple[bool, dict[str, Any], str | None]:
    try:
        seconds = float(cfg.get("seconds", cfg.get("duration", 1)))
    except (TypeError, ValueError):
        return False, {}, "delay 节点 seconds 必须是数字"
    seconds = min(max(seconds, 0.0), MAX_DELAY_SECONDS)
    time.sleep(seconds)
    return True, {"slept_seconds": seconds}, None


def _run_condition_node(
    cfg: dict[str, Any], ctx: dict[str, Any]
) -> tuple[bool, dict[str, Any], str | None]:
    variable = cfg.get("variable")
    if not variable:
        return False, {}, "condition 节点缺少 variable"
    op = str(cfg.get("operator") or "eq").lower()
    expected = cfg.get("value", cfg.get("expected"))
    exists = variable in ctx
    actual = ctx.get(variable)
    try:
        if op == "exists":
            passed = exists
        elif op == "not_exists":
            passed = not exists
        elif not exists:
            passed = False
        elif op in {"eq", "=="}:
            passed = actual == expected or str(actual) == str(expected)
        elif op in {"ne", "!="}:
            passed = not (actual == expected or str(actual) == str(expected))
        elif op == "contains":
            passed = str(expected) in str(actual)
        elif op == "gt":
            passed = float(actual) > float(expected)
        elif op == "lt":
            passed = float(actual) < float(expected)
        else:
            return False, {}, f"condition 不支持的运算符: {op}"
    except (TypeError, ValueError):
        passed = False
    output = {"variable": variable, "operator": op, "expected": expected, "actual": actual}
    if passed:
        return True, output, None
    return False, output, f"条件不成立: {variable} {op} {expected!r}（实际 {actual!r}）"


def _run_set_variable_node(
    cfg: dict[str, Any], ctx: dict[str, Any]
) -> tuple[bool, dict[str, Any], str | None]:
    updates: dict[str, Any] = {}
    if isinstance(cfg.get("variables"), dict):
        updates.update(cfg["variables"])
    if cfg.get("name"):
        updates[str(cfg["name"])] = cfg.get("value")
    if not updates:
        return False, {}, "set_variable 节点缺少 name/value 或 variables"
    ctx.update(updates)
    return True, {"set": sorted(updates)}, None


def _dispatch(
    db: Session,
    current_user: User,
    node_type: str,
    cfg: dict[str, Any],
    ctx: dict[str, Any],
) -> tuple[bool, dict[str, Any], str | None]:
    if node_type in _CASE_TYPES:
        return _run_case_node(db, current_user, cfg, ctx)
    if node_type in _HTTP_TYPES:
        return _run_http_node(db, cfg, ctx)
    if node_type in _DELAY_TYPES:
        return _run_delay_node(cfg)
    if node_type in _CONDITION_TYPES:
        return _run_condition_node(cfg, ctx)
    if node_type == "set_variable":
        return _run_set_variable_node(cfg, ctx)
    return False, {}, f"不支持的节点类型: {node_type}"


def run_nodes(
    db: Session,
    ordered_nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    context: dict[str, Any] | None,
    current_user: User,
) -> tuple[list[dict[str, Any]], str | None]:
    """按拓扑顺序真实执行节点，返回 (节点结果, 失败摘要；全部成功则为 None)."""
    ctx: dict[str, Any] = dict(context or {})
    preds = _predecessors(edges)
    status_by_id: dict[str, str] = {}
    results: list[dict[str, Any]] = []
    failed_ids: list[str] = []
    skipped_ids: list[str] = []

    for node in ordered_nodes:
        node_id = str(node.get("id"))
        node_type = str(node.get("type") or "unknown")
        cfg = _node_config(node)
        record: dict[str, Any] = {
            "node_id": node_id,
            "node_type": node_type,
            "status": "failed",
            "duration_ms": 0,
            "error": None,
            "output": None,
        }

        upstream = preds.get(node_id, [])
        blocked = [p for p in upstream if status_by_id.get(p) != "succeeded"]
        if blocked and not cfg.get("run_on_upstream_failure"):
            record["status"] = "skipped"
            record["error"] = f"上游节点未成功: {', '.join(blocked)}"
            skipped_ids.append(node_id)
        else:
            started = time.perf_counter()
            try:
                ok, output, err = _dispatch(db, current_user, node_type, cfg, ctx)
            except Exception as exc:  # noqa: BLE001 - 单节点异常不应中断整个工作流
                ok, output, err = False, {}, f"{type(exc).__name__}: {exc}"
            record["duration_ms"] = int((time.perf_counter() - started) * 1000)
            record["status"] = "succeeded" if ok else "failed"
            record["error"] = err
            record["output"] = redact_sensitive_data(output) if output else None
            if not ok:
                failed_ids.append(node_id)
        status_by_id[node_id] = record["status"]
        results.append(record)

    if failed_ids or skipped_ids:
        parts = []
        if failed_ids:
            parts.append(f"{len(failed_ids)} 个节点失败（{', '.join(failed_ids)}）")
        if skipped_ids:
            parts.append(f"{len(skipped_ids)} 个节点因上游失败被跳过（{', '.join(skipped_ids)}）")
        return results, "工作流执行失败：" + "；".join(parts)
    return results, None
