"""Rework P1-15 tests: schedule validation and pure-Python background scheduler."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import sessionmaker

from app.core.exceptions import ValidationError
from app.models.scheduled_task import ScheduledTask
from app.models.test_case import TestCase
from app.models.test_run_summary import TestRunSummary
from app.schemas.execution import ExecutionResult, ResponseData
from app.services.scheduler_service import (
    cron_matches,
    is_task_due,
    tick_due_scheduled_tasks,
    validate_schedule_config,
)


@pytest.mark.parametrize(
    ("mode", "cfg"),
    [
        ("interval", "abc"),
        ("interval", "-100"),
        ("interval", "0"),
        ("interval", "1.5"),
        ("interval", ""),
        ("cron", "* * *"),
        ("cron", "99 * * * *"),
        ("cron", "0 25 * * *"),
        ("cron", "*/0 * * * *"),
        ("hourly", "1"),
    ],
)
def test_invalid_schedule_configs_rejected_by_validator_and_api(
    client, mode: str, cfg: str
) -> None:
    with pytest.raises(ValidationError):
        validate_schedule_config(mode, cfg)

    resp = client.post(
        "/api/v1/scheduled-tasks",
        json={"name": "bad", "mode": mode, "schedule_config": cfg, "case_ids": []},
    )
    assert resp.status_code == 422, resp.text


def test_valid_configs_and_update_validation(client) -> None:
    assert validate_schedule_config("interval", " 60 ") == ("interval", "60")
    assert validate_schedule_config("cron", "*/5  * * * 1-5") == (
        "cron",
        "*/5 * * * 1-5",
    )

    created = client.post(
        "/api/v1/scheduled-tasks",
        json={"name": "ok", "mode": "interval", "schedule_config": "60", "case_ids": []},
    )
    assert created.status_code == 200, created.text
    task_id = created.json()["data"]["id"]

    bad_upd = client.put(
        f"/api/v1/scheduled-tasks/{task_id}",
        json={"schedule_config": "not-a-number"},
    )
    assert bad_upd.status_code == 422

    good_upd = client.put(
        f"/api/v1/scheduled-tasks/{task_id}",
        json={"mode": "cron", "schedule_config": "0 2 * * *"},
    )
    assert good_upd.status_code == 200


def test_cron_matches_and_due_checks() -> None:
    # 2026-12-31 is Thursday -> cron dow = 4; 2027-01-03 is Sunday -> cron dow = 0 / 7
    thu = datetime(2026, 12, 31, 2, 15, 0)
    sun = datetime(2027, 1, 3, 2, 0, 0)
    assert cron_matches("*/15 2 * * 1-5", thu) is True
    assert cron_matches("0 2 * * 0", sun) is True
    assert cron_matches("0 2 * * 7", sun) is True
    assert cron_matches("0 2 * * 1-5", sun) is False

    cron_task = ScheduledTask(
        id="t-cron",
        name="cron",
        mode="cron",
        schedule_config="*/15 2 * * 1-5",
        case_ids=[],
        is_enabled=True,
        last_run_at=thu,
    )
    # Same minute -> must NOT double-fire
    assert is_task_due(cron_task, thu + timedelta(seconds=30), tz="UTC") is False
    # Next matching slot -> due
    assert is_task_due(cron_task, thu + timedelta(minutes=15), tz="UTC") is True

    interval_task = ScheduledTask(
        id="t-int",
        name="int",
        mode="interval",
        schedule_config="5",
        case_ids=[],
        is_enabled=True,
        created_at=thu - timedelta(seconds=6),
        last_run_at=None,
    )
    assert is_task_due(interval_task, thu) is True
    interval_task.is_enabled = False
    assert is_task_due(interval_task, thu) is False


def test_tick_due_scheduled_tasks_executes_and_updates_status(
    db_session, db_engine, monkeypatch
) -> None:
    LocalSession = sessionmaker(bind=db_engine, autocommit=False, autoflush=False)
    case = TestCase(
        id="p115-case",
        title="p115 ok",
        method="GET",
        url="https://example.test/ok",
        is_active=True,
    )
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    due_task = ScheduledTask(
        id="p115-due",
        name="p115 due",
        mode="interval",
        schedule_config="1",
        case_ids=[case.id],
        is_enabled=True,
        created_at=now - timedelta(seconds=5),
    )
    disabled_task = ScheduledTask(
        id="p115-disabled",
        name="p115 disabled",
        mode="interval",
        schedule_config="1",
        case_ids=[case.id],
        is_enabled=False,
        created_at=now - timedelta(seconds=5),
    )
    db_session.add_all([case, due_task, disabled_task])
    db_session.commit()

    class _FakeExec:
        def __init__(self, request_builder):
            pass

        def execute(self, request_def, assertions, variables):
            return ExecutionResult(
                test_case_id=case.id,
                status="passed",
                duration=0.01,
                request=request_def,
                response=ResponseData(status_code=200, body={}, text="{}", elapsed=0.01),
                assertion_results=[],
                executed_at=datetime.now(),
            )

    monkeypatch.setattr("test_engine.executor.TestCaseExecutor", _FakeExec)

    executed = tick_due_scheduled_tasks(db_factory=LocalSession, now=now)
    assert executed == [due_task.id]

    db_session.expire_all()
    refreshed_due = db_session.get(ScheduledTask, due_task.id)
    assert refreshed_due.last_run_at is not None
    assert refreshed_due.last_run_status == "passed"
    assert db_session.get(ScheduledTask, disabled_task.id).last_run_at is None
    summaries = (
        db_session.query(TestRunSummary)
        .filter(TestRunSummary.scheduled_task_id == due_task.id)
        .all()
    )
    assert len(summaries) == 1
    assert summaries[0].source == "scheduled"
    assert summaries[0].passed == 1
