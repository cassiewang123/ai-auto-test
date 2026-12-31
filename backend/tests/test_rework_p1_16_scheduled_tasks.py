"""Rework P1-16 tests: scheduled tasks env context, parallel execution, and async_mode."""
from __future__ import annotations

import time
from datetime import datetime

from app.api.v1 import scheduled_tasks
from app.models.environment import Environment
from app.models.scheduled_task import ScheduledTask
from app.models.test_case import TestCase
from app.models.test_run_summary import TestRunSummary
from app.schemas.execution import ExecutionResult, ResponseData
from app.services.security.secret_crypto import encrypt_cookies


def test_scheduled_task_injects_env_cookie_base_url_and_allow_private(
    db_session, client, monkeypatch
):
    env = Environment(
        id="p116-env",
        name="p116-env",
        base_url="http://127.0.0.1:18081",
        variables={"ver": "v1"},
        cookies=encrypt_cookies([
            {"name": "sid", "value": "secret_cookie_val", "domain": "127.0.0.1", "path": "/"}
        ]),
        allow_private=True,
    )
    case = TestCase(
        id="p116-case-cookie",
        title="cookie-check",
        method="GET",
        url="/cookie-check?v={{ver}}",
        environment_id=env.id,
        is_active=True,
    )
    task = ScheduledTask(
        id="p116-task-cookie",
        name="cookie-task",
        mode="interval",
        schedule_config="60",
        case_ids=[case.id],
        is_enabled=True,
    )
    db_session.add_all([env, case, task])
    db_session.commit()

    captured: list[dict] = []

    class _FakeRB:
        def __init__(self, url_policy, max_response_size):
            self.url_policy = url_policy

    class _FakeExec:
        def __init__(self, request_builder):
            self.rb = request_builder

        def execute(self, request_def, assertions, variables):
            captured.append({
                "url": request_def.url,
                "cookie": request_def.headers.get("Cookie"),
                "allow_private": self.rb.url_policy.allow_private,
                "ver": variables.get("ver"),
            })
            return ExecutionResult(
                test_case_id=case.id,
                status="passed",
                duration=0.05,
                request=request_def,
                response=ResponseData(status_code=200, body={"ok": True}, text="{}", elapsed=0.05),
                executed_at=datetime.now(),
            )

    monkeypatch.setattr("test_engine.request_builder.RequestBuilder", _FakeRB)
    monkeypatch.setattr("test_engine.executor.TestCaseExecutor", _FakeExec)

    resp = client.post(f"/api/v1/scheduled-tasks/{task.id}/run")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["status"] == "passed"
    assert data["execution_mode"] == "sync_parallel"
    assert data["passed"] == 1
    assert data["duration"] >= 0
    assert "执行完成" in data["message"]
    assert len(captured) == 1
    assert captured[0]["url"] == "http://127.0.0.1:18081/cookie-check?v={{ver}}"
    assert captured[0]["ver"] == "v1"
    assert captured[0]["cookie"] == "sid=secret_cookie_val"
    assert captured[0]["allow_private"] is True


def test_scheduled_task_runs_cases_in_parallel(db_session, client, monkeypatch):
    cases = [
        TestCase(id=f"p116-slow-{i}", title=f"slow-{i}", method="GET", url=f"https://example.com/{i}", is_active=True)
        for i in range(3)
    ]
    task = ScheduledTask(
        id="p116-task-parallel",
        name="parallel-task",
        mode="interval",
        schedule_config="60",
        case_ids=[c.id for c in cases],
        is_enabled=True,
    )
    db_session.add_all([*cases, task])
    db_session.commit()

    class _SlowExec:
        def __init__(self, request_builder):
            pass

        def execute(self, request_def, assertions, variables):
            time.sleep(0.4)
            return ExecutionResult(
                test_case_id="x",
                status="passed",
                duration=0.4,
                request=request_def,
                response=ResponseData(status_code=200, body={}, text="{}", elapsed=0.4),
                executed_at=datetime.now(),
            )

    monkeypatch.setattr("test_engine.executor.TestCaseExecutor", _SlowExec)

    t0 = time.monotonic()
    resp = client.post(f"/api/v1/scheduled-tasks/{task.id}/run")
    elapsed = time.monotonic() - t0
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["status"] == "passed"
    assert data["passed"] == 3
    assert data["execution_mode"] == "sync_parallel"
    # 3 x 0.4s serially would be >= 1.2s; parallel finishes well under 1.0s
    assert elapsed < 1.0, elapsed
    assert data["duration"] < 1.0, data["duration"]


def test_scheduled_task_async_mode_returns_queued_and_completes(
    db_session, client, monkeypatch
):
    case = TestCase(
        id="p116-async-case",
        title="async-case",
        method="GET",
        url="https://example.com/async",
        is_active=True,
    )
    task = ScheduledTask(
        id="p116-task-async",
        name="async-task",
        mode="interval",
        schedule_config="60",
        case_ids=[case.id],
        is_enabled=True,
    )
    db_session.add_all([case, task])
    db_session.commit()

    class _FastExec:
        def __init__(self, request_builder):
            pass

        def execute(self, request_def, assertions, variables):
            return ExecutionResult(
                test_case_id=case.id,
                status="passed",
                duration=0.02,
                request=request_def,
                response=ResponseData(status_code=200, body={}, text="{}", elapsed=0.02),
                executed_at=datetime.now(),
            )

    monkeypatch.setattr("test_engine.executor.TestCaseExecutor", _FastExec)

    class _SharedSession:
        def close(self):
            pass

        def get(self, model, pk):
            return db_session.get(model, pk)

        def add(self, obj):
            return db_session.add(obj)

        def commit(self):
            return db_session.commit()

    monkeypatch.setattr(scheduled_tasks, "SessionLocal", lambda: _SharedSession())

    resp = client.post(f"/api/v1/scheduled-tasks/{task.id}/run?async_mode=true")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["status"] == "queued"
    assert data["execution_mode"] == "async_background"
    assert "后台异步" in data["message"]

    db_session.refresh(task)
    assert task.last_run_status == "passed"
    summary = (
        db_session.query(TestRunSummary)
        .filter(TestRunSummary.scheduled_task_id == task.id)
        .one()
    )
    assert summary.passed == 1
