"""Rework P0-03 tests: auto-test analyze & runs fail-closed authz when project_id is omitted."""
from __future__ import annotations

import sqlite3
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import create_app
from app.models.auto_test import AutoTestRun
from app.models.code_table_document import CodeTableDocument
from app.models.environment import Environment
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.test_case import TestCase
from app.models.user import User
from app.services import auto_test_service
from app.services.auth_service import get_current_user


def _client_as(db_session, user: User) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _seed(db_session, tmp_path, monkeypatch):
    monkeypatch.setattr(
        auto_test_service,
        "get_settings",
        lambda: SimpleNamespace(
            AUTO_TEST_ALLOWED_SOURCE_ROOTS=str(tmp_path),
            ALLOWED_SQLITE_ROOTS=str(tmp_path),
            APP_ENV="test",
            URL_ALLOW_PRIVATE=True,
            URL_ALLOWED_DOMAINS="",
            URL_BLOCKED_DOMAINS="",
            URL_MAX_RESPONSE_SIZE=1024 * 1024,
        ),
    )
    src = tmp_path / "src"
    src.mkdir()
    (src / "app.py").write_text("from fastapi import FastAPI\napp = FastAPI()\n@app.get('/api/secret')\ndef s(): return {}\n")
    db_file = tmp_path / "sample.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()

    admin = User(id="p003-admin", username="p003admin", email="a@test.com", hashed_password="", is_active=True, is_superuser=True)
    viewer = User(id="p003-viewer", username="p003viewer", email="v@test.com", hashed_password="", is_active=True, is_superuser=False)
    dev = User(id="p003-dev", username="p003dev", email="d@test.com", hashed_password="", is_active=True, is_superuser=False)

    priv_proj = Project(id="p003-priv-proj", name="PrivateProj")
    own_proj = Project(id="p003-own-proj", name="OwnProj")
    db_session.add_all([admin, viewer, dev, priv_proj, own_proj])
    db_session.flush()
    db_session.add_all([
        ProjectMember(project_id=priv_proj.id, user_id=dev.id, role="developer"),
        ProjectMember(project_id=own_proj.id, user_id=viewer.id, role="developer"),
    ])

    admin_db_env = Environment(
        id="p003-admin-db",
        name="admin-db",
        base_url="http://127.0.0.1:9999",
        db_config={"db_type": "sqlite", "database": str(db_file)},
        created_by=admin.id,
        project_id=priv_proj.id,
    )
    admin_api_env = Environment(
        id="p003-admin-api",
        name="admin-api",
        base_url="http://127.0.0.1:9999",
        created_by=admin.id,
        project_id=priv_proj.id,
    )
    viewer_db_env = Environment(
        id="p003-viewer-db",
        name="viewer-db",
        base_url="http://127.0.0.1:9999",
        db_config={"db_type": "sqlite", "database": str(db_file)},
        created_by=viewer.id,
        project_id=own_proj.id,
    )
    viewer_api_env = Environment(
        id="p003-viewer-api",
        name="viewer-api",
        base_url="http://127.0.0.1:9999",
        created_by=viewer.id,
        project_id=own_proj.id,
    )
    priv_case = TestCase(
        id="p003-priv-case",
        project_id=priv_proj.id,
        title="私有秘密接口",
        group_path="privategrp",
        method="GET",
        url="/api/secret",
        is_active=True,
    )
    own_case = TestCase(
        id="p003-own-case",
        project_id=own_proj.id,
        title="自己分组接口",
        group_path="owngrp",
        method="GET",
        url="/api/secret",
        is_active=True,
    )
    admin_doc = CodeTableDocument(
        id="p003-admin-doc",
        filename="secret.csv",
        parsed={"sheets": []},
        column_values={},
        sheet_count=0,
        total_rows=0,
        created_by=admin.id,
    )
    db_session.add_all([admin_db_env, admin_api_env, viewer_db_env, viewer_api_env, priv_case, own_case, admin_doc])
    db_session.commit()
    return {
        "admin": admin,
        "viewer": viewer,
        "dev": dev,
        "priv_proj": priv_proj,
        "own_proj": own_proj,
        "admin_db_env": admin_db_env,
        "admin_api_env": admin_api_env,
        "viewer_db_env": viewer_db_env,
        "viewer_api_env": viewer_api_env,
        "priv_case": priv_case,
        "own_case": own_case,
        "admin_doc": admin_doc,
        "source_path": str(src),
    }


def test_omitting_project_id_fails_closed_for_private_group_and_envs(db_session, tmp_path, monkeypatch):
    ctx = _seed(db_session, tmp_path, monkeypatch)
    monkeypatch.setattr("app.api.v1.auto_test.run_auto_test_job", lambda run_id: None)

    with _client_as(db_session, ctx["viewer"]) as c_viewer:
        # Private group + viewer's own envs + omitted project_id -> 403
        for path in ("/api/v1/auto-test/analyze", "/api/v1/auto-test/runs"):
            resp = c_viewer.post(
                path,
                json={
                    "group_path": "privategrp",
                    "source_path": ctx["source_path"],
                    "db_environment_id": ctx["viewer_db_env"].id,
                    "api_environment_id": ctx["viewer_api_env"].id,
                },
            )
            assert resp.status_code == 403, (path, resp.status_code, resp.text)

        # Private group + admin's envs + omitted project_id -> 403
        resp = c_viewer.post(
            "/api/v1/auto-test/analyze",
            json={
                "group_path": "privategrp",
                "source_path": ctx["source_path"],
                "db_environment_id": ctx["admin_db_env"].id,
                "api_environment_id": ctx["admin_api_env"].id,
            },
        )
        assert resp.status_code == 403

        # Own group + admin's environment -> 403
        resp = c_viewer.post(
            "/api/v1/auto-test/analyze",
            json={
                "group_path": "owngrp",
                "source_path": ctx["source_path"],
                "db_environment_id": ctx["admin_db_env"].id,
                "api_environment_id": ctx["viewer_api_env"].id,
            },
        )
        assert resp.status_code == 403

        # Own group + admin's code table document -> 403
        resp = c_viewer.post(
            "/api/v1/auto-test/analyze",
            json={
                "group_path": "owngrp",
                "source_path": ctx["source_path"],
                "db_environment_id": ctx["viewer_db_env"].id,
                "api_environment_id": ctx["viewer_api_env"].id,
                "code_table_document_id": ctx["admin_doc"].id,
            },
        )
        assert resp.status_code == 403

        # Own group + own envs (no project_id) succeeds and sees only own case
        resp = c_viewer.post(
            "/api/v1/auto-test/analyze",
            json={
                "group_path": "owngrp",
                "source_path": ctx["source_path"],
                "db_environment_id": ctx["viewer_db_env"].id,
                "api_environment_id": ctx["viewer_api_env"].id,
            },
        )
        assert resp.status_code == 200, resp.text
        assert [p["case_id"] for p in resp.json()["data"]["plans"]] == [ctx["own_case"].id]

    assert db_session.query(AutoTestRun).count() == 0

    # Shared group name across two projects: viewer only sees own project case
    same_name_own_case = TestCase(
        id="p003-same-own",
        project_id=ctx["own_proj"].id,
        title="同名自己接口",
        group_path="privategrp",
        method="GET",
        url="/api/secret",
        is_active=True,
    )
    db_session.add(same_name_own_case)
    db_session.commit()

    with _client_as(db_session, ctx["viewer"]) as c_viewer:
        resp = c_viewer.post(
            "/api/v1/auto-test/analyze",
            json={
                "group_path": "privategrp",
                "source_path": ctx["source_path"],
                "db_environment_id": ctx["viewer_db_env"].id,
                "api_environment_id": ctx["viewer_api_env"].id,
            },
        )
        assert resp.status_code == 200, resp.text
        assert [p["case_id"] for p in resp.json()["data"]["plans"]] == [same_name_own_case.id]

        # Explicit case_id pointing at private project case is rejected
        resp = c_viewer.post(
            "/api/v1/auto-test/analyze",
            json={
                "group_path": "privategrp",
                "source_path": ctx["source_path"],
                "db_environment_id": ctx["viewer_db_env"].id,
                "api_environment_id": ctx["viewer_api_env"].id,
                "case_ids": [ctx["priv_case"].id],
            },
        )
        assert resp.status_code == 403

    # Project developer and superuser still succeed
    with _client_as(db_session, ctx["dev"]) as c_dev:
        resp = c_dev.post(
            "/api/v1/auto-test/analyze",
            json={
                "group_path": "privategrp",
                "source_path": ctx["source_path"],
                "db_environment_id": ctx["admin_db_env"].id,
                "api_environment_id": ctx["admin_api_env"].id,
            },
        )
        assert resp.status_code == 200, resp.text
        assert [p["case_id"] for p in resp.json()["data"]["plans"]] == [ctx["priv_case"].id]

    with _client_as(db_session, ctx["admin"]) as c_admin:
        resp = c_admin.post(
            "/api/v1/auto-test/analyze",
            json={
                "group_path": "privategrp",
                "project_id": ctx["priv_proj"].id,
                "source_path": ctx["source_path"],
                "db_environment_id": ctx["admin_db_env"].id,
                "api_environment_id": ctx["admin_api_env"].id,
            },
        )
        assert resp.status_code == 200, resp.text
        assert [p["case_id"] for p in resp.json()["data"]["plans"]] == [ctx["priv_case"].id]


def test_execute_auto_test_run_scopes_to_run_owner(db_session, tmp_path, monkeypatch):
    ctx = _seed(db_session, tmp_path, monkeypatch)
    same_name_own_case = TestCase(
        id="p003-bg-own",
        project_id=ctx["own_proj"].id,
        title="后台自己接口",
        group_path="privategrp",
        method="GET",
        url="/api/secret",
        is_active=True,
    )
    db_session.add(same_name_own_case)
    run = AutoTestRun(
        name="bg-scope-test",
        group_path="privategrp",
        project_id=None,
        source_path=ctx["source_path"],
        db_environment_id=ctx["viewer_db_env"].id,
        api_environment_id=ctx["viewer_api_env"].id,
        status="queued",
        options={"max_cases": 10},
        created_by=ctx["viewer"].id,
    )
    db_session.add(run)
    db_session.commit()

    from datetime import datetime
    from app.schemas.execution import ExecutionResult, ResponseData

    class _FakeExec:
        def execute(self, request_def, assertions, variables, test_case_id):
            return ExecutionResult(
                test_case_id=test_case_id,
                status="passed",
                duration=0.01,
                request=request_def,
                response=ResponseData(status_code=200, body={}, text="{}", elapsed=0.01),
                executed_at=datetime.now(),
            )

    class _SharedSession:
        def __enter__(self):
            return db_session

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(auto_test_service, "_build_executor", lambda _env: _FakeExec())
    monkeypatch.setattr(auto_test_service, "_session_factory", lambda: _SharedSession())

    completed = auto_test_service.execute_auto_test_run(db_session, run.id)
    assert completed.status == "succeeded"
    assert [p["case_id"] for p in completed.analysis["plans"]] == [same_name_own_case.id]

