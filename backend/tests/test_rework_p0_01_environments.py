"""Rework P0-01 tests: /environments and /environments/db-test ownership & authz."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import create_app
from app.models.environment import Environment
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.user import User
from app.services.auth_service import get_current_user
from app.services.security.secret_crypto import encrypt_db_config


def _client_as(db_session, user: User) -> TestClient:
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _seed(db_session):
    admin = User(
        id="p001-admin",
        username="p001admin",
        email="p001admin@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=True,
    )
    viewer = User(
        id="p001-viewer",
        username="p001viewer",
        email="p001viewer@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=False,
    )
    dev = User(
        id="p001-dev",
        username="p001dev",
        email="p001dev@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=False,
    )
    outsider = User(
        id="p001-outsider",
        username="p001outsider",
        email="p001outsider@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=False,
    )
    proj = Project(id="p001-proj", name="P001项目")
    other_proj = Project(id="p001-other-proj", name="其他项目")
    db_session.add_all([admin, viewer, dev, outsider, proj, other_proj])
    db_session.flush()
    db_session.add_all([
        ProjectMember(project_id=proj.id, user_id=viewer.id, role="viewer"),
        ProjectMember(project_id=proj.id, user_id=dev.id, role="developer"),
        ProjectMember(project_id=other_proj.id, user_id=outsider.id, role="developer"),
    ])
    db_session.commit()
    return admin, viewer, dev, outsider, proj, other_proj


def test_environment_isolation_and_db_test_authz(db_session, monkeypatch):
    admin, viewer, dev, outsider, proj, other_proj = _seed(db_session)

    admin_env = Environment(
        name="admin-private-env",
        base_url="http://admin.internal",
        variables={"api_token": "adm-secret"},
        db_config=encrypt_db_config({
            "db_type": "mysql",
            "host": "db.admin.internal",
            "port": 3306,
            "username": "root",
            "password": "admin-db-password",
            "database": "adm_db",
        }),
        created_by=admin.id,
        project_id=None,
    )
    proj_env = Environment(
        name="proj-env",
        base_url="http://proj.example.com",
        variables={"token": "proj-secret", "normal": "ok"},
        db_config=encrypt_db_config({
            "db_type": "mysql",
            "host": "db.proj.internal",
            "port": 3306,
            "username": "app",
            "password": "proj-db-password",
            "database": "proj_db",
        }),
        created_by=admin.id,
        project_id=proj.id,
    )
    legacy_env = Environment(
        name="legacy-unowned",
        base_url="http://legacy.example.com",
        variables={"token": "legacy-secret"},
        created_by=None,
        project_id=None,
    )
    db_session.add_all([admin_env, proj_env, legacy_env])
    db_session.commit()

    probe_calls: list[dict] = []

    class _FakeProbeResult:
        def to_dict(self):
            return {"ok": True, "message": "connected"}

    def _fake_probe(config):
        probe_calls.append({"host": config.host, "password": config.password})
        return _FakeProbeResult()

    monkeypatch.setattr(
        "app.api.v1.environments.probe_database_connection",
        _fake_probe,
    )

    # Outsider cannot see any of admin_env / proj_env / legacy_env
    with _client_as(db_session, outsider) as c_out:
        listed = c_out.get("/api/v1/environments")
        assert listed.status_code == 200
        assert listed.json()["total"] == 0
        assert listed.json()["data"] == []

        for target in (admin_env, proj_env, legacy_env):
            assert c_out.get(f"/api/v1/environments/{target.id}").status_code == 403
            assert c_out.put(f"/api/v1/environments/{target.id}", json={"name": "hack"}).status_code == 403
            assert (
                c_out.post(
                    "/api/v1/environments/db-test",
                    json={
                        "environment_id": target.id,
                        "db_type": "mysql",
                        "host": "db.admin.internal",
                        "port": 3306,
                        "user": "root",
                        "password": "****",
                        "database": "adm_db",
                    },
                ).status_code
                == 403
            )
        assert probe_calls == []

        # Non-existent environment_id returns 404 (not probing)
        assert (
            c_out.post(
                "/api/v1/environments/db-test",
                json={"environment_id": "nonexistent-env-id", "db_type": "mysql", "host": "db"},
            ).status_code
            == 404
        )
        assert probe_calls == []

        # Filtering by foreign project_id is forbidden
        assert c_out.get(f"/api/v1/environments?project_id={proj.id}").status_code == 403

        # Cannot create or probe inside a foreign project
        assert (
            c_out.post(
                "/api/v1/environments",
                json={"name": "bad", "base_url": "http://ok.example.com", "project_id": proj.id},
            ).status_code
            == 403
        )
        assert (
            c_out.post(
                "/api/v1/environments/db-test",
                json={"project_id": proj.id, "db_type": "mysql", "host": "db"},
            ).status_code
            == 403
        )

        # Personal env owned by outsider is visible and editable by outsider
        created = c_out.post(
            "/api/v1/environments",
            json={
                "name": "my-personal-env",
                "base_url": "http://personal.example.com",
                "variables": {"api_token": "my-secret"},
            },
        )
        assert created.status_code == 200
        my_env_id = created.json()["data"]["id"]
        assert created.json()["data"]["created_by"] == outsider.id
        assert created.json()["data"]["variables"]["api_token"] == "****"

        assert c_out.put(f"/api/v1/environments/{my_env_id}", json={"name": "renamed"}).status_code == 200
        # Moving personal env into foreign project is forbidden
        assert c_out.put(f"/api/v1/environments/{my_env_id}", json={"project_id": proj.id}).status_code == 403
        # Moving personal env into own project succeeds
        assert c_out.put(f"/api/v1/environments/{my_env_id}", json={"project_id": other_proj.id}).status_code == 200

    # Project viewer: read-only masked access to proj_env, blocked from PUT/db-test
    with _client_as(db_session, viewer) as c_view:
        listed = c_view.get("/api/v1/environments")
        assert listed.status_code == 200
        assert [r["id"] for r in listed.json()["data"]] == [proj_env.id]
        detail = c_view.get(f"/api/v1/environments/{proj_env.id}")
        assert detail.status_code == 200
        assert detail.json()["data"]["variables"]["token"] == "****"
        assert c_view.put(f"/api/v1/environments/{proj_env.id}", json={"name": "no"}).status_code == 403
        assert (
            c_view.post(
                "/api/v1/environments/db-test",
                json={
                    "environment_id": proj_env.id,
                    "db_type": "mysql",
                    "host": "db.proj.internal",
                    "port": 3306,
                    "user": "app",
                    "password": "****",
                    "database": "proj_db",
                },
            ).status_code
            == 403
        )
        assert probe_calls == []

    # Project developer: can db-test proj_env with masked password (same target)
    with _client_as(db_session, dev) as c_dev:
        resp = c_dev.post(
            "/api/v1/environments/db-test",
            json={
                "environment_id": proj_env.id,
                "db_type": "mysql",
                "host": "db.proj.internal",
                "port": 3306,
                "user": "app",
                "password": "****",
                "database": "proj_db",
            },
        )
        assert resp.status_code == 200
        assert probe_calls == [{"host": "db.proj.internal", "password": "proj-db-password"}]
