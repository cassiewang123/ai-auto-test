"""P1-21: 变量提取未命中必须明确失败，不得写入 "None" 字符串并判过."""
from __future__ import annotations

import httpx
import pytest

from app.core.exceptions import ValidationError
from app.schemas.execution import RequestDefinition, ResponseData
from test_engine.executor import TestCaseExecutor
from test_engine.request_builder import RequestBuilder
from test_engine.variable_extractor import VariableExtractor


def _response(body):  # noqa: ANN001
    return ResponseData(status_code=200, body=body, text="")


def test_extract_detailed_flags_misses_and_hits():
    rules = [
        {"name": "token", "source": "json_path", "expression": "$.data.token"},
        {"name": "nope", "source": "json_path", "expression": "$.data.nope"},
        {"name": "weird", "source": "unknown", "expression": "x"},
    ]
    out = {v.name: v for v in VariableExtractor().extract_detailed(
        _response({"data": {"token": "abc"}}), rules)}
    assert out["token"].matched and out["token"].value == "abc"
    assert not out["nope"].matched and out["nope"].value is None and "未命中" in out["nope"].error
    assert not out["weird"].matched and "不支持" in out["weird"].error


def test_extract_legacy_behaviour_unchanged():
    rules = [{"name": "nope", "source": "json_path", "expression": "$.x"}]
    assert VariableExtractor().extract(_response({"a": 1}), rules) == {"nope": None}


def _executor(body):  # noqa: ANN001
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=body))
    return TestCaseExecutor(request_builder=RequestBuilder(transport=transport))


def test_executor_fails_case_when_extraction_misses():
    result = _executor({"data": {}}).execute(
        RequestDefinition(
            method="GET", url="https://example.test/x",
            extract_rules=[{"name": "token", "source": "json_path",
                            "expression": "$.data.token"}]),
        assertions=[],
    )
    assert result.status == "failed"
    checks = [a for a in result.assertion_results if a.assertion_type == "variable_extract"]
    assert len(checks) == 1 and checks[0].passed is False
    assert "token" in checks[0].message
    assert result.extracted_variables[0].matched is False


def test_executor_passes_when_extraction_hits():
    result = _executor({"data": {"token": "abc"}}).execute(
        RequestDefinition(
            method="GET", url="https://example.test/x",
            extract_rules=[{"name": "token", "source": "json_path",
                            "expression": "$.data.token"}]),
        assertions=[],
    )
    assert result.status == "passed"
    assert result.extracted_variables[0].value == "abc"


def test_request_builder_does_not_render_none_as_string():
    seen: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["query"] = dict(request.url.params)
        return httpx.Response(200, json={})

    builder = RequestBuilder(transport=httpx.MockTransport(handler))
    # P2-13: None 不再渲染成 "None"，且与 URL 对齐按未解析变量明确失败（请求不会发出）
    with pytest.raises(ValidationError, match=r"查询参数 中存在未解析变量: \{\{token\}\}"):
        builder.send(
            RequestDefinition(method="GET", url="https://example.test/x",
                              params={"t": "{{token}}"}),
            {"token": None},
        )
    assert seen == {}
