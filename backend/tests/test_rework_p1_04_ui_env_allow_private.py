"""Rework P1-04 tests: UI test environment-level allow_private and URL policy errors."""
from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import create_app
from app.models.environment import Environment
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.ui_test_case import UiTestCase
from app.models.user import User
from app.services.auth_service import get_current_user
from app.services.security import url_policy as url_policy_mod
from app.services.ui import execution_service
from tests.test_rework_p1_02_ui_initial_url import _install_fake_playwright


def _client_as(db_session, user: User) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def test_ui_url_policy_denies_private_without_env_and_allows_with_env(
    db_session, monkeypatch
):
    # Force global URL_ALLOW_PRIVATE=False to test environment-level override
    from app import config as config_mod

    monkeypatch.setattr(
        config_mod,
        "get_settings",
        lambda: SimpleNamespace(
            URL_ALLOW_PRIVATE=False,
            URL_ALLOWED_DOMAINS="",
            URL_BLOCKED_DOMAINS="",
            URL_MAX_RESPONSE_SIZE=10 * 1024 * 1024,
        ),
    )

    state = {"gotos": [], "loaded": False, "h1": "Hello"}
    _install_fake_playwright(monkeypatch, state)

    admin = User(id="p104-admin", username="p104admin", email="a@test.com", hashed_password="", is_active=True, is_superuser=True)
    outsider = User(id="p104-out", username="p104out", email="o@test.com", hashed_password="", is_active=True, is_superuser=False)
    proj = Project(id="p104-proj", name="P104Proj")
    db_session.add_all([admin, outsider, proj])
    db_session.flush()
    db_session.add(ProjectMember(project_id=proj.id, user_id=outsider.id, role="developer"))
    priv_env = Environment(
        id="p104-priv-env",
        name="local-priv-env",
        base_url="http://127.0.0.1:18081",
        allow_private=True,
        created_by=admin.id,
        project_id=None,
    )
    db_session.add(priv_env)
    db_session.commit()

    # Outsider cannot bind admin's private allow_private=True environment
    with _client_as(db_session, outsider) as c_out:
        bad = c_out.post(
            "/api/v1/ui-test-cases",
            json={
                "title": "steal env",
                "url": "/ui-test-page",
                "project_id": proj.id,
                "environment_id": priv_env.id,
                "steps": [],
            },
        )
        assert bad.status_code == 403, bad.text

    # Unbound case hitting 127.0.0.1 is blocked with actionable guidance
    blocked = execution_service._execute_steps_with_playwright(
        url="http://127.0.0.1:18081/ui-test-page",
        browser_type="chrome",
        steps=[{"action": "assert", "selector": "h1", "value": "Hello"}],
        allow_private=False,
    )
    assert blocked["status"] in {"failed", "error"}
    assert "环境管理" in (blocked["error"] or "")
    assert "允许访问内网地址" in (blocked["error"] or "")

    # Bound case resolves relative URL and passes with allow_private=True
    with _client_as(db_session, admin) as c_admin:
        created = c_admin.post(
            "/api/v1/ui-test-cases",
            json={
                "title": "bound env case",
                "url": "/ui-test-page",
                "project_id": proj.id,
                "environment_id": priv_env.id,
                "steps": [{"action": "assert", "selector": "h1", "value": "Hello"}],
            },
        )
        assert created.status_code == 200, created.text
        case_id = created.json()["data"]["id"]
        assert created.json()["data"]["environment_id"] == priv_env.id

        run = c_admin.post(f"/api/v1/ui-test-cases/{case_id}/run")
        assert run.status_code == 200, run.text
        assert run.json()["data"]["status"] == "passed"
        assert state["gotos"] == ["http://127.0.0.1:18081/ui-test-page"]

        # Deleting environment nulls out UiTestCase.environment_id
        deleted = c_admin.delete(f"/api/v1/environments/{priv_env.id}")
        assert deleted.status_code == 200
        db_session.expire_all()
        assert db_session.get(UiTestCase, case_id).environment_id is None
    assert url_policy_mod is not None
