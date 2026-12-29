"""Batch 3-C P1 core business & engine regression tests (H-07..H-15)."""

from __future__ import annotations

from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.dialects import oracle, sqlite
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1 import execution as execution_api
from app.api.v1 import reports as reports_api
from app.api.v1 import test_design as test_design_api
from app.api.v1.ui_test_suites import SuiteCreate, SuiteUpdate, _snapshot_ui_case
from app.database import Base, get_db
from app.main import create_app
from app.models.api_group import ApiGroup
from app.models.environment import Environment
from app.models.execution_job import ExecutionJob
from app.models.functional_test_case import FunctionalTestCase
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.requirement import Requirement
from app.models.requirement_document import RequirementAnalysis
from app.models.test_case import AssertionRule, TestCase as ApiTestCase
from app.models.test_design import GeneratedCase, TestDesignSession as _TDSession
from app.models.test_plan import TestPlan as _TPlan, TestPlanItem as _TPlanItem
from app.models.test_result import TestResult as _TResult
from app.models.ui_test_case import UiTestCase
from app.models.user import User
from app.schemas.execution import ExecutionResult, RequestDefinition, ResponseData
from app.services.auth_service import get_current_user
from app.services.execution.job_service import JobService
from app.services.requirement_analysis_runner import run_analysis
from app.services.ui import execution_service as ui_exec
from app.services.ui import recording_service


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
# [H-07] execution/run/{case_id} authz & deleted environment fallback
# ---------------------------------------------------------------------------
def test_h07_run_saved_case_authz_and_deleted_env_no_500(db_session):
    outsider = _make_user("h07-outsider")
    tester = _make_user("h07-tester")
    project = Project(id="h07-proj", name="H07 Project")
    case = ApiTestCase(
        id="h07-case",
        title="Run case",
        method="GET",
        url="https://example.test/ok",
        project_id=project.id,
        environment_id="deleted-env-id",
    )
    db_session.add_all([outsider, tester, project, case])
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
        assert client.post(f"/api/v1/execution/run/{case.id}").status_code == 403

        current["user"] = tester
        fake_res = ExecutionResult(
            test_case_id=case.id,
            status="passed",
            duration=0.01,
            response=ResponseData(
                status_code=200, headers={}, body={"ok": True}, elapsed=0.01, text='{"ok":true}'
            ),
            executed_at=datetime.now(),
        )
        with patch.object(execution_api._executor, "execute", return_value=fake_res):
            resp = client.post(f"/api/v1/execution/run/{case.id}")
        assert resp.status_code == 200, resp.text
        assert resp.json()["data"]["status"] == "passed"


# ---------------------------------------------------------------------------
# [H-08] _execute_with_retry does not mutate original RequestDefinition
# ---------------------------------------------------------------------------
def test_h08_retry_passes_deep_copy_of_request_def():
    seen = []

    def fake_execute(*, request_def, assertions, variables, test_case_id=""):
        seen.append(request_def.url)
        request_def.url = "https://mutated.example/"
        return ExecutionResult(
            test_case_id=test_case_id,
            status="failed",
            duration=0.01,
            executed_at=datetime.now(),
        )

    executor = MagicMock()
    executor.execute.side_effect = fake_execute
    req_def = RequestDefinition(method="GET", url="https://original.example/api")

    execution_api._execute_with_retry(
        executor=executor,
        request_def=req_def,
        assertions=[],
        variables={},
        retry_count=1,
        retry_interval=0,
    )
    assert seen == ["https://original.example/api", "https://original.example/api"]
    assert req_def.url == "https://original.example/api"


def test_h08_perf_runner_copies_assertions_before_commit(db_session):
    from app.models.performance_test import PerformanceTest
    from app.services import perf_runner

    case = ApiTestCase(
        id="h08-case",
        title="Perf case",
        method="GET",
        url="https://example.test/perf",
    )
    db_session.add(case)
    db_session.flush()
    db_session.add(
        AssertionRule(
            test_case_id=case.id,
            assertion_type="status_code",
            operator="eq",
            expected="200",
            priority="P0",
            order=0,
        )
    )
    perf_test = PerformanceTest(
        id="h08-perf",
        name="Perf",
        case_ids=[case.id],
        config={"users": 1, "spawn_rate": 1, "duration": 1},
        status="idle",
    )
    db_session.add(perf_test)
    db_session.commit()

    captured_assertions: list[list[dict]] = []

    class _FakeExec:
        def __init__(self, **kwargs):
            pass

        def execute(self, *, request_def, assertions, variables):
            captured_assertions.append(assertions)
            return ExecutionResult(
                test_case_id=case.id,
                status="passed",
                duration=0.01,
                executed_at=datetime.now(),
            )

    class _NoCloseSession:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def close(self):
            pass

    with (
        patch.object(perf_runner, "SessionLocal", return_value=_NoCloseSession(db_session)),
        patch("test_engine.executor.TestCaseExecutor", _FakeExec),
        patch.object(perf_runner, "ServerMonitor") as mock_mon,
    ):
        mock_mon.return_value = MagicMock()
        perf_runner.execute_performance_test(perf_test.id)

    assert captured_assertions
    assert captured_assertions[0][0]["assertion_type"] == "status_code"
    assert captured_assertions[0][0]["expected"] == "200"


# ---------------------------------------------------------------------------
# [H-09] UI Suite max_workers validation & detached snapshot
# ---------------------------------------------------------------------------
def test_h09_suite_max_workers_bounds_and_snapshot(db_session):
    for bad in (-1, 0, 17, 100):
        with pytest.raises(Exception):
            SuiteCreate(name="bad", max_workers=bad)
        with pytest.raises(Exception):
            SuiteUpdate(max_workers=bad)

    case = UiTestCase(
        id="h09-ui",
        title="UI Snap",
        url="https://example.test",
        browser_type="chrome",
        steps=[],
        retry_count=2,
        retry_interval=1.5,
    )
    db_session.add(case)
    db_session.commit()
    snap = _snapshot_ui_case(case)
    db_session.expire_all()
    assert snap.id == "h09-ui"
    assert snap.retry_count == 2
    assert snap.retry_interval == 1.5


# ---------------------------------------------------------------------------
# [H-10] Playwright JS fallbacks must not false-pass when evaluate returns False
# ---------------------------------------------------------------------------
def test_h10_robust_actions_fail_when_js_returns_false(monkeypatch):
    import sys
    import types

    pw_pkg = types.ModuleType("playwright")
    pw_sync = types.ModuleType("playwright.sync_api")

    class _FakeTimeout(Exception):
        pass

    pw_sync.TimeoutError = _FakeTimeout
    monkeypatch.setitem(sys.modules, "playwright", pw_pkg)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", pw_sync)

    page = MagicMock()
    page.click.side_effect = RuntimeError("not found")
    page.locator.return_value.first.scroll_into_view_if_needed.side_effect = RuntimeError("no")
    page.locator.return_value.first.click.side_effect = RuntimeError("no")
    page.get_by_text.return_value.first.click.side_effect = RuntimeError("no")
    page.hover.side_effect = RuntimeError("not found")
    page.locator.return_value.first.hover.side_effect = RuntimeError("no")
    page.locator.return_value.first.drag_to.side_effect = RuntimeError("no")
    page.locator.return_value.first.bounding_box.return_value = None
    page.evaluate.return_value = False

    with pytest.raises(RuntimeError):
        ui_exec._robust_click(page, "#missing", "点击 不存在")
    with pytest.raises(RuntimeError):
        ui_exec._robust_hover(page, "#missing", "悬停")
    with pytest.raises(RuntimeError, match="拖拽失败"):
        ui_exec._robust_drag(page, "#src", "#dst")


# ---------------------------------------------------------------------------
# [H-11] Recording dedupe & concurrent session cap
# ---------------------------------------------------------------------------
def test_h11_recording_dedupe_and_session_cap(monkeypatch):
    sess = {"events": [], "seen_event_ids": set()}
    assert recording_service._append_recording_event(
        sess, {"event_id": 1, "action": "click", "selector": "#btn"}
    ) is True
    assert recording_service._append_recording_event(
        sess, {"event_id": 1, "action": "click", "selector": "#btn"}
    ) is False
    assert len(sess["events"]) == 1

    recording_service._recording_sessions.clear()
    try:
        for i in range(recording_service._MAX_RECORDING_SESSIONS):
            recording_service._recording_sessions[f"s-{i}"] = {
                "status": "recording",
                "stop_flag": False,
                "created_at_mono": 1e12,
                "last_polled_at": 1e12,
                "events": [],
            }
        from app.core.exceptions import ValidationError

        with pytest.raises(ValidationError, match="上限"):
            recording_service.start_recording("https://example.test", "chrome")
    finally:
        recording_service._recording_sessions.clear()


# ---------------------------------------------------------------------------
# [H-13] Rollback before terminal status on poisoned session
# ---------------------------------------------------------------------------
def test_h13_job_service_rolls_back_before_terminal_status(db_session):
    job = ExecutionJob(
        id="h13-job",
        job_type="api_case",
        status="queued",
        config={},
    )
    db_session.add(job)
    db_session.commit()

    service = JobService(db_session)

    def _poison(_job):
        # Trigger a flush failure leaving the SQLAlchemy session in PendingRollbackError state
        db_session.add(ExecutionJob(id="h13-job", job_type="api_case", status="queued", config={}))
        db_session.flush()

    with patch.object(service, "_run", side_effect=_poison):
        finished = service.execute_job(job.id, worker_id="w1")

    assert finished.status == "failed"
    assert finished.finished_at is not None


def test_h13_requirement_analysis_rolls_back_before_marking_failed(db_session):
    req = Requirement(id="h13-req", title="Req", description="text")
    analysis = RequirementAnalysis(
        id="h13-analysis",
        requirement_id=req.id,
        status="queued",
    )
    db_session.add_all([req, analysis])
    db_session.commit()

    def _boom(*args, **kwargs):
        db_session.add(Requirement(id="h13-req", title="dup", description="x"))
        db_session.flush()

    class _NoCloseSession:
        def __init__(self, inner):
            self._inner = inner

        def __getattr__(self, name):
            return getattr(self._inner, name)

        def close(self):
            pass

    with (
        patch(
            "app.services.requirement_analysis_runner.analyze_requirement",
            side_effect=_boom,
        ),
    ):
        run_analysis(analysis.id, session_factory=lambda: _NoCloseSession(db_session))

    reloaded = db_session.get(RequirementAnalysis, analysis.id)
    assert reloaded.status == "failed"


# ---------------------------------------------------------------------------
# [H-14] FK-safe deletes, api_groups None isolation & dialect date expr
# ---------------------------------------------------------------------------
def test_h14_fk_safe_deletes_and_group_isolation_and_date_expr():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    try:
        admin = _make_user("h14-admin", superuser=True)
        proj = Project(id="h14-proj", name="P1")
        env = Environment(
            id="h14-env", name="E1", base_url="https://example.test", variables={}
        )
        case = ApiTestCase(
            id="h14-case",
            title="C1",
            method="GET",
            url="https://example.test/c1",
            group_path="shared",
            project_id=proj.id,
            environment_id=env.id,
        )
        unscoped_group = ApiGroup(
            id="h14-grp-none", name="shared", path="shared", project_id=None
        )
        plan = _TPlan(
            id="h14-plan",
            name="Plan1",
            project_id=proj.id,
            environment_id=env.id,
        )
        session.add_all([admin, proj, env, case, unscoped_group, plan])
        session.flush()
        session.add(_TPlanItem(plan_id=plan.id, test_case_id=case.id, order=1))
        session.add(
            _TResult(
                id="h14-res",
                run_id="r1",
                test_plan_id=plan.id,
                test_case_id=case.id,
                environment_id=env.id,
                status="passed",
                duration=0.01,
            )
        )
        session.commit()

        current = {"user": admin}
        with _client_for(session, current) as client:
            # Renaming project_id=None group must NOT rename project case's group_path
            r_grp = client.put(
                f"/api/v1/api-groups/{unscoped_group.id}",
                json={"name": "renamed-unscoped"},
            )
            assert r_grp.status_code == 200, r_grp.text
            session.refresh(case)
            assert case.group_path == "shared"

            # Deleting referenced case, plan, and environment all succeed with FK ON
            assert client.delete(f"/api/v1/test-cases/{case.id}").status_code == 200
            assert client.delete(f"/api/v1/test-plans/{plan.id}").status_code == 200
            assert client.delete(f"/api/v1/environments/{env.id}").status_code == 200

        # Dialect-safe date expression
        oracle_expr = reports_api._date_expr(
            MagicMock(bind=MagicMock(dialect=oracle.dialect())),
            _TResult.executed_at,
        )
        sqlite_expr = reports_api._date_expr(
            MagicMock(bind=MagicMock(dialect=sqlite.dialect())),
            _TResult.executed_at,
        )
        assert "to_char" in str(oracle_expr).lower()
        assert "date(" in str(sqlite_expr).lower()
    finally:
        session.close()
        engine.dispose()


# ---------------------------------------------------------------------------
# [H-15] test_design executable fields & requirements FunctionalTestCase IDs
# ---------------------------------------------------------------------------
def test_h15_test_design_fields_and_requirements_functional_case_ids(db_session):
    admin = _make_user("h15-admin", superuser=True)
    td_sess = _TDSession(id="h15-sess", title="TD", output_mode="api")
    gen = GeneratedCase(
        id="h15-gen",
        session_id=td_sess.id,
        order=0,
        title="API Login",
        test_data=[{"user": "a"}],
        request_method="POST",
        request_url="/api/login",
        request_headers={"Content-Type": "application/json"},
        request_body={"user": "a"},
        assertions=[{"type": "status_code", "expected": "200"}],
    )
    func_case = FunctionalTestCase(
        id="h15-func",
        title="Functional case",
        module="auth",
    )
    db_session.add_all([admin, td_sess, gen, func_case])
    db_session.commit()

    resp_obj = test_design_api._session_response(db_session, td_sess)
    item = resp_obj.cases[0]
    assert item.test_data == [{"user": "a"}]
    assert item.request_method == "POST"
    assert item.request_url == "/api/login"
    assert item.request_headers == {"Content-Type": "application/json"}
    assert item.request_body == {"user": "a"}
    assert item.assertions == [{"type": "status_code", "expected": "200"}]
    assert item.executable is True

    current = {"user": admin}
    with _client_for(db_session, current) as client:
        created = client.post(
            "/api/v1/requirements",
            json={
                "title": "Req with func case",
                "content": "desc",
                "case_ids": [func_case.id, "missing-id"],
            },
        )
        assert created.status_code == 200, created.text
        req_id = created.json()["data"]["id"]
        assert created.json()["data"]["case_ids"] == [func_case.id]

        updated = client.put(
            f"/api/v1/requirements/{req_id}",
            json={"case_ids": [func_case.id, func_case.id]},
        )
        assert updated.status_code == 200, updated.text
        assert updated.json()["data"]["case_ids"] == [func_case.id]
