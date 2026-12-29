"""Batch 3-A P0 security regression tests (C-01, C-02, C-05, C-07, C-13)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import insert, select

from app.config import Settings
from app.core.exceptions import ForbiddenError
from app.database import get_db
from app.main import create_app
from app.models.api_token import ApiToken
from app.models.db_assertion import DbAssertion
from app.models.environment import Environment
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.role import Role, user_role
from app.models.test_case import TestCase as ApiTestCase
from app.models.user import User
from app.services import auto_test_service
from app.services.auth_service import get_current_user
from app.services.db_tester import DatabaseConfig, DatabaseTester
from app.services.security.secret_crypto import encrypt_db_config

_VALID_ENC_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
_VALID_JWT_KEY = "production-jwt-secret-key-with-at-least-32-bytes"


def _make_user(user_id: str, *, superuser: bool = False) -> User:
    return User(
        id=user_id,
        username=user_id,
        email=f"{user_id}@test.local",
        hashed_password="not-used",
        is_active=True,
        is_superuser=superuser,
    )


def _client_for(db_session, current: dict[str, User]) -> TestClient:
    app = create_app()

    def override_db():
        yield db_session

    def override_user():
        return current["user"]

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


# ---------------------------------------------------------------------------
# [C-01] API Token ownership & scope validation
# ---------------------------------------------------------------------------
def test_c01_api_token_ownership_and_scopes(db_session):
    alice = _make_user("c01-alice")
    bob = _make_user("c01-bob")
    admin = _make_user("c01-admin", superuser=True)
    db_session.add_all([alice, bob, admin])
    db_session.commit()

    current = {"user": alice}
    with _client_for(db_session, current) as client:
        # Cannot forge token for superuser
        resp = client.post(
            "/api/v1/api-tokens",
            json={
                "name": "forged",
                "scopes": ["test-cases:execute"],
                "user_id": admin.id,
            },
        )
        assert resp.status_code == 403

        # Cannot request unknown scope
        resp = client.post(
            "/api/v1/api-tokens",
            json={"name": "bad-scope", "scopes": ["admin:*"]},
        )
        assert resp.status_code == 422

        # Creating without user_id binds to current_user
        resp = client.post(
            "/api/v1/api-tokens",
            json={"name": "alice-tok", "scopes": ["test-cases:execute"]},
        )
        assert resp.status_code == 200, resp.text
        alice_tok_id = resp.json()["data"]["id"]
        assert db_session.get(ApiToken, alice_tok_id).user_id == alice.id

        # Bob creates his own token
        current["user"] = bob
        resp = client.post(
            "/api/v1/api-tokens",
            json={"name": "bob-tok", "scopes": ["ci:trigger"]},
        )
        assert resp.status_code == 200
        bob_tok_id = resp.json()["data"]["id"]

        # Bob only sees his own token and cannot delete Alice's
        listed = client.get("/api/v1/api-tokens").json()["data"]
        assert [item["id"] for item in listed] == [bob_tok_id]
        assert client.delete(f"/api/v1/api-tokens/{alice_tok_id}").status_code == 403

        # Superuser sees both and can revoke
        current["user"] = admin
        listed_admin = client.get("/api/v1/api-tokens").json()["data"]
        assert {item["id"] for item in listed_admin} == {alice_tok_id, bob_tok_id}
        assert client.delete(f"/api/v1/api-tokens/{alice_tok_id}").status_code == 200


# ---------------------------------------------------------------------------
# [C-02] RBAC & project membership privilege escalation
# ---------------------------------------------------------------------------
def test_c02_users_and_roles_block_privilege_escalation(db_session):
    manager = _make_user("c02-manager")
    target = _make_user("c02-target")
    admin = _make_user("c02-admin", superuser=True)
    mgr_role = Role(
        id="c02-role-mgr",
        name="delegated-admin",
        permissions=["user:manage", "role:manage", "role:read"],
    )
    wild_role = Role(
        id="c02-role-wild",
        name="wildcard-role",
        permissions=["*"],
    )
    db_session.add_all([manager, target, admin, mgr_role, wild_role])
    db_session.flush()
    db_session.execute(
        insert(user_role),
        [{"user_id": manager.id, "role_id": mgr_role.id}],
    )
    db_session.commit()

    current = {"user": manager}
    with _client_for(db_session, current) as client:
        # Cannot create superuser
        assert (
            client.post(
                "/api/v1/users",
                json={
                    "username": "evil-su",
                    "email": "evil@test.local",
                    "password": "Password123!",
                    "is_superuser": True,
                },
            ).status_code
            == 403
        )
        # Cannot promote self or edit/delete superuser
        assert (
            client.put(
                f"/api/v1/users/{manager.id}", json={"is_superuser": True}
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/v1/users/{admin.id}", json={"password": "ResetPassword123!"}
            ).status_code
            == 403
        )
        assert client.delete(f"/api/v1/users/{admin.id}").status_code == 403

        # Cannot assign wildcard role (and existing roles stay intact)
        assert (
            client.post(
                f"/api/v1/users/{manager.id}/roles",
                json={"role_ids": [wild_role.id]},
            ).status_code
            == 403
        )
        remaining_roles = db_session.execute(
            select(user_role.c.role_id).where(user_role.c.user_id == manager.id)
        ).scalars().all()
        assert remaining_roles == [mgr_role.id]

        # Cannot create/update/delete wildcard role
        assert (
            client.post(
                "/api/v1/roles",
                json={"name": "bad-wild", "permissions": ["*"]},
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/v1/roles/{mgr_role.id}", json={"permissions": ["*"]}
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/v1/roles/{wild_role.id}", json={"name": "hijacked"}
            ).status_code
            == 403
        )
        assert client.delete(f"/api/v1/roles/{wild_role.id}").status_code == 403


def test_c02_project_admin_cannot_grant_or_modify_owner(db_session):
    owner = _make_user("c02-proj-owner")
    proj_admin = _make_user("c02-proj-admin")
    member = _make_user("c02-proj-member")
    project = Project(id="c02-project", name="Protected Project")
    db_session.add_all([owner, proj_admin, member, project])
    db_session.flush()
    db_session.add_all(
        [
            ProjectMember(
                project_id=project.id,
                user_id=owner.id,
                role="owner",
                created_by=owner.id,
            ),
            ProjectMember(
                project_id=project.id,
                user_id=proj_admin.id,
                role="admin",
                created_by=owner.id,
            ),
        ]
    )
    db_session.commit()

    current = {"user": proj_admin}
    with _client_for(db_session, current) as client:
        assert (
            client.post(
                f"/api/v1/projects/{project.id}/members",
                json={"user_id": member.id, "role": "owner"},
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/v1/projects/{project.id}/members/{proj_admin.id}",
                json={"role": "owner"},
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/v1/projects/{project.id}/members/{owner.id}",
                json={"role": "viewer"},
            ).status_code
            == 403
        )
        assert (
            client.delete(
                f"/api/v1/projects/{project.id}/members/{owner.id}"
            ).status_code
            == 403
        )

        # Owner can promote another member to owner
        current["user"] = owner
        assert (
            client.post(
                f"/api/v1/projects/{project.id}/members",
                json={"user_id": member.id, "role": "owner"},
            ).status_code
            == 200
        )


# ---------------------------------------------------------------------------
# [C-05] DB password rebinding, SQLite path restriction & source allowlist
# ---------------------------------------------------------------------------
def test_c05_db_password_rebinding_and_sqlite_path_blocked(
    db_session, monkeypatch, tmp_path
):
    admin = _make_user("c05-admin", superuser=True)
    env = Environment(
        id="c05-env",
        name="prod-db",
        base_url="https://api.example.com",
        variables={},
        db_config=encrypt_db_config(
            {
                "db_type": "mysql",
                "host": "db.internal",
                "port": 3306,
                "username": "app",
                "password": "TopSecretDbPassword!",
                "database": "app_db",
            }
        ),
    )
    db_session.add_all([admin, env])
    db_session.commit()

    called = {"probe": False}

    def fake_probe(config):
        called["probe"] = True
        from app.services.db_probe import ConnectionProbeResult

        return ConnectionProbeResult(ok=True, db_type=config.db_type)

    monkeypatch.setattr(
        "app.api.v1.environments.probe_database_connection", fake_probe
    )

    current = {"user": admin}
    with _client_for(db_session, current) as client:
        # Changing host while reusing "****" must be rejected
        resp = client.post(
            "/api/v1/environments/db-test",
            json={
                "environment_id": env.id,
                "db_type": "mysql",
                "host": "attacker.example.com",
                "port": 3306,
                "username": "app",
                "password": "****",
                "database": "app_db",
            },
        )
        assert resp.status_code == 422
        assert called["probe"] is False

        # Same connection identity succeeds
        resp = client.post(
            "/api/v1/environments/db-test",
            json={
                "environment_id": env.id,
                "db_type": "mysql",
                "host": "db.internal",
                "port": 3306,
                "user": "app",
                "password": "****",
                "database": "app_db",
            },
        )
        assert resp.status_code == 200, resp.text
        assert called["probe"] is True

        # Updating environment with changed host + "****" is rejected
        resp = client.put(
            f"/api/v1/environments/{env.id}",
            json={
                "db_config": {
                    "db_type": "mysql",
                    "host": "evil.example.com",
                    "port": 3306,
                    "username": "app",
                    "password": "****",
                    "database": "app_db",
                }
            },
        )
        assert resp.status_code == 422

        # API rejects local SQLite file path when allowlist is empty
        local_db = tmp_path / "secret.db"
        resp = client.post(
            "/api/v1/environments/db-test",
            json={"db_type": "sqlite", "database": str(local_db)},
        )
        assert resp.status_code == 422

    # URI trick rejected even by DatabaseTester.build_url
    with pytest.raises(ValueError):
        DatabaseTester().build_url(
            DatabaseConfig(db_type="sqlite", database="file:/etc/passwd?mode=ro")
        )


def test_c05_analyze_source_allowlist_and_production_fail_closed(
    monkeypatch, tmp_path
):
    allowed_dir = tmp_path / "allowed"
    denied_dir = tmp_path / "denied"
    allowed_dir.mkdir()
    denied_dir.mkdir()

    monkeypatch.setattr(
        auto_test_service,
        "get_settings",
        lambda: SimpleNamespace(
            AUTO_TEST_ALLOWED_SOURCE_ROOTS=str(allowed_dir),
            ENVIRONMENT="development",
        ),
    )
    assert auto_test_service.analyze_source(str(allowed_dir)).source_path == str(
        allowed_dir.resolve()
    )
    with pytest.raises(ForbiddenError):
        auto_test_service.analyze_source(str(denied_dir))

    monkeypatch.setattr(
        auto_test_service,
        "get_settings",
        lambda: SimpleNamespace(
            AUTO_TEST_ALLOWED_SOURCE_ROOTS="",
            ENVIRONMENT="production",
        ),
    )
    with pytest.raises(ForbiddenError):
        auto_test_service.analyze_source(str(allowed_dir))


# ---------------------------------------------------------------------------
# [C-07] Import API & DB Assertions project/execution authorization
# ---------------------------------------------------------------------------
def test_c07_import_and_db_assertions_enforce_authz(db_session):
    outsider = _make_user("c07-outsider")
    tester = _make_user("c07-tester")
    project = Project(id="c07-project", name="Victim Project")
    victim_case = ApiTestCase(
        id="c07-victim-case",
        title="Victim Case",
        method="GET",
        url="/api/victim",
        group_path="core",
        project_id=project.id,
    )
    assertion = DbAssertion(
        id="c07-assertion",
        test_case_id=victim_case.id,
        name="Check row",
        sql_template="SELECT 1 as val",
        expected_result={"field": "val", "operator": "equals", "value": 1},
    )
    env = Environment(
        id="c07-env",
        name="sqlite-mem",
        base_url="http://127.0.0.1:9",
        variables={},
        db_config={"db_type": "sqlite", "database": ""},
    )
    db_session.add_all([outsider, tester, project, victim_case, assertion, env])
    db_session.flush()
    db_session.add(
        ProjectMember(
            project_id=project.id,
            user_id=tester.id,
            role="tester",
            created_by=tester.id,
        )
    )
    db_session.commit()

    current = {"user": outsider}
    with _client_for(db_session, current) as client:
        # Import endpoints deny outsider and never delete victim case
        assert (
            client.post(
                "/api/v1/import/openapi",
                json={
                    "spec": {"paths": {"/x": {"get": {"summary": "x"}}}},
                    "project_id": project.id,
                },
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/import/har/import",
                json={
                    "selected_interfaces": [{"method": "GET", "path": "/x"}],
                    "project_id": project.id,
                },
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/import/postman/import",
                json={
                    "selected_interfaces": [{"method": "GET", "path": "/x"}],
                    "project_id": project.id,
                    "root_group_path": "core",
                },
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/import/document/import",
                json={
                    "selected_interfaces": [{"method": "GET", "url": "/x"}],
                    "project_id": project.id,
                },
            ).status_code
            == 403
        )
        assert db_session.get(ApiTestCase, victim_case.id) is not None

        # db_assertions CRUD denies outsider
        assert (
            client.get(
                "/api/v1/db-assertions", params={"test_case_id": victim_case.id}
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/v1/db-assertions",
                json={
                    "test_case_id": victim_case.id,
                    "name": "evil",
                    "sql_template": "SELECT 1",
                },
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/v1/db-assertions/{assertion.id}",
                json={"name": "tampered"},
            ).status_code
            == 403
        )
        assert (
            client.delete(f"/api/v1/db-assertions/{assertion.id}").status_code == 403
        )

        # Project tester without db:execute still cannot execute workspace DB query
        current["user"] = tester
        assert (
            client.post(
                f"/api/v1/db-assertions/{assertion.id}/test",
                params={"env_id": env.id},
            ).status_code
            == 403
        )


# ---------------------------------------------------------------------------
# [C-13] Staging & production SECRET_KEY placeholder blacklist + length check
# ---------------------------------------------------------------------------
def test_c13_secret_key_hardening():
    base = {
        "_env_file": None,
        "DEBUG": False,
        "DATABASE_URL": "oracle+oracledb://u:p@oracle:1521/?service_name=FREEPDB1",
        "CORS_ORIGINS": "https://app.example.com",
        "URL_ALLOW_PRIVATE": False,
        "SECRET_ENCRYPTION_KEY": _VALID_ENC_KEY,
        "ALLOW_SYNC_EXECUTION": False,
        "TASK_DISPATCH_MODE": "celery",
        "TASK_FALLBACK_MODE": "disabled",
        "TASK_EAGER_IN_TESTS": False,
        "CELERY_BROKER_URL": "redis://redis:6379/0",
        "CELERY_RESULT_BACKEND": "redis://redis:6379/0",
    }
    for weak in (
        "dev-secret-change-in-production",
        "change-this-to-a-random-secret-key",
        "short-key",
    ):
        with pytest.raises(PydanticValidationError):
            Settings(**base, ENVIRONMENT="production", SECRET_KEY=weak)
        with pytest.raises(PydanticValidationError):
            Settings(
                _env_file=None,
                ENVIRONMENT="staging",
                SECRET_KEY=weak,
            )

    assert (
        Settings(**base, ENVIRONMENT="production", SECRET_KEY=_VALID_JWT_KEY).SECRET_KEY
        == _VALID_JWT_KEY
    )

    compose_path = Path(__file__).resolve().parents[2] / "docker-compose.yml"
    assert "change-this-to-a-random-secret-key" not in compose_path.read_text(
        encoding="utf-8"
    )
