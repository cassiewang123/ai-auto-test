"""P1-15b: 定时任务时间戳带 UTC 偏移；cron 按 SCHEDULER_TIMEZONE 匹配."""
from __future__ import annotations

from datetime import datetime, timedelta

import pytest

import app.models  # noqa: F401
from app.models.scheduled_task import ScheduledTask
from app.services.scheduler_service import is_task_due, to_schedule_local

BASE = "/api/v1/scheduled-tasks"


def test_api_timestamps_carry_utc_offset(client, db_session):  # noqa: ANN001
    resp = client.post(
        BASE,
        json={"name": "tz", "mode": "interval", "schedule_config": "60", "case_ids": []},
    )
    assert resp.status_code == 200, resp.text
    row = db_session.get(ScheduledTask, resp.json()["data"]["id"])
    first = next(t for t in client.get(BASE).json()["data"] if t["id"] == row.id)
    assert first["created_at"].endswith("+00:00"), first["created_at"]
    row.last_run_at = datetime(2026, 12, 31, 6, 36, 28)  # naive == UTC in DB
    db_session.commit()
    listed = client.get(BASE).json()["data"]
    item = next(t for t in listed if t["id"] == row.id)
    assert item["last_run_at"] == "2026-12-31T06:36:28+00:00"


def test_to_schedule_local_converts_utc_to_shanghai() -> None:
    assert to_schedule_local(datetime(2026, 12, 31, 1, 0, 0), "Asia/Shanghai") == datetime(
        2026, 12, 31, 9, 0, 0
    )
    assert to_schedule_local(datetime(2026, 12, 31, 1, 0, 0), "UTC") == datetime(
        2026, 12, 31, 1, 0, 0
    )


def _cron_task(expr: str, last_run_at=None) -> ScheduledTask:  # noqa: ANN001
    return ScheduledTask(
        id="t", name="n", mode="cron", schedule_config=expr, case_ids=[],
        is_enabled=True, last_run_at=last_run_at,
    )


def test_cron_0900_fires_at_beijing_nine_not_utc_nine() -> None:
    utc_0100 = datetime(2026, 12, 31, 1, 0, 0)  # == 09:00 Asia/Shanghai
    utc_0900 = datetime(2026, 12, 31, 9, 0, 0)  # == 17:00 Asia/Shanghai
    task = _cron_task("0 9 * * *")
    assert is_task_due(task, utc_0100, tz="Asia/Shanghai") is True
    assert is_task_due(task, utc_0900, tz="Asia/Shanghai") is False
    assert is_task_due(task, utc_0900, tz="UTC") is True


def test_cron_once_per_minute_guard_uses_utc_instants() -> None:
    utc_0100 = datetime(2026, 12, 31, 1, 0, 0)
    task = _cron_task("0 9 * * *", last_run_at=utc_0100)
    assert is_task_due(task, utc_0100 + timedelta(seconds=20), tz="Asia/Shanghai") is False


def test_cron_date_rolls_over_with_timezone() -> None:
    # 2026-12-31 17:00 UTC == 2027-01-01 01:00 Shanghai
    task = _cron_task("0 1 1 1 *")
    assert is_task_due(task, datetime(2026, 12, 31, 17, 0, 0), tz="Asia/Shanghai") is True


def test_default_timezone_setting_is_shanghai() -> None:
    from app.config import get_settings

    assert get_settings().SCHEDULER_TIMEZONE == "Asia/Shanghai"
