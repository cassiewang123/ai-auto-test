"""P1-21: 测试计划串联同时支持 ${var} 与 {{var}}，提取失败不产生 "None"."""
from __future__ import annotations

from unittest.mock import patch

import pytest

import app.models  # noqa: F401
from app.api.v1.test_plans import _render_template
from app.models.project import Project
from app.schemas.execution import ExecutionResult, ExtractedVariable, ResponseData

BASE = "/api/v1/test-plans"
PROJECT_ID = "p121-project"


@pytest.fixture(autouse=True)
def _project(db_session):
    db_session.add(Project(id=PROJECT_ID, name="p121"))
    db_session.commit()


def test_render_template_supports_both_syntaxes_and_never_none_string():
    ctx = {"token": "abc", "gone": None}
    assert _render_template("a=${token}&b={{token}}&c={{ token }}", ctx) == "a=abc&b=abc&c=abc"
    assert _render_template({"h": ["Bearer {{token}}"]}, ctx) == {"h": ["Bearer abc"]}
    # None / 未知变量保持原样，绝不渲染成 "None"
    assert _render_template("${gone}|{{gone}}|{{missing}}", ctx) == "${gone}|{{gone}}|{{missing}}"


def _case(client, title, url, **extra):  # noqa: ANN001
    payload = {"title": title, "method": "GET", "url": url, "project_id": PROJECT_ID, **extra}
    resp = client.post("/api/v1/test-cases", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def _plan_with(client, cases, fail_strategy="continue"):  # noqa: ANN001
    plan = client.post(BASE, json={"name": "p", "execution_mode": "sequential",
                                   "project_id": PROJECT_ID,
                                   "fail_strategy": fail_strategy}).json()["data"]
    for idx, case in enumerate(cases):
        client.post(f"{BASE}/{plan['id']}/items", json={"test_case_id": case["id"], "order": idx})
    return plan


def _result(case_id, extracted, status="passed"):  # noqa: ANN001
    return ExecutionResult(
        test_case_id=case_id, status=status,
        response=ResponseData(status_code=200, body={}, text="{}"),
        extracted_variables=extracted,
    )


def test_chain_substitutes_both_syntaxes_and_records_miss(client):  # noqa: ANN001
    a = _case(client, "A", "https://example.test/a")
    b = _case(client, "B", "https://example.test/b?x=${token}&y={{token}}")
    plan = _plan_with(client, [a, b])
    seen_urls: list[str] = []

    def fake_execute(request_def, assertions=None, variables=None, test_case_id=""):  # noqa: ANN001
        seen_urls.append(request_def.url)
        if test_case_id == a["id"]:
            return _result(test_case_id, [
                ExtractedVariable(name="token", value="tok-1"),
                ExtractedVariable(name="missed", value=None, matched=False, error="未命中"),
            ])
        return _result(test_case_id, [])

    with patch("app.api.v1.test_plans._chain_executor.execute", side_effect=fake_execute):
        data = client.post(f"{BASE}/{plan['id']}/execute-chain").json()["data"]

    assert seen_urls[1] == "https://example.test/b?x=tok-1&y=tok-1"
    assert "missed" not in data["context_snapshot"]
    assert "None" not in str(data["context_snapshot"])
    first = data["results"][0]
    assert first["status"] == "failed"
    assert first["extraction_failures"][0]["name"] == "missed"
    assert data["failed"] == 1 and data["passed"] == 1


def test_chain_never_interpolates_none_into_next_case(client):  # noqa: ANN001
    a = _case(client, "A", "https://example.test/a")
    b = _case(client, "B", "https://example.test/b?x=${token}")
    plan = _plan_with(client, [a, b])
    seen_urls: list[str] = []

    def fake_execute(request_def, assertions=None, variables=None, test_case_id=""):  # noqa: ANN001
        seen_urls.append(request_def.url)
        if test_case_id == a["id"]:
            return _result(test_case_id, [
                ExtractedVariable(name="token", value=None, matched=False, error="未命中")])
        return _result(test_case_id, [])

    with patch("app.api.v1.test_plans._chain_executor.execute", side_effect=fake_execute):
        data = client.post(f"{BASE}/{plan['id']}/execute-chain").json()["data"]

    assert seen_urls[1] == "https://example.test/b?x=${token}"
    assert "token" not in data["context_snapshot"]
