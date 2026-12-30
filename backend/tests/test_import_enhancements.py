"""Tests for OpenAPI selective import, HAR noise filtering/full URL, and unified root_group_path."""

from __future__ import annotations

import io

from openpyxl import Workbook

import app.models  # noqa: F401
import app.models.db_assertion  # noqa: F401

SAMPLE_SPEC = {
    "openapi": "3.0.0",
    "info": {"title": "Sample API", "version": "1.0.0"},
    "paths": {
        "/api/v1/orders": {
            "get": {
                "summary": "获取订单列表",
                "tags": ["订单"],
                "responses": {"200": {"description": "OK"}},
            },
            "post": {
                "summary": "创建订单",
                "tags": ["订单"],
                "responses": {"201": {"description": "Created"}},
            },
        }
    },
}


def test_openapi_preview_and_selective_import_with_root_group(client):
    preview = client.post(
        "/api/v1/import/preview",
        json={
            "spec": SAMPLE_SPEC,
            "base_url": "http://api.example.com",
            "root_group_path": "电商平台",
        },
    )
    assert preview.status_code == 200, preview.text
    endpoints = preview.json()["data"]["endpoints"]
    assert len(endpoints) == 2
    assert all(ep["group_path"] == "电商平台/订单" for ep in endpoints)

    # Only import the GET endpoint, with inline title edit & extra UI keys ignored safely
    chosen = {
        **endpoints[0],
        "title": "订单分页查询（已编辑）",
        "key": 0,
        "duplicate": True,
    }
    imported = client.post(
        "/api/v1/import/openapi",
        json={
            "base_url": "http://api.example.com",
            "selected_endpoints": [chosen],
            "root_group_path": "电商平台",
        },
    )
    assert imported.status_code == 200, imported.text
    data = imported.json()["data"]
    assert data["created"] == 1
    case = client.get(f"/api/v1/test-cases/{data['case_ids'][0]}").json()["data"]
    assert case["method"] == "GET"
    assert case["title"] == "订单分页查询（已编辑）"
    assert case["group_path"] == "电商平台/订单"
    assert case["assertions"][0]["expected"] == "200"


def test_har_preview_filters_static_and_import_respects_full_url_and_group(client):
    har = {
        "log": {
            "entries": [
                {
                    "request": {"method": "OPTIONS", "url": "https://api.example.com/api/orders", "headers": []},
                    "response": {"status": 204, "content": {}},
                },
                {
                    "request": {"method": "GET", "url": "https://cdn.example.com/static/app.js?v=1", "headers": []},
                    "response": {"status": 200, "content": {"mimeType": "application/javascript"}},
                },
                {
                    "request": {"method": "GET", "url": "data:image/png;base64,abc", "headers": []},
                    "response": {"status": 200, "content": {"mimeType": "image/png"}},
                },
                {
                    "request": {"method": "GET", "url": "https://api.example.com/api/orders", "headers": []},
                    "response": {"status": 200, "content": {"mimeType": "application/json", "text": "{}"}},
                },
            ]
        }
    }

    # Default exclude_static=True removes OPTIONS, .js, and data:
    filtered = client.post("/api/v1/import/har/preview", json={"har_content": har}).json()["data"]
    assert filtered["total"] == 1
    assert filtered["filtered_out_count"] == 3
    assert filtered["interfaces"][0]["method"] == "GET"

    # exclude_static=False keeps all 4 entries
    raw = client.post(
        "/api/v1/import/har/preview",
        json={"har_content": har, "exclude_static": False},
    ).json()["data"]
    assert raw["total"] == 4
    assert raw["filtered_out_count"] == 0

    # Import with use_full_url=True and root_group_path
    imported = client.post(
        "/api/v1/import/har/import",
        json={
            "selected_interfaces": filtered["interfaces"],
            "use_full_url": True,
            "root_group_path": "抓包导入",
        },
    )
    assert imported.status_code == 200, imported.text
    case = client.get(f"/api/v1/test-cases/{imported.json()['data']['case_ids'][0]}").json()["data"]
    assert case["url"] == "https://api.example.com/api/orders"
    assert case["group_path"] == "抓包导入"


def test_document_and_capture_import_apply_root_group_path(client):
    wb = Workbook()
    ws = wb.active
    ws.append(["接口名称", "请求方法", "请求URL", "分组"])
    ws.append(["查询详情", "GET", "/api/v1/items/1", "商品"])
    buf = io.BytesIO()
    wb.save(buf)
    wb.close()

    preview = client.post(
        "/api/v1/import/document/preview",
        files={
            "file": (
                "items.xlsx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
        data={"base_url": "http://api.example.com"},
    ).json()["data"]
    doc_imp = client.post(
        "/api/v1/import/document/import",
        json={
            "selected_interfaces": preview["interfaces"],
            "root_group_path": "文档导入",
        },
    )
    assert doc_imp.status_code == 200, doc_imp.text
    doc_case = client.get(f"/api/v1/test-cases/{doc_imp.json()['data']['case_ids'][0]}").json()["data"]
    assert doc_case["group_path"] == "文档导入/商品"

    proj_id = client.post("/api/v1/projects", json={"name": "抓取项目"}).json()["data"]["id"]
    cap_imp = client.post(
        "/api/v1/capture/import",
        json={
            "project_id": proj_id,
            "root_group_path": "前端抓取",
            "endpoints": [
                {
                    "method": "POST",
                    "url": "http://api.example.com/api/v1/submit",
                    "title": "提交",
                    "group_path": "api/v1",
                }
            ],
        },
    )
    assert cap_imp.status_code == 200, cap_imp.text
    cap_case = client.get(f"/api/v1/test-cases/{cap_imp.json()['data']['case_ids'][0]}").json()["data"]
    assert cap_case["group_path"] == "前端抓取/api/v1"
