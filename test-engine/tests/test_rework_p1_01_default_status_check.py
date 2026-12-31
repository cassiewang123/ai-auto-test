"""Rework P1-01 tests: fail HTTP >= 400 when no status_code assertion is declared."""
from __future__ import annotations

import httpx
import pytest

from app.schemas.execution import RequestDefinition
from test_engine.executor import TestCaseExecutor
from test_engine.request_builder import RequestBuilder


def _make_executor(status_code: int) -> TestCaseExecutor:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(status_code, json={"detail": "resp"})
    )
    return TestCaseExecutor(request_builder=RequestBuilder(transport=transport))


@pytest.mark.parametrize("code", [404, 405, 500])
def test_no_assertions_fails_on_error_status_codes(code: int) -> None:
    result = _make_executor(code).execute(
        RequestDefinition(method="GET", url=f"https://example.test/status/{code}"),
        assertions=[],
    )
    assert result.status == "failed"
    assert len(result.assertion_results) == 1
    check = result.assertion_results[0]
    assert check.assertion_type == "status_code"
    assert check.passed is False
    assert check.actual == code
    assert check.expected == 400


@pytest.mark.parametrize("code", [200, 201, 204])
def test_no_assertions_passes_on_2xx(code: int) -> None:
    transport = httpx.MockTransport(
        lambda request: httpx.Response(code, content=b"" if code == 204 else b'{"ok":true}')
    )
    executor = TestCaseExecutor(request_builder=RequestBuilder(transport=transport))
    result = executor.execute(
        RequestDefinition(method="GET", url=f"https://example.test/status/{code}"),
        assertions=[],
    )
    assert result.status == "passed"
    assert result.assertion_results == []


def test_explicit_status_code_404_assertion_respected() -> None:
    result = _make_executor(404).execute(
        RequestDefinition(method="GET", url="https://example.test/status/404"),
        assertions=[
            {"assertion_type": "status_code", "operator": "eq", "expected": 404}
        ],
    )
    assert result.status == "passed"
    assert len(result.assertion_results) == 1
    assert result.assertion_results[0].passed is True
