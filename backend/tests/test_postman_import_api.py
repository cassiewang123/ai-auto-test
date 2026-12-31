"""Postman 导入接口测试（真实集合解析 + 批量创建用例）."""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.models.test_case import TestCase as CaseModel
from app.models.test_plan import TestPlan as PlanModel
from app.models.test_plan import TestPlanItem as PlanItemModel
from app.models.test_result import TestResult as ExecutionResultModel

_SAMPLE_PATH_ENV = os.getenv("AIRETEST_POSTMAN_SAMPLE_PATH", "").strip()
COLLECTION_PATH = Path(_SAMPLE_PATH_ENV) if _SAMPLE_PATH_ENV else None


def _load_collection() -> dict:
    if COLLECTION_PATH is None or not COLLECTION_PATH.exists():
        pytest.skip("本机未设置 AIRETEST_POSTMAN_SAMPLE_PATH 或未找到集合文件")
    with COLLECTION_PATH.open(encoding="utf-8") as handle:
        return json.load(handle)


def test_postman_preview_parses_real_collection(client):
    response = client.post(
        "/api/v1/import/postman/preview",
        json={"collection": _load_collection()},
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["total"] == 135
    assert data["methods"]["POST"] == 131
    assert data["methods"]["GET"] == 4
    assert "swgd-imap-content" in " ".join(data["groups"])
    assert "epToken" in data["unresolved_variables"]
    # 变量值来自集合自身
    assert data["variables"]["contentHost"] == "192.168.120.82"
    assert data["variables"]["contentPort"] == "9002"
    # 5 个文件上传请求需要人工补充文件
    assert data["upload_count"] == 5


def test_postman_import_creates_cases_and_variables(client):
    collection = _load_collection()
    preview = client.post(
        "/api/v1/import/postman/preview",
        json={"collection": collection},
    ).json()["data"]
    selected = preview["interfaces"][:3]

    response = client.post(
        "/api/v1/import/postman/import",
        json={"selected_interfaces": selected, "import_variables": True},
    )

    assert response.status_code == 200
    result = response.json()["data"]
    assert result["created_count"] == 3
    assert len(result["case_ids"]) == 3
    # contentProtocol/contentHost/version 等集合变量会写入工作区变量
    assert result["imported_variables"] >= 5

    case_response = client.get(f"/api/v1/test-cases/{result['case_ids'][0]}")
    assert case_response.status_code == 200
    case = case_response.json()["data"]
    assert case["method"] == "POST"
    assert case["headers"]["epToken"] == "{{epToken}}"
    assert "ApiApplyRecord" in case["group_path"]
    assert case["markers"] == ["api", "postman_imported"]

    variables_response = client.get("/api/v1/variables/?scope=workspace")
    assert variables_response.status_code == 200
    names = {item["name"] for item in variables_response.json()["data"]}
    assert {"contentProtocol", "contentHost", "contentPort", "version"} <= names


def _minimal_collection() -> dict:
    """最小的 Postman v2.1 集合，避免依赖本机文件."""
    return {
        "info": {
            "name": "Demo",
            "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
        },
        "item": [
            {
                "name": "FolderA",
                "item": [
                    {
                        "name": "ReqA",
                        "request": {
                            "method": "GET",
                            "url": {
                                "raw": "https://example.com/a",
                                "protocol": "https",
                                "host": ["example", "com"],
                                "path": ["a"],
                            },
                            "header": [],
                        },
                    }
                ],
            },
            {
                "name": "FolderB",
                "item": [
                    {
                        "name": "ReqB",
                        "request": {
                            "method": "POST",
                            "url": {
                                "raw": "https://example.com/b",
                                "protocol": "https",
                                "host": ["example", "com"],
                                "path": ["b"],
                            },
                            "header": [],
                        },
                    }
                ],
            },
        ],
        "variable": [],
    }


def test_postman_preview_applies_root_group(client):
    response = client.post(
        "/api/v1/import/postman/preview",
        json={
            "collection": _minimal_collection(),
            "root_group_path": "swgd-imap-content",
        },
    )
    assert response.status_code == 200
    data = response.json()["data"]
    paths = {item["group_path"] for item in data["interfaces"]}
    # 根分组作为前缀，原有 Postman 文件夹层级保留
    assert paths == {
        "swgd-imap-content/FolderA",
        "swgd-imap-content/FolderB",
    }
    assert "swgd-imap-content/FolderA" in data["groups"]


def test_postman_preview_without_root_group_keeps_original_paths(client):
    response = client.post(
        "/api/v1/import/postman/preview",
        json={"collection": _minimal_collection()},
    )
    paths = {item["group_path"] for item in response.json()["data"]["interfaces"]}
    assert paths == {"FolderA", "FolderB"}


def test_postman_preview_root_group_is_idempotent(client):
    """根分组已包含在原路径中时不应重复拼接前缀."""
    collection = _minimal_collection()
    response = client.post(
        "/api/v1/import/postman/preview",
        json={"collection": collection, "root_group_path": "FolderA"},
    )
    paths = {item["group_path"] for item in response.json()["data"]["interfaces"]}
    # FolderA 本身已是路径前缀，不会被拼成 FolderA/FolderA
    assert "FolderA" in paths
    assert "FolderA/FolderB" in paths


def test_postman_import_writes_cases_into_root_group(client):
    preview = client.post(
        "/api/v1/import/postman/preview",
        json={
            "collection": _minimal_collection(),
            "root_group_path": "导入根分组",
        },
    ).json()["data"]

    response = client.post(
        "/api/v1/import/postman/import",
        json={
            "selected_interfaces": preview["interfaces"],
            "root_group_path": "导入根分组",
        },
    )
    assert response.status_code == 200
    case_ids = response.json()["data"]["case_ids"]
    assert len(case_ids) == 2

    paths = set()
    for case_id in case_ids:
        case = client.get(f"/api/v1/test-cases/{case_id}").json()["data"]
        paths.add(case["group_path"])
    # 导入时不会二次加前缀
    assert paths == {"导入根分组/FolderA", "导入根分组/FolderB"}


def test_postman_reimport_replaces_only_selected_root_group(client, db_session):
    """再次导入只覆盖同项目所选根分组，保留兄弟分组和相似前缀分组."""
    project = client.post(
        "/api/v1/projects",
        json={"name": "Postman 覆盖导入", "code": "POSTMAN_REIMPORT"},
    )
    assert project.status_code == 200
    project_id = project.json()["data"]["id"]
    preview = client.post(
        "/api/v1/import/postman/preview",
        json={"collection": _minimal_collection()},
    ).json()["data"]

    first_import = client.post(
        "/api/v1/import/postman/import",
        json={
            "selected_interfaces": [preview["interfaces"][0]],
            "project_id": project_id,
            "root_group_path": "module-a",
            "import_variables": False,
        },
    )
    assert first_import.status_code == 200
    original_id = first_import.json()["data"]["case_ids"][0]
    sibling = CaseModel(
        title="兄弟分组",
        method="GET",
        url="https://example.com/sibling",
        group_path="module-b/FolderA",
        project_id=project_id,
    )
    similar_prefix = CaseModel(
        title="相似前缀分组",
        method="GET",
        url="https://example.com/similar",
        group_path="module-a-extra/FolderA",
        project_id=project_id,
    )
    db_session.add_all([sibling, similar_prefix])
    db_session.flush()
    sibling_id = sibling.id
    similar_prefix_id = similar_prefix.id
    db_session.add(
        ExecutionResultModel(run_id="run-1", test_case_id=original_id, status="passed")
    )
    plan = PlanModel(name="覆盖导入计划")
    db_session.add(plan)
    db_session.flush()
    db_session.add(PlanItemModel(plan_id=plan.id, test_case_id=original_id))
    db_session.commit()

    second_import = client.post(
        "/api/v1/import/postman/import",
        json={
            "selected_interfaces": preview["interfaces"],
            "project_id": project_id,
            "root_group_path": "module-a",
            "import_variables": False,
        },
    )

    assert second_import.status_code == 200
    result = second_import.json()["data"]
    assert result["replaced_count"] == 1
    assert result["created_count"] == 2
    assert original_id not in result["case_ids"]
    db_session.expire_all()
    assert db_session.get(CaseModel, original_id) is None
    assert db_session.get(CaseModel, sibling_id) is not None
    assert db_session.get(CaseModel, similar_prefix_id) is not None
    assert (
        db_session.query(ExecutionResultModel)
        .filter(ExecutionResultModel.test_case_id == original_id)
        .count()
        == 0
    )
    assert (
        db_session.query(PlanItemModel)
        .filter(PlanItemModel.test_case_id == original_id)
        .count()
        == 0
    )
    project_cases = (
        db_session.query(CaseModel).filter(CaseModel.project_id == project_id).all()
    )
    assert {case.id for case in project_cases} == {
        *result["case_ids"],
        sibling_id,
        similar_prefix_id,
    }
    for case in project_cases:
        if case.id in {sibling_id, similar_prefix_id}:
            continue
        assert len(case.assertions) == 1


def test_postman_reimport_keeps_other_projects(client, db_session):
    """覆盖只影响目标项目，其他项目的用例不受影响."""
    project_a = client.post(
        "/api/v1/projects", json={"name": "覆盖项目A", "code": "POSTMAN_A"}
    ).json()["data"]["id"]
    project_b = client.post(
        "/api/v1/projects", json={"name": "覆盖项目B", "code": "POSTMAN_B"}
    ).json()["data"]["id"]
    preview = client.post(
        "/api/v1/import/postman/preview",
        json={"collection": _minimal_collection()},
    ).json()["data"]

    case_a = client.post(
        "/api/v1/import/postman/import",
        json={
            "selected_interfaces": [preview["interfaces"][0]],
            "project_id": project_a,
            "root_group_path": "module-a",
            "import_variables": False,
        },
    ).json()["data"]["case_ids"][0]
    case_b = client.post(
        "/api/v1/import/postman/import",
        json={
            "selected_interfaces": [preview["interfaces"][0]],
            "project_id": project_b,
            "root_group_path": "module-a",
            "import_variables": False,
        },
    ).json()["data"]["case_ids"][0]

    client.post(
        "/api/v1/import/postman/import",
        json={
            "selected_interfaces": preview["interfaces"],
            "project_id": project_a,
            "root_group_path": "module-a",
            "import_variables": False,
        },
    )

    db_session.expire_all()
    assert db_session.get(CaseModel, case_a) is None
    assert db_session.get(CaseModel, case_b) is not None


def test_postman_import_project_without_group_never_deletes(client, db_session):
    """选择了项目但未选分组时只新增，绝不能退化为清空整个项目."""
    project_id = client.post(
        "/api/v1/projects", json={"name": "未选分组项目", "code": "POSTMAN_NO_GROUP"}
    ).json()["data"]["id"]
    preview = client.post(
        "/api/v1/import/postman/preview",
        json={"collection": _minimal_collection()},
    ).json()["data"]
    first = client.post(
        "/api/v1/import/postman/import",
        json={
            "selected_interfaces": [preview["interfaces"][0]],
            "project_id": project_id,
            "import_variables": False,
        },
    ).json()["data"]
    second = client.post(
        "/api/v1/import/postman/import",
        json={
            "selected_interfaces": [preview["interfaces"][0]],
            "project_id": project_id,
            "import_variables": False,
        },
    ).json()["data"]

    assert first["replaced_count"] == 0
    assert second["replaced_count"] == 0
    db_session.expire_all()
    assert db_session.get(CaseModel, first["case_ids"][0]) is not None
    assert db_session.get(CaseModel, second["case_ids"][0]) is not None


def test_postman_import_without_project_does_not_delete(client):
    """未选项目时（全局用例）不做任何覆盖删除."""
    preview = client.post(
        "/api/v1/import/postman/preview",
        json={"collection": _minimal_collection()},
    ).json()["data"]

    first = client.post(
        "/api/v1/import/postman/import",
        json={"selected_interfaces": [preview["interfaces"][0]], "import_variables": False},
    ).json()["data"]
    second = client.post(
        "/api/v1/import/postman/import",
        json={"selected_interfaces": [preview["interfaces"][0]], "import_variables": False},
    ).json()["data"]

    assert first["replaced_count"] == 0
    assert second["replaced_count"] == 0
    assert client.get(f"/api/v1/test-cases/{first['case_ids'][0]}").status_code == 200


def test_postman_import_empty_selection_rejected_without_clearing(client):
    """空选择直接 422，且不会清空项目原有用例."""
    project_id = client.post(
        "/api/v1/projects", json={"name": "空选择项目", "code": "POSTMAN_EMPTY"}
    ).json()["data"]["id"]
    preview = client.post(
        "/api/v1/import/postman/preview",
        json={"collection": _minimal_collection()},
    ).json()["data"]
    case_id = client.post(
        "/api/v1/import/postman/import",
        json={
            "selected_interfaces": [preview["interfaces"][0]],
            "project_id": project_id,
            "import_variables": False,
        },
    ).json()["data"]["case_ids"][0]

    response = client.post(
        "/api/v1/import/postman/import",
        json={"selected_interfaces": [], "project_id": project_id},
    )

    assert response.status_code == 422
    assert client.get(f"/api/v1/test-cases/{case_id}").status_code == 200
