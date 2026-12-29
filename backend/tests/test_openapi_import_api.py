"""OpenAPI import API tests."""
from __future__ import annotations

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
            }
        }
    },
}


def test_import_openapi_attaches_project_id(client):
    proj_resp = client.post("/api/v1/projects", json={"name": "OpenAPI 项目"})
    assert proj_resp.status_code in (200, 201), proj_resp.text
    project_id = proj_resp.json()["data"]["id"]

    resp = client.post(
        "/api/v1/import/openapi",
        json={
            "spec": SAMPLE_SPEC,
            "base_url": "http://api.example.com",
            "project_id": project_id,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["created"] == 1

    case_id = data["case_ids"][0]
    case_resp = client.get(f"/api/v1/test-cases/{case_id}")
    assert case_resp.status_code == 200, case_resp.text
    assert case_resp.json()["data"]["project_id"] == project_id


def test_import_openapi_normalizes_empty_project_id_to_none(client):
    for project_id in (None, ""):
        payload = {
            "spec": SAMPLE_SPEC,
            "base_url": "http://api.example.com",
        }
        if project_id is not None:
            payload["project_id"] = project_id

        resp = client.post("/api/v1/import/openapi", json=payload)
        assert resp.status_code == 200, resp.text
        case_id = resp.json()["data"]["case_ids"][0]
        case_resp = client.get(f"/api/v1/test-cases/{case_id}")
        assert case_resp.status_code == 200, case_resp.text
        assert case_resp.json()["data"]["project_id"] is None
