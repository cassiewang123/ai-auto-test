"""Batch 4 High-severity closure tests: H-01, H-20, H-21, H-22."""

from __future__ import annotations

import stat
from pathlib import Path
from unittest.mock import MagicMock

import yaml
from fastapi.testclient import TestClient
from sqlalchemy import Column, Identity, Integer, MetaData, Table, create_engine, text
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import create_app
from app.models.ai_invocation import AIInvocation
from app.models.api_case_record import ApiCaseRecord
from app.models.api_group import ApiGroup
from app.models.environment import Environment
from app.models.functional_test_case import FunctionalTestCase
from app.models.global_variable import GlobalVariable
from app.models.knowledge_base import KnowledgeBase
from app.models.mock_config import MockConfig
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement
from app.models.step_library import StepLibrary
from app.models.test_design import TestDesignSession
from app.models.ui_test_case import UiTestCase
from app.models.ui_test_record import UiTestRecord
from app.models.user import User
from app.models.visual_baseline import VisualBaseline
from app.services.auth_service import get_current_user

REPO_ROOT = Path(__file__).resolve().parents[2]


def _client_as(db_session, user: User) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _seed_users_and_projects(db_session):
    admin = User(
        id="b4-admin",
        username="b4admin",
        email="b4admin@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=True,
    )
    outsider = User(
        id="b4-outsider",
        username="b4outsider",
        email="b4outsider@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=False,
    )
    p_a = Project(id="b4-proj-a", name="项目A")
    p_b = Project(id="b4-proj-b", name="项目B")
    db_session.add_all([admin, outsider, p_a, p_b])
    db_session.flush()
    db_session.add(ProjectMember(project_id=p_b.id, user_id=outsider.id, role="viewer"))
    db_session.commit()
    return admin, outsider, p_a, p_b


def test_h01_environments_mask_sensitive_variables_and_block_delete(db_session):
    admin, outsider, _, p_b = _seed_users_and_projects(db_session)
    dev_b = User(
        id="b4-dev-b",
        username="b4devb",
        email="b4devb@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=False,
    )
    db_session.add(dev_b)
    db_session.flush()
    db_session.add(ProjectMember(project_id=p_b.id, user_id=dev_b.id, role="developer"))
    prod_env = Environment(
        name="prod-env",
        base_url="http://example.com",
        variables={"epToken": "super-secret-token", "baseUrl": "http://example.com"},
        created_by=admin.id,
    )
    env_b = Environment(
        name="proj-b-env",
        base_url="http://b.example.com",
        project_id=p_b.id,
        created_by=admin.id,
        variables={"epToken": "proj-b-secret", "baseUrl": "http://b.example.com"},
    )
    db_session.add_all([prod_env, env_b])
    db_session.commit()

    # outsider (viewer of p_b) cannot see or mutate admin's prod-env,
    # and can only read masked env_b (no PUT / db-test / DELETE).
    with _client_as(db_session, outsider) as c:
        listed = c.get("/api/v1/environments")
        assert listed.status_code == 200
        rows = listed.json()["data"]
        assert [r["name"] for r in rows] == ["proj-b-env"]
        assert rows[0]["variables"]["epToken"] == "****"
        assert rows[0]["variables"]["baseUrl"] == "http://b.example.com"

        assert c.get(f"/api/v1/environments/{prod_env.id}").status_code == 403
        assert (
            c.put(
                f"/api/v1/environments/{prod_env.id}",
                json={"base_url": "http://evil.example.com"},
            ).status_code
            == 403
        )
        assert (
            c.post(
                "/api/v1/environments/db-test",
                json={"environment_id": prod_env.id, "db_type": "mysql", "host": "db"},
            ).status_code
            == 403
        )
        assert c.delete(f"/api/v1/environments/{prod_env.id}").status_code == 403

        assert c.get(f"/api/v1/environments/{env_b.id}").status_code == 200
        assert (
            c.put(
                f"/api/v1/environments/{env_b.id}",
                json={"base_url": "http://b.example.com/v2"},
            ).status_code
            == 403
        )
        assert (
            c.post(
                "/api/v1/environments/db-test",
                json={"environment_id": env_b.id, "db_type": "mysql", "host": "db"},
            ).status_code
            == 403
        )
        assert c.delete(f"/api/v1/environments/{env_b.id}").status_code == 403

    # Project developer can read masked env_b and preserve "****" on PUT, but cannot delete.
    with _client_as(db_session, dev_b) as c_dev:
        detail_dev = c_dev.get(f"/api/v1/environments/{env_b.id}")
        assert detail_dev.status_code == 200
        assert detail_dev.json()["data"]["variables"]["epToken"] == "****"

        upd = c_dev.put(
            f"/api/v1/environments/{env_b.id}",
            json={"variables": {"epToken": "****", "baseUrl": "http://b.example.com/v2"}},
        )
        assert upd.status_code == 200
        db_session.refresh(env_b)
        assert env_b.variables["epToken"] == "proj-b-secret"
        assert env_b.variables["baseUrl"] == "http://b.example.com/v2"
        assert c_dev.delete(f"/api/v1/environments/{env_b.id}").status_code == 403

    with _client_as(db_session, admin) as c_admin:
        detail = c_admin.get(f"/api/v1/environments/{prod_env.id}")
        assert detail.status_code == 200
        assert detail.json()["data"]["variables"]["epToken"] == "super-secret-token"


def test_h01_variables_isolation_and_global_protection(db_session):
    _, outsider, p_a, p_b = _seed_users_and_projects(db_session)
    g_secret = GlobalVariable(name="epToken", value="secret-val", scope="global", var_type="string")
    v_a = GlobalVariable(name="keyA", value="valA", scope="workspace", project_id=p_a.id, var_type="string")
    v_b = GlobalVariable(name="keyB", value="valB", scope="workspace", project_id=p_b.id, var_type="string")
    db_session.add_all([g_secret, v_a, v_b])
    db_session.commit()

    with _client_as(db_session, outsider) as c:
        res = c.get("/api/v1/variables")
        assert res.status_code == 200
        by_name = {item["name"]: item["value"] for item in res.json()["data"]}
        assert by_name["epToken"] == "****"
        assert "keyB" in by_name
        assert "keyA" not in by_name

        # 不能读写其他项目变量或修改全局变量
        assert c.get(f"/api/v1/variables/{v_a.id}").status_code == 403
        assert c.put(f"/api/v1/variables/{g_secret.id}", json={"value": "hacked"}).status_code == 403
        assert c.delete(f"/api/v1/variables/{g_secret.id}").status_code == 403
        assert c.post("/api/v1/variables", json={"name": "g2", "value": "x", "scope": "global"}).status_code == 403


def test_h01_mock_crud_protected_but_mock_dispatch_public(db_session):
    _, outsider, p_a, _ = _seed_users_and_projects(db_session)
    cfg = MockConfig(
        name="orders-mock",
        method="GET",
        path="/orders/ping",
        status_code=200,
        response_body='{"pong":true}',
        is_enabled=True,
        project_id=p_a.id,
    )
    db_session.add(cfg)
    db_session.commit()

    with _client_as(db_session, outsider) as c:
        assert c.get(f"/api/v1/mock-service/{cfg.id}").status_code == 403
        assert c.delete(f"/api/v1/mock-service/{cfg.id}").status_code == 403
        assert c.get("/api/v1/mock-service").json()["total"] == 0
        # 公开 Mock 分发端点仍可被调用
        mock_res = c.get("/api/v1/mock-service/mock/orders/ping")
        assert mock_res.status_code == 200
        assert mock_res.json() == {"pong": True}


def test_h01_project_scoped_modules_reject_outsider(db_session):
    _, outsider, p_a, _ = _seed_users_and_projects(db_session)
    grp = ApiGroup(path="sec", name="sec", project_id=p_a.id, created_by="b4-admin")
    ac = ApiCaseRecord(title="ac", method="GET", url="/a", project_id=p_a.id, created_by="b4-admin")
    fc = FunctionalTestCase(title="fc", project_id=p_a.id, created_by="b4-admin")
    req = Requirement(title="req", project_id=p_a.id, created_by="b4-admin")
    sess = TestDesignSession(title="ds", project_id=p_a.id, created_by="b4-admin")
    kb = KnowledgeBase(name="kb", project_id=p_a.id, created_by="b4-admin")
    step = StepLibrary(name="st", project_id=p_a.id, steps=[])
    ui_case = UiTestCase(title="uc", url="http://example.com", project_id=p_a.id, steps=[])
    rec = UiTestRecord(
        case_id="uc-1",
        case_title="uc",
        project_id=p_a.id,
        url="http://example.com",
        status="passed",
    )
    inv = AIInvocation(model="gpt-4", provider="openai", invoked_by="b4-admin")
    db_session.add_all([grp, ac, fc, req, sess, kb, step, ui_case, rec, inv])
    db_session.flush()
    bl = VisualBaseline(ui_test_case_id=ui_case.id, name="b1", baseline_image="AAAA")
    db_session.add(bl)
    db_session.commit()

    with _client_as(db_session, outsider) as c:
        assert c.put(f"/api/v1/api-groups/{grp.id}", json={"name": "x"}).status_code == 403
        assert c.get(f"/api/v1/api-cases/{ac.id}").status_code == 403
        assert c.get(f"/api/v1/functional-test-cases/{fc.id}").status_code == 403
        assert c.get(f"/api/v1/requirements/{req.id}").status_code == 403
        assert c.get(f"/api/v1/test-design/sessions/{sess.id}").status_code == 403
        assert c.get(f"/api/v1/knowledge-bases/{kb.id}").status_code == 403
        assert c.get(f"/api/v1/step-library/{step.id}").status_code == 403
        assert c.get(f"/api/v1/ui-test-records/{rec.id}").status_code == 403
        assert c.get(f"/api/v1/ui-test-records/{rec.id}/junit").status_code == 403
        assert c.delete(f"/api/v1/visual-regression/baselines/{bl.id}").status_code == 403
        assert c.get("/api/v1/visual-regression/baselines").json()["total"] == 0
        assert c.post("/api/v1/knowledge/defects", json={"title": "d", "description": "desc", "pattern_type": "x", "project_id": p_a.id}).status_code == 403
        assert c.post("/api/v1/capture/import", json={"project_id": p_a.id, "endpoints": []}).status_code == 403
        assert c.post("/api/v1/ai/import-cases", json={"project_id": p_a.id, "cases": []}).status_code == 403
        assert c.get("/api/v1/ai-ops/invocations").status_code == 403
        assert c.get("/api/v1/ai-ops/stats").status_code == 403
        assert c.post(f"/api/v1/ai-ops/invocations/{inv.id}/feedback", json={"accepted": True}).status_code == 403


def test_h20_migrate_sqlite_to_oracle_identity_reset_and_syspath():
    from scripts.migrate_sqlite_to_oracle import _reset_oracle_identity_sequences

    meta = MetaData()
    tbl = Table(
        "job_events",
        meta,
        Column("id", Integer, Identity(), primary_key=True),
    )
    conn = MagicMock()
    conn.dialect.name = "oracle"
    reset_cols = _reset_oracle_identity_sequences(conn, [tbl])
    assert reset_cols == ["job_events.id"]
    sql = str(conn.execute.call_args[0][0])
    assert "START WITH LIMIT VALUE" in sql
    assert "ALTER TABLE job_events MODIFY" in sql

    # 非 Oracle 方言跳过
    sqlite_engine = create_engine("sqlite://", poolclass=StaticPool)
    with sqlite_engine.connect() as sc:
        assert _reset_oracle_identity_sequences(sc, [tbl]) == []
    sqlite_engine.dispose()


def test_h21_docker_compose_and_precommit_hardening():
    assert (REPO_ROOT / ".dockerignore").is_file()
    dockerignore = (REPO_ROOT / ".dockerignore").read_text(encoding="utf-8")
    assert ".env" in dockerignore
    assert "*.db" in dockerignore

    backend_df = (REPO_ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
    frontend_df = (REPO_ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")
    assert "USER appuser" in backend_df
    assert "USER node" in frontend_df

    compose = yaml.safe_load((REPO_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    services = compose["services"]
    for infra, port_prefix in (
        ("oracle", "127.0.0.1:1521:"),
        ("redis", "127.0.0.1:6379:"),
        ("minio", "127.0.0.1:9000:"),
    ):
        ports = [str(p) for p in services[infra]["ports"]]
        assert any(p.startswith(port_prefix) for p in ports), f"{infra} port not loopback-bound"
    assert "--requirepass" in " ".join(services["redis"]["command"])
    backend_env = "\n".join(str(x) for x in services["backend"]["environment"])
    assert "AIRETEST_SERVER_PROCESS=1" in backend_env
    assert "URL_ALLOW_PRIVATE=" in backend_env
    assert "ALLOW_SYNC_EXECUTION=" in backend_env
    assert "DEBUG=" in backend_env
    assert "REDIS_PASSWORD" in backend_env

    hook = REPO_ROOT / ".githooks" / "pre-commit"
    mode = hook.stat().st_mode
    assert mode & stat.S_IXUSR
    hook_text = hook.read_text(encoding="utf-8")
    assert "PRIVATE KEY" in hook_text
    assert "eyJ" in hook_text


def test_h22_restore_local_resolves_relative_sqlite_url():
    script = (REPO_ROOT / "scripts" / "restore-local.ps1").read_text(encoding="utf-8")
    assert "sqlite:///" in script
    assert "DATABASE_URL" in script
    assert "$projectRoot" in script
    assert "GetFullPath" in script
