"""Tests for linked api-case filtering and configurable AI generation count."""

from __future__ import annotations

BASE_CASES = "/api/v1/api-cases"
BASE_AI = "/api/v1/ai"


def _seed_cases(client) -> None:
    payload = {
        "cases": [
            {
                "title": "正常请求校验",
                "method": "POST",
                "url": "{{baseUrl}}/swgd-imap-enterprise/emp/add",
                "case_type": "normal",
                "priority": "P0",
                "interface_name": "04 添加员工",
                "group_path": "swgd-imap-enterprise/Enterprise 企业",
            },
            {
                "title": "参数缺失异常校验",
                "method": "POST",
                "url": "http://192.168.120.82/swgd-imap-enterprise/emp/add",
                "case_type": "exception",
                "priority": "P1",
                "interface_name": "添加员工（别名）",
                "group_path": "swgd-imap-enterprise/Enterprise 企业",
            },
            {
                "title": "查询列表正常",
                "method": "GET",
                "url": "/api/v1/orders/list",
                "case_type": "normal",
                "priority": "P1",
                "interface_name": "查询订单列表",
                "group_path": "orders",
            },
        ]
    }
    resp = client.post(f"{BASE_CASES}/bulk-import", json=payload)
    assert resp.status_code == 200, resp.text


def test_list_api_cases_keyword_matches_title_url_and_interface_name(client):
    _seed_cases(client)

    by_title = client.get(BASE_CASES, params={"keyword": "正常请求"}).json()["data"]
    assert len(by_title) == 1
    assert by_title[0]["title"] == "正常请求校验"

    by_url = client.get(BASE_CASES, params={"keyword": "/emp/add"}).json()["data"]
    assert len(by_url) == 2

    by_iface = client.get(BASE_CASES, params={"keyword": "查询订单列表"}).json()["data"]
    assert len(by_iface) == 1
    assert by_iface[0]["url"] == "/api/v1/orders/list"


def test_list_api_cases_interface_name_and_url_filters(client):
    _seed_cases(client)

    # Combined OR match: exact interface_name or URL substring
    both = client.get(
        BASE_CASES,
        params={
            "interface_name": "04 添加员工",
            "interface_url": "/swgd-imap-enterprise/emp/add",
        },
    ).json()["data"]
    assert len(both) == 2

    # interface_name only
    name_only = client.get(
        BASE_CASES, params={"interface_name": "04 添加员工"}
    ).json()["data"]
    assert len(name_only) == 1
    assert name_only[0]["interface_name"] == "04 添加员工"

    # interface_url only
    url_only = client.get(
        BASE_CASES, params={"interface_url": "/orders/list"}
    ).json()["data"]
    assert len(url_only) == 1
    assert url_only[0]["interface_name"] == "查询订单列表"


def test_generate_test_cases_honors_max_cases_and_case_types(client):
    rich_body = {f"field_{i}": f"val_{i}" for i in range(10)}
    source_data = {
        "name": "复杂表单提交",
        "method": "POST",
        "url": "/api/v1/forms/submit",
        "body": rich_body,
    }

    # Default (no max_cases option) caps at 10 instead of 20
    default_resp = client.post(
        f"{BASE_AI}/generate-test-cases",
        json={"source_type": "interface", "source_data": source_data},
    )
    assert default_resp.status_code == 200, default_resp.text
    default_cases = default_resp.json()["data"]["cases"]
    assert len(default_cases) == 10

    # Custom max_cases=4
    four_resp = client.post(
        f"{BASE_AI}/generate-test-cases",
        json={
            "source_type": "interface",
            "source_data": source_data,
            "options": {"max_cases": 4},
        },
    )
    assert four_resp.status_code == 200, four_resp.text
    assert len(four_resp.json()["data"]["cases"]) == 4

    # Custom max_cases=25 expands beyond the old 5-field cap
    large_resp = client.post(
        f"{BASE_AI}/generate-test-cases",
        json={
            "source_type": "interface",
            "source_data": source_data,
            "options": {"max_cases": 25},
        },
    )
    assert large_resp.status_code == 200, large_resp.text
    large_cases = large_resp.json()["data"]["cases"]
    assert len(large_cases) == 25

    # Scenario type filtering
    only_normal = client.post(
        f"{BASE_AI}/generate-test-cases",
        json={
            "source_type": "interface",
            "source_data": source_data,
            "options": {"max_cases": 10, "case_types": ["normal"]},
        },
    )
    assert only_normal.status_code == 200, only_normal.text
    normal_cases = only_normal.json()["data"]["cases"]
    assert len(normal_cases) >= 1
    assert all(c["case_type"] == "normal" for c in normal_cases)
