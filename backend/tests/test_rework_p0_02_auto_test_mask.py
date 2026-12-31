"""Rework P0-02 tests: prevent masked **** values from overwriting sensitive fields on apply-fixes."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import create_app
from app.models.change_log import InterfaceChangeLog
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.test_case import TestCase
from app.models.user import User
from app.services.auth_service import get_current_user


def _client_as(db_session, user: User) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _seed(db_session):
    dev = User(
        id="p002-dev",
        username="p002dev",
        email="p002dev@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=False,
    )
    proj = Project(id="p002-proj", name="P002项目")
    db_session.add_all([dev, proj])
    db_session.flush()
    db_session.add(ProjectMember(project_id=proj.id, user_id=dev.id, role="developer"))
    case = TestCase(
        id="p002-case-1",
        project_id=proj.id,
        title="登录接口",
        group_path="p002grp",
        method="POST",
        url="/api/login",
        params={"token": "REAL_QUERY_TOKEN", "page": "1"},
        body={
            "username": "alice",
            "password": "REAL_PASSWORD_123",
            "client_token": "REAL_CLIENT_TOKEN_456",
            "extra": "not_an_int",
            "nested": {"api_secret": "REAL_NESTED_SECRET", "flag": False},
        },
        is_active=True,
    )
    db_session.add(case)
    db_session.commit()
    return dev, case


def test_apply_fixes_preserves_masked_values_sent_directly(db_session):
    dev, case = _seed(db_session)
    with _client_as(db_session, dev) as c:
        resp = c.post(
            "/api/v1/auto-test/apply-fixes",
            json={
                "fixes": [
                    {
                        "case_id": case.id,
                        "params": {"token": "****", "page": "2"},
                        "body": {
                            "username": "alice",
                            "password": "****",
                            "client_token": "****",
                            "extra": 3,
                            "nested": {"api_secret": "****", "flag": True},
                        },
                        "update_body": True,
                    }
                ]
            },
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["updated_count"] == 1

    db_session.refresh(case)
    assert case.params == {"token": "REAL_QUERY_TOKEN", "page": "2"}
    assert case.body == {
        "username": "alice",
        "password": "REAL_PASSWORD_123",
        "client_token": "REAL_CLIENT_TOKEN_456",
        "extra": 3,
        "nested": {"api_secret": "REAL_NESTED_SECRET", "flag": True},
    }

    log = (
        db_session.query(InterfaceChangeLog)
        .filter(InterfaceChangeLog.test_case_id == case.id)
        .one()
    )
    assert log.before["body"]["password"] == "****"
    assert log.after["body"]["password"] == "****"
    assert "REAL_PASSWORD_123" not in str(log.before)
    assert "REAL_CLIENT_TOKEN_456" not in str(log.after)


def test_apply_fixes_restores_preserved_paths_when_frontend_strips_masks(db_session):
    dev, case = _seed(db_session)
    with _client_as(db_session, dev) as c:
        resp = c.post(
            "/api/v1/auto-test/apply-fixes",
            json={
                "fixes": [
                    {
                        "case_id": case.id,
                        "params": {"page": "3"},
                        "preserved_param_keys": ["token"],
                        "body": {
                            "username": "alice",
                            "extra": 7,
                            "nested": {"flag": True},
                        },
                        "update_body": True,
                        "preserved_body_paths": [
                            "password",
                            "client_token",
                            "nested.api_secret",
                        ],
                    }
                ]
            },
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["updated_count"] == 1

    db_session.refresh(case)
    assert case.params == {"token": "REAL_QUERY_TOKEN", "page": "3"}
    assert case.body["password"] == "REAL_PASSWORD_123"
    assert case.body["client_token"] == "REAL_CLIENT_TOKEN_456"
    assert case.body["nested"]["api_secret"] == "REAL_NESTED_SECRET"
    assert case.body["extra"] == 7
    assert case.body["nested"]["flag"] is True


def test_apply_fixes_rejects_unresolvable_mask_for_new_field(db_session):
    dev, case = _seed(db_session)
    with _client_as(db_session, dev) as c:
        resp = c.post(
            "/api/v1/auto-test/apply-fixes",
            json={
                "fixes": [
                    {
                        "case_id": case.id,
                        "body": {
                            "username": "alice",
                            "brand_new_secret": "****",
                        },
                        "update_body": True,
                    }
                ]
            },
        )
        assert resp.status_code == 422
        assert "****" in resp.text

    db_session.refresh(case)
    assert case.body["password"] == "REAL_PASSWORD_123"
    assert "brand_new_secret" not in case.body
