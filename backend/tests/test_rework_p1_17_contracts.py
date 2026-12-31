"""P1-17: 契约 validate 路径参数/请求响应体校验 & diff 字段级破坏性变更."""
from __future__ import annotations

from app.services.contract_checker import (
    compute_diff,
    match_openapi_path,
    validate_against_spec,
)


def _spec_v1() -> dict:
    return {
        "openapi": "3.0.0",
        "paths": {
            "/orders/{order_id}": {
                "parameters": [
                    {"name": "order_id", "in": "path", "required": True,
                     "schema": {"type": "integer"}}
                ],
                "get": {
                    "parameters": [
                        {"name": "verbose", "in": "query", "schema": {"type": "boolean"}}
                    ],
                    "responses": {
                        "200": {
                            "content": {"application/json": {
                                "schema": {"$ref": "#/components/schemas/Order"}}}
                        },
                        "404": {"description": "nf"},
                    },
                },
                "put": {
                    "requestBody": {
                        "required": True,
                        "content": {"application/json": {
                            "schema": {"$ref": "#/components/schemas/OrderIn"}}},
                    },
                    "responses": {"200": {"description": "ok"}},
                },
            },
            "/orders/search": {"get": {"responses": {"200": {"description": "ok"}}}},
        },
        "components": {
            "schemas": {
                "Order": {
                    "type": "object",
                    "required": ["id", "status"],
                    "properties": {
                        "id": {"type": "integer"},
                        "status": {"type": "string"},
                        "note": {"type": "string"},
                    },
                },
                "OrderIn": {
                    "type": "object",
                    "required": ["qty"],
                    "properties": {"qty": {"type": "integer"}, "memo": {"type": "string"}},
                },
            }
        },
    }


def test_match_template_prefers_literal_over_param():
    paths = _spec_v1()["paths"]
    assert match_openapi_path(paths, "/orders/123") == (
        "/orders/{order_id}", {"order_id": "123"})
    assert match_openapi_path(paths, "/orders/search")[0] == "/orders/search"
    assert match_openapi_path(paths, "/nope/1") is None


def test_validate_template_path_and_valid_bodies():
    ok, issues = validate_against_spec(
        _spec_v1(), method="GET", path="/orders/123", status_code=200,
        request_body=None, response_body={"id": 1, "status": "PAID"})
    assert ok, issues


def test_validate_path_param_type_mismatch():
    ok, issues = validate_against_spec(
        _spec_v1(), method="GET", path="/orders/abc", status_code=200,
        request_body=None, response_body={"id": 1, "status": "PAID"})
    assert not ok
    assert any(i["type"] == "path_param_invalid" for i in issues)


def test_validate_response_body_missing_required_and_wrong_type():
    ok, issues = validate_against_spec(
        _spec_v1(), method="GET", path="/orders/1", status_code=200,
        request_body=None, response_body={"id": "x"})
    assert not ok
    types = {i["type"] for i in issues}
    assert types == {"response_body_invalid"}
    assert len(issues) >= 2  # id 类型错误 + status 缺失


def test_validate_response_body_missing_when_schema_defined():
    ok, issues = validate_against_spec(
        _spec_v1(), method="GET", path="/orders/1", status_code=200,
        request_body=None, response_body=None)
    assert not ok and issues[0]["type"] == "response_body_missing"


def test_validate_request_body_required_and_invalid():
    ok, issues = validate_against_spec(
        _spec_v1(), method="PUT", path="/orders/1", status_code=200,
        request_body=None, response_body=None)
    assert not ok and issues[0]["type"] == "request_body_missing"
    ok, issues = validate_against_spec(
        _spec_v1(), method="PUT", path="/orders/1", status_code=200,
        request_body={"qty": "many"}, response_body=None)
    assert not ok and issues[0]["type"] == "request_body_invalid"
    ok, issues = validate_against_spec(
        _spec_v1(), method="PUT", path="/orders/1", status_code=200,
        request_body={"qty": 2}, response_body=None)
    assert ok, issues


def test_validate_status_code_not_defined():
    ok, issues = validate_against_spec(
        _spec_v1(), method="GET", path="/orders/1", status_code=500,
        request_body=None, response_body=None)
    assert not ok and issues[0]["type"] == "status_code_not_defined"


def test_diff_detects_parameter_and_response_breaking_changes():
    v2 = _spec_v1()
    v2["paths"]["/orders/{order_id}"]["parameters"] = []  # 删除路径参数
    v2["paths"]["/orders/{order_id}"]["get"]["responses"] = {}  # 清空响应
    breaking, _ = compute_diff(_spec_v1(), v2)
    types = {c["type"] for c in breaking}
    assert "parameter_removed" in types
    assert "response_removed" in types


def test_diff_detects_field_level_changes():
    v2 = _spec_v1()
    order = v2["components"]["schemas"]["Order"]
    del order["properties"]["note"]  # 删除字段
    order["properties"]["id"] = {"type": "string"}  # 类型变更
    order_in = v2["components"]["schemas"]["OrderIn"]
    order_in["required"] = ["qty", "memo"]  # 可选字段变必填
    order_in["properties"]["extra"] = {"type": "string"}  # 新增可选字段
    breaking, non_breaking = compute_diff(_spec_v1(), v2)
    types = {c["type"] for c in breaking}
    assert {"response_field_removed", "response_field_type_changed",
            "request_field_became_required"} <= types
    assert any(c["type"] == "request_field_added" for c in non_breaking)


def test_diff_new_required_parameter_and_identical_specs():
    v2 = _spec_v1()
    v2["paths"]["/orders/{order_id}"]["get"]["parameters"].append(
        {"name": "tenant", "in": "header", "required": True, "schema": {"type": "string"}})
    breaking, _ = compute_diff(_spec_v1(), v2)
    assert any(c["type"] == "required_parameter_added" for c in breaking)
    assert compute_diff(_spec_v1(), _spec_v1()) == ([], [])


# ---------------------------------------------------------------------------
# API 层
# ---------------------------------------------------------------------------
def test_api_validate_and_diff_never_null(client):  # noqa: ANN001
    created = client.post(
        "/api/v1/contracts",
        json={"name": "p117", "openapi_spec": _spec_v1()}
    )
    assert created.status_code == 200, created.text
    cid = created.json()["data"]["contract_id"]

    bad = client.post(
        f"/api/v1/contracts/{cid}/validate",
        json={"method": "GET", "path": "/orders/123", "status_code": 200,
              "response_body": {"id": "x"}}
    )
    assert bad.status_code == 200, bad.text
    assert bad.json()["data"]["passed"] is False
    assert bad.json()["data"]["issues"]

    good = client.post(
        f"/api/v1/contracts/{cid}/validate",
        json={"method": "GET", "path": "/orders/123", "status_code": 200,
              "response_body": {"id": 1, "status": "PAID"}}
    )
    assert good.json()["data"]["passed"] is True

    # 数组响应体不再被 422 拒绝
    arr = client.post(
        f"/api/v1/contracts/{cid}/validate",
        json={"method": "GET", "path": "/orders/search", "status_code": 200,
              "response_body": [1, 2]}
    )
    assert arr.status_code == 200, arr.text

    v2 = _spec_v1()
    v2["paths"]["/orders/{order_id}"]["parameters"] = []
    v2["paths"]["/orders/{order_id}"]["get"]["responses"] = {}
    added = client.post(
        f"/api/v1/contracts/{cid}/versions",
        json={"openapi_spec": v2}
    )
    assert added.status_code == 200, added.text
    diff = client.get(f"/api/v1/contracts/{cid}/diff")
    rows = diff.json()["data"]
    assert rows and rows[0]["breaking_changes"]
    assert isinstance(rows[0]["non_breaking_changes"], list)
    assert isinstance(rows[0]["affected_test_cases"], list)
