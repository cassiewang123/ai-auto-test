"""Batch 3-D1 regression tests: Backend P1 security depth & ops (H-01/H-02/H-03/H-05/H-06/H-20/H-21/H-22)."""

from __future__ import annotations

import base64
import io
import logging
import os
import stat
import sys
import zipfile
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.v1 import report_export, visual_regression
from app.config import Settings, get_settings
from app.database import Base, get_db, init_db
from app.main import create_app
from app.models.auto_test import AutoTestRun
from app.models.call_history import CallHistory
from app.models.change_log import InterfaceChangeLog
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.scheduled_task import ScheduledTask
from app.models.test_case import TestCase
from app.models.test_data_set import TestDataSet
from app.models.user import User
from app.services.auth_service import get_current_user
from app.services.requirement_document_parser import (
    DocumentParseError,
    _parse_archive_text,
    _parse_spreadsheet,
)
from app.services.security.log_sanitizer import (
    SanitizingFilter,
    install_log_sanitization,
)
from app.services.security.sql_validator import (
    SQLValidationError,
    add_limit,
    validate_sql,
)
from app.services.server_monitor import ServerConfig, ServerMonitor

_VALID_ENC_KEY = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
_VALID_JWT_KEY = "staging-jwt-secret-key-with-at-least-32-bytes"
_REPO_ROOT = Path(__file__).resolve().parents[2]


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
# [H-01] Authorization gaps & secret redaction
# ---------------------------------------------------------------------------
def test_h01_auto_test_delete_requires_admin(db_session):
    owner = _make_user("h01-at-owner")
    viewer = _make_user("h01-at-viewer")
    dev = _make_user("h01-at-dev")
    admin = _make_user("h01-at-admin")
    project = Project(id="h01-at-proj", name="at-proj")
    db_session.add_all([owner, viewer, dev, admin, project])
    db_session.add_all(
        [
            ProjectMember(project_id=project.id, user_id=viewer.id, role="viewer"),
            ProjectMember(project_id=project.id, user_id=dev.id, role="developer"),
            ProjectMember(project_id=project.id, user_id=admin.id, role="admin"),
        ]
    )
    run = AutoTestRun(
        id="h01-at-run",
        name="run-1",
        group_path="/g",
        project_id=project.id,
        source_path="/src",
        status="completed",
        created_by=owner.id,
    )
    db_session.add(run)
    db_session.commit()

    current = {"user": viewer}
    with _client_for(db_session, current) as client:
        assert client.delete(f"/api/v1/auto-test/runs/{run.id}").status_code == 403
        current["user"] = dev
        assert client.delete(f"/api/v1/auto-test/runs/{run.id}").status_code == 403
        current["user"] = admin
        assert client.delete(f"/api/v1/auto-test/runs/{run.id}").status_code == 200


def test_h01_history_recent_summary_scoped_without_project_id(db_session):
    alice = _make_user("h01-hist-alice")
    bob = _make_user("h01-hist-bob")
    proj_a = Project(id="h01-hist-pa", name="pa")
    proj_b = Project(id="h01-hist-pb", name="pb")
    db_session.add_all([alice, bob, proj_a, proj_b])
    db_session.add_all(
        [
            ProjectMember(project_id=proj_a.id, user_id=alice.id, role="viewer"),
            ProjectMember(project_id=proj_b.id, user_id=bob.id, role="viewer"),
        ]
    )
    db_session.add_all(
        [
            CallHistory(
                id="h01-ch-a",
                method="GET",
                url="https://a.example.com",
                status="passed",
                test_case_id="case-a",
                project_id=proj_a.id,
                created_by=alice.id,
            ),
            CallHistory(
                id="h01-ch-b",
                method="GET",
                url="https://b.example.com",
                status="passed",
                test_case_id="case-b",
                project_id=proj_b.id,
                created_by=bob.id,
            ),
        ]
    )
    db_session.commit()

    current = {"user": alice}
    with _client_for(db_session, current) as client:
        resp = client.get("/api/v1/history/recent-summary")
        assert resp.status_code == 200
        case_ids = {item["test_case_id"] for item in resp.json()["data"]}
        assert case_ids == {"case-a"}


def test_h01_change_logs_auth_and_redaction(db_session):
    alice = _make_user("h01-cl-alice")
    bob = _make_user("h01-cl-bob")
    proj_a = Project(id="h01-cl-pa", name="pa")
    proj_b = Project(id="h01-cl-pb", name="pb")
    db_session.add_all([alice, bob, proj_a, proj_b])
    db_session.add_all(
        [
            ProjectMember(project_id=proj_a.id, user_id=alice.id, role="viewer"),
            ProjectMember(project_id=proj_b.id, user_id=bob.id, role="viewer"),
        ]
    )
    case_a = TestCase(id="h01-cl-ca", title="a", method="GET", url="https://a", project_id=proj_a.id)
    case_b = TestCase(id="h01-cl-cb", title="b", method="GET", url="https://b", project_id=proj_b.id)
    db_session.add_all([case_a, case_b])
    db_session.add_all(
        [
            InterfaceChangeLog(
                id="h01-log-a",
                test_case_id=case_a.id,
                action="updated",
                before={"headers": {"Authorization": "Bearer secret-jwt"}, "password": "pw1"},
                after={"token": "tok-123", "safe": "ok"},
            ),
            InterfaceChangeLog(
                id="h01-log-b",
                test_case_id=case_b.id,
                action="updated",
                before={"password": "other-secret"},
                after={"safe": "b"},
            ),
        ]
    )
    db_session.commit()

    current = {"user": alice}
    with _client_for(db_session, current) as client:
        assert client.get(f"/api/v1/change-logs/{case_b.id}").status_code == 403
        assert client.get("/api/v1/change-logs/missing-case-id").status_code == 404

        resp_one = client.get(f"/api/v1/change-logs/{case_a.id}")
        assert resp_one.status_code == 200
        item = resp_one.json()["data"][0]
        assert item["before"]["headers"]["Authorization"] == "****"
        assert item["before"]["password"] == "****"
        assert item["after"]["token"] == "****"
        assert item["after"]["safe"] == "ok"

        resp_all = client.get("/api/v1/change-logs")
        assert resp_all.status_code == 200
        assert [x["test_case_id"] for x in resp_all.json()["data"]] == [case_a.id]


def test_h01_test_case_versions_roles_and_rollback_chain(db_session):
    viewer = _make_user("h01-v-viewer")
    dev = _make_user("h01-v-dev")
    admin = _make_user("h01-v-admin")
    outsider = _make_user("h01-v-outsider")
    proj_a = Project(id="h01-v-pa", name="pa")
    proj_b = Project(id="h01-v-pb", name="pb")
    db_session.add_all([viewer, dev, admin, outsider, proj_a, proj_b])
    db_session.add_all(
        [
            ProjectMember(project_id=proj_a.id, user_id=viewer.id, role="viewer"),
            ProjectMember(project_id=proj_a.id, user_id=dev.id, role="developer"),
            ProjectMember(project_id=proj_a.id, user_id=admin.id, role="admin"),
        ]
    )
    root = TestCase(
        id="h01-v-root", title="root", method="GET", url="https://a", project_id=proj_a.id, version=1
    )
    child = TestCase(
        id="h01-v-child",
        title="child",
        method="GET",
        url="https://a/2",
        project_id=proj_a.id,
        version=2,
        parent_case_id=root.id,
    )
    unrelated_same_proj = TestCase(
        id="h01-v-other", title="other", method="GET", url="https://a/other", project_id=proj_a.id, version=1
    )
    other_proj_case = TestCase(
        id="h01-v-b", title="b", method="GET", url="https://b", project_id=proj_b.id, version=1
    )
    db_session.add_all([root, child, unrelated_same_proj, other_proj_case])
    db_session.commit()

    current = {"user": outsider}
    with _client_for(db_session, current) as client:
        assert client.get(f"/api/v1/test-cases/{child.id}/versions").status_code == 403
        assert client.post(f"/api/v1/test-cases/{child.id}/submit-review").status_code == 403

        current["user"] = viewer
        assert client.get(f"/api/v1/test-cases/{child.id}/versions").status_code == 200
        assert client.post(f"/api/v1/test-cases/{child.id}/submit-review").status_code == 403

        current["user"] = dev
        assert client.post(f"/api/v1/test-cases/{child.id}/submit-review").status_code == 200
        assert client.post(f"/api/v1/test-cases/{child.id}/approve").status_code == 403
        assert client.post(f"/api/v1/test-cases/{child.id}/publish").status_code == 403
        assert client.post(f"/api/v1/test-cases/{child.id}/deprecate").status_code == 403

        # Cross-project & cross-chain rollbacks must fail
        assert (
            client.post(
                f"/api/v1/test-cases/{child.id}/rollback",
                json={"target_version_id": other_proj_case.id},
            ).status_code
            == 403
        )
        assert (
            client.post(
                f"/api/v1/test-cases/{child.id}/rollback",
                json={"target_version_id": unrelated_same_proj.id},
            ).status_code
            == 422
        )
        # Same-chain rollback succeeds
        assert (
            client.post(
                f"/api/v1/test-cases/{child.id}/rollback",
                json={"target_version_id": root.id},
            ).status_code
            == 200
        )

        current["user"] = admin
        assert client.post(f"/api/v1/test-cases/{child.id}/approve").status_code == 200
        assert client.post(f"/api/v1/test-cases/{child.id}/publish").status_code == 200
        assert client.post(f"/api/v1/test-cases/{child.id}/deprecate").status_code == 200


def test_h01_scheduled_tasks_and_test_data_isolation(db_session):
    alice = _make_user("h01-st-alice")
    bob = _make_user("h01-st-bob")
    proj_a = Project(id="h01-st-pa", name="pa")
    proj_b = Project(id="h01-st-pb", name="pb")
    db_session.add_all([alice, bob, proj_a, proj_b])
    db_session.add_all(
        [
            ProjectMember(project_id=proj_a.id, user_id=alice.id, role="developer"),
            ProjectMember(project_id=proj_b.id, user_id=bob.id, role="developer"),
        ]
    )
    case_a = TestCase(id="h01-st-ca", title="a", method="GET", url="https://a", project_id=proj_a.id)
    case_b = TestCase(id="h01-st-cb", title="b", method="GET", url="https://b", project_id=proj_b.id)
    task_b = ScheduledTask(
        id="h01-st-tb", name="b-task", mode="interval", schedule_config="300", case_ids=[case_b.id], project_id=proj_b.id
    )
    ds_a = TestDataSet(
        id="h01-td-a", name="ds-a", format="json", data='[{"x":1}]', variables=["x"], test_case_id=case_a.id
    )
    ds_b = TestDataSet(
        id="h01-td-b", name="ds-b", format="json", data='[{"y":2}]', variables=["y"], test_case_id=case_b.id
    )
    db_session.add_all([case_a, case_b, task_b, ds_a, ds_b])
    db_session.commit()

    current = {"user": alice}
    with _client_for(db_session, current) as client:
        assert client.get("/api/v1/scheduled-tasks").json()["total"] == 0
        assert (
            client.post(
                "/api/v1/scheduled-tasks",
                json={"name": "cross", "schedule_config": "300", "project_id": proj_a.id, "case_ids": [case_b.id]},
            ).status_code
            == 403
        )
        assert client.post(f"/api/v1/scheduled-tasks/{task_b.id}/run").status_code == 403
        assert client.delete(f"/api/v1/scheduled-tasks/{task_b.id}").status_code == 403

        td_list = client.get("/api/v1/test-data").json()["data"]
        assert [d["id"] for d in td_list] == [ds_a.id]
        assert client.get(f"/api/v1/test-data/{ds_b.id}").status_code == 403
        assert client.delete(f"/api/v1/test-data/{ds_b.id}").status_code == 403
        assert (
            client.post(
                "/api/v1/test-data/execute",
                json={"test_case_id": case_b.id, "data_set_id": ds_b.id},
            ).status_code
            == 403
        )


# ---------------------------------------------------------------------------
# [H-02] Child logger & exception traceback sanitization
# ---------------------------------------------------------------------------
def test_h02_log_sanitizer_child_logger_and_traceback():
    child = logging.getLogger("app.test.batch3d1_child")
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(message)s"))
    old_handlers = list(child.handlers)
    old_propagate = child.propagate
    old_level = child.level
    child.handlers = [handler]
    child.propagate = False
    child.setLevel(logging.INFO)
    try:
        install_log_sanitization()
        try:
            raise RuntimeError(
                "Authorization: Basic dXNlcjpwYXNz Cookie: sid=secret123 X-API-Key: key999 air_abcdef123456"
            )
        except RuntimeError:
            child.exception("login failed password=supersecret epToken=eptok123")

        output = stream.getvalue()
        for leaked in ("supersecret", "eptok123", "dXNlcjpwYXNz", "secret123", "key999", "air_abcdef123456"):
            assert leaked not in output
        assert "****" in output
        assert isinstance(handler.filters[0], SanitizingFilter)
    finally:
        child.handlers = old_handlers
        child.propagate = old_propagate
        child.setLevel(old_level)


# ---------------------------------------------------------------------------
# [H-03] SQL validator & dialect-aware add_limit
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "bad_sql",
    [
        "WITH d AS (DELETE FROM users RETURNING *) SELECT * FROM d",
        "SELECT 1; SELECT 2",
        "SELECT xp_cmdshell('id')",
        "SELECT pg_sleep(5)",
        "SELECT DBMS_LOCK.SLEEP(5) FROM dual",
        "SELECT UTL_HTTP.REQUEST('http://127.0.0.1') FROM dual",
    ],
)
def test_h03_sql_validator_blocks_bypasses(bad_sql):
    with pytest.raises(SQLValidationError):
        validate_sql(bad_sql)


def test_h03_add_limit_comments_and_oracle_dialect():
    assert add_limit("SELECT 1 -- trailing comment", max_rows=50) == "SELECT 1 LIMIT 50"
    assert add_limit("SELECT * FROM users;", max_rows=20, dialect="oracle") == (
        "SELECT * FROM users FETCH FIRST 20 ROWS ONLY"
    )
    assert add_limit("SELECT * FROM users", max_rows=20, dialect="dm") == (
        "SELECT * FROM users FETCH FIRST 20 ROWS ONLY"
    )


# ---------------------------------------------------------------------------
# [H-05] ServerMonitor RejectPolicy, staging validation, registration gate
# ---------------------------------------------------------------------------
def test_h05_server_monitor_reject_policy_and_key_path(monkeypatch):
    fake_paramiko = MagicMock()
    fake_client = MagicMock()
    fake_paramiko.SSHClient.return_value = fake_client
    monkeypatch.setitem(sys.modules, "paramiko", fake_paramiko)

    monitor = ServerMonitor()
    monitor.connect(ServerConfig(host="10.0.0.1", username="u", password="p"))
    fake_client.load_system_host_keys.assert_called_once()
    fake_client.set_missing_host_key_policy.assert_called_once_with(
        fake_paramiko.RejectPolicy.return_value
    )

    with pytest.raises(ValueError, match="路径穿越"):
        monitor.connect(ServerConfig(host="h", username="u", key_path="/tmp/../etc/passwd"))

    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("URL_ALLOW_PRIVATE", "false")
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    monkeypatch.setenv("DATABASE_URL", "oracle+oracledb://u:p@oracle:1521/?service_name=FREEPDB1")
    monkeypatch.setenv("SECRET_KEY", _VALID_JWT_KEY)
    monkeypatch.setenv("SECRET_ENCRYPTION_KEY", _VALID_ENC_KEY)
    monkeypatch.setenv("ALLOW_SYNC_EXECUTION", "false")
    monkeypatch.setenv("TASK_DISPATCH_MODE", "celery")
    monkeypatch.setenv("TASK_FALLBACK_MODE", "disabled")
    monkeypatch.setenv("TASK_EAGER_IN_TESTS", "false")
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://redis:6379/0")
    monkeypatch.setenv("CELERY_RESULT_BACKEND", "redis://redis:6379/0")
    get_settings.cache_clear()
    try:
        with pytest.raises(ValueError, match="非开发环境"):
            monitor.connect(ServerConfig(host="h", username="u", key_path="/tmp/key"))
    finally:
        get_settings.cache_clear()


def test_h05_staging_enforces_production_rules():
    with pytest.raises(PydanticValidationError):
        Settings(
            _env_file=None,
            ENVIRONMENT="staging",
            SECRET_KEY=_VALID_JWT_KEY,
            DEBUG=True,
            URL_ALLOW_PRIVATE=True,
        )


def test_h05_registration_gate_and_password_length(db_session, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "staging")
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("URL_ALLOW_PRIVATE", "false")
    monkeypatch.setenv("CORS_ORIGINS", "https://app.example.com")
    monkeypatch.setenv("DATABASE_URL", "oracle+oracledb://u:p@oracle:1521/?service_name=FREEPDB1")
    monkeypatch.setenv("SECRET_KEY", _VALID_JWT_KEY)
    monkeypatch.setenv("SECRET_ENCRYPTION_KEY", _VALID_ENC_KEY)
    monkeypatch.setenv("ALLOW_SYNC_EXECUTION", "false")
    monkeypatch.setenv("TASK_DISPATCH_MODE", "celery")
    monkeypatch.setenv("TASK_FALLBACK_MODE", "disabled")
    monkeypatch.setenv("TASK_EAGER_IN_TESTS", "false")
    monkeypatch.setenv("CELERY_BROKER_URL", "redis://redis:6379/0")
    monkeypatch.setenv("CELERY_RESULT_BACKEND", "redis://redis:6379/0")
    monkeypatch.delenv("ALLOW_PUBLIC_REGISTRATION", raising=False)
    get_settings.cache_clear()
    try:
        app = create_app()
        app.dependency_overrides[get_db] = lambda: (yield db_session)
        with TestClient(app) as client:
            # Short password rejected outside dev/test
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={"username": "u1", "email": "u1@test.local", "password": "short"},
                ).status_code
                == 422
            )
            # First user succeeds
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={"username": "u1", "email": "u1@test.local", "password": "StrongPassword123"},
                ).status_code
                == 200
            )
            # Second user blocked because public registration defaults False in staging
            assert (
                client.post(
                    "/api/v1/auth/register",
                    json={"username": "u2", "email": "u2@test.local", "password": "StrongPassword123"},
                ).status_code
                == 403
            )
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------------------
# [H-06] Report export escaping & upload/image/ZIP bounds
# ---------------------------------------------------------------------------
def test_h06_report_export_html_escapes_untrusted_fields():
    rendered = report_export._render_html_report(
        {
            "run_id": "<script>alert(1)</script>",
            "created_at": "<img src=x onerror=alert(1)>",
            "source": "ci&<b>bad</b>",
            "total": 1,
            "passed": 0,
            "failed": 1,
            "error": 0,
            "skipped": 0,
            "duration": 0.1,
            "pass_rate": 0.0,
            "results": [
                {
                    "title": "t",
                    "method": "GET",
                    "url": "https://x",
                    "status": "<svg onload=alert(1)>",
                    "status_code": "<script>200</script>",
                    "duration": 0.1,
                    "error": "",
                }
            ],
        }
    )
    assert "<script>alert(1)</script>" not in rendered
    assert "<img src=x" not in rendered
    assert "<svg onload=" not in rendered
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered


def test_h06_code_table_upload_limit(db_session):
    admin = _make_user("h06-admin", superuser=True)
    db_session.add(admin)
    db_session.commit()
    with _client_for(db_session, {"user": admin}) as client:
        oversized = b"a" * (10 * 1024 * 1024 + 10)
        resp = client.post(
            "/api/v1/auto-test/code-table/documents",
            files={"file": ("big.csv", oversized, "text/csv")},
        )
        assert resp.status_code == 422


def test_h06_visual_regression_size_and_zip_bomb():
    oversized_b64 = base64.b64encode(b"x" * (15 * 1024 * 1024 + 64)).decode("ascii")
    assert visual_regression.compare_images(oversized_b64, oversized_b64) == (1.0, "")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("content.xml", b"A" * (2 * 1024 * 1024))
    bomb = buf.getvalue()
    with pytest.raises(DocumentParseError, match="安全解压限制"):
        _parse_archive_text(bomb, [])
    with pytest.raises(DocumentParseError, match="安全解压限制"):
        _parse_spreadsheet(bomb, [])


# ---------------------------------------------------------------------------
# [H-20]/[H-21]/[H-22] DB init, git hook mode, obsolete scripts & CLI helper
# ---------------------------------------------------------------------------
def test_h20_h21_h22_ops_hygiene(monkeypatch):
    import app.database as db_mod

    temp_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    monkeypatch.setattr(db_mod, "engine", temp_engine)
    Base.metadata.drop_all(bind=temp_engine)
    init_db()
    table_names = set(Base.metadata.tables.keys())
    for required in (
        "api_groups",
        "requirements",
        "test_design_sessions",
        "functional_test_cases",
        "server_saved_requests",
    ):
        assert required in table_names

    hook = _REPO_ROOT / ".githooks" / "pre-commit"
    assert hook.exists()
    assert bool(os.stat(hook).st_mode & stat.S_IXUSR)

    assert not (_REPO_ROOT / "frontend" / "py_npm_install.py").exists()
    assert not (_REPO_ROOT / "frontend" / "registry_proxy.py").exists()

    import importlib.util

    script_path = _REPO_ROOT / "backend" / "scripts" / "import_postman_collection.py"
    spec = importlib.util.spec_from_file_location("import_postman_collection", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    resolved = mod._resolve_sqlite_url("sqlite:///./airetest-lite.db")
    expected = f"sqlite:///{(_REPO_ROOT / 'airetest-lite.db').resolve().as_posix()}"
    assert resolved == expected


def test_h02_log_sanitizer_preserves_uvicorn_access_and_color_message_args():
    import logging

    from app.services.security.log_sanitizer import SanitizingFilter

    flt = SanitizingFilter()

    access_record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:1234", "GET", "/api?token=supersecret999", "1.1", 200),
        exc_info=None,
    )
    assert flt.filter(access_record) is True
    assert isinstance(access_record.args, tuple)
    assert len(access_record.args) == 5
    assert "supersecret999" not in str(access_record.args[2])
    assert "token=****" in str(access_record.args[2])

    color_record = logging.LogRecord(
        name="uvicorn.error",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Started server process [%d]",
        args=(4242,),
        exc_info=None,
    )
    color_record.color_message = "Started server process [\x1b[36m%d\x1b[0m]"
    assert flt.filter(color_record) is True
    assert color_record.args == (4242,)
    assert color_record.getMessage() == "Started server process [4242]"
