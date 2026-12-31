"""Lightweight pure-Python scheduled task validator and background dispatcher."""
from __future__ import annotations

import asyncio
import logging
import re
import threading
import uuid as _uuid
from contextlib import suppress
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import ValidationError
from app.database import SessionLocal
from app.models.scheduled_task import ScheduledTask

logger = logging.getLogger(__name__)

VALID_SCHEDULE_MODES = frozenset({"interval", "cron"})
MAX_INTERVAL_SECONDS = 365 * 24 * 3600

# (min, max) inclusive bounds for 5-field cron: min hour dom month dow
_CRON_BOUNDS: tuple[tuple[str, int, int], ...] = (
    ("分钟", 0, 59),
    ("小时", 0, 23),
    ("日期", 1, 31),
    ("月份", 1, 12),
    ("星期", 0, 7),
)
_INT_RE = re.compile(r"^\d+$")

_in_flight_lock = threading.Lock()
_in_flight_tasks: set[str] = set()
_scheduler_task: asyncio.Task | None = None
_scheduler_stop: asyncio.Event | None = None


def _parse_cron_field(field: str, label: str, low: int, high: int) -> set[int]:
    if not field:
        raise ValidationError(f"cron {label}字段不能为空")
    values: set[int] = set()
    for part in field.split(","):
        item = part.strip()
        if not item:
            raise ValidationError(f"cron {label}字段格式非法: {field}")
        step = 1
        if "/" in item:
            pieces = item.split("/")
            if len(pieces) != 2 or not _INT_RE.fullmatch(pieces[1]):
                raise ValidationError(f"cron {label}步长格式非法: {item}")
            step = int(pieces[1])
            if step < 1 or step > high - low + 1:
                raise ValidationError(f"cron {label}步长超出范围: {step}")
            base = pieces[0]
        else:
            base = item

        if base == "*":
            start, end = low, high
        elif "-" in base:
            bounds = base.split("-")
            if (
                len(bounds) != 2
                or not _INT_RE.fullmatch(bounds[0])
                or not _INT_RE.fullmatch(bounds[1])
            ):
                raise ValidationError(f"cron {label}区间格式非法: {item}")
            start, end = int(bounds[0]), int(bounds[1])
            if start < low or end > high or start > end:
                raise ValidationError(
                    f"cron {label}区间超出允许范围 {low}-{high}: {item}"
                )
        elif _INT_RE.fullmatch(base):
            val = int(base)
            if val < low or val > high:
                raise ValidationError(
                    f"cron {label}取值超出允许范围 {low}-{high}: {val}"
                )
            start = val
            end = high if "/" in item else val
        else:
            raise ValidationError(f"cron {label}字段格式非法: {item}")

        values.update(range(start, end + 1, step))
    return values


def validate_schedule_config(mode: str, schedule_config: str) -> tuple[str, str]:
    """Validate and normalize (mode, schedule_config); raise ValidationError (422) on bad input."""
    norm_mode = (mode or "").strip().lower()
    if norm_mode not in VALID_SCHEDULE_MODES:
        raise ValidationError(
            f"不支持的调度模式 '{mode}'，仅支持: interval / cron"
        )
    raw = (schedule_config or "").strip()
    if not raw:
        raise ValidationError("schedule_config 不能为空")

    if norm_mode == "interval":
        if not _INT_RE.fullmatch(raw):
            raise ValidationError(
                "interval 模式的 schedule_config 必须是正整数秒数"
            )
        seconds = int(raw)
        if seconds < 1 or seconds > MAX_INTERVAL_SECONDS:
            raise ValidationError(
                f"interval 间隔秒数必须在 1 到 {MAX_INTERVAL_SECONDS} 之间"
            )
        return norm_mode, str(seconds)

    fields = raw.split()
    if len(fields) != 5:
        raise ValidationError(
            "cron 表达式必须包含 5 个字段（分 时 日 月 周），例如 '*/5 * * * *'"
        )
    for token, (label, low, high) in zip(fields, _CRON_BOUNDS, strict=True):
        _parse_cron_field(token, label, low, high)
    return norm_mode, " ".join(fields)


def cron_matches(expr: str, dt: datetime) -> bool:
    """Return True if a validated 5-field cron expression matches dt."""
    fields = (expr or "").strip().split()
    if len(fields) != 5:
        return False
    try:
        mins = _parse_cron_field(fields[0], "分钟", 0, 59)
        hours = _parse_cron_field(fields[1], "小时", 0, 23)
        doms = _parse_cron_field(fields[2], "日期", 1, 31)
        months = _parse_cron_field(fields[3], "月份", 1, 12)
        dows = _parse_cron_field(fields[4], "星期", 0, 7)
    except ValidationError:
        return False
    # Normalize Sunday 7 -> 0; Python weekday(): Mon=0..Sun=6 -> cron Sun=0, Mon=1..Sat=6
    norm_dows = {0 if d == 7 else d for d in dows}
    cron_dow = (dt.weekday() + 1) % 7
    return (
        dt.minute in mins
        and dt.hour in hours
        and dt.day in doms
        and dt.month in months
        and cron_dow in norm_dows
    )


def _resolve_schedule_tz(name: str | None) -> timezone | ZoneInfo:
    """Resolve the cron timezone; fall back to UTC (with a warning) when unknown."""
    tz_name = (name or "").strip() or get_settings().SCHEDULER_TIMEZONE
    if tz_name.upper() == "UTC":
        return timezone.utc
    try:
        return ZoneInfo(tz_name)
    except (ZoneInfoNotFoundError, ValueError):
        logger.warning("未知的 SCHEDULER_TIMEZONE=%r，cron 回退为 UTC", tz_name)
        return timezone.utc


def to_schedule_local(now: datetime, tz_name: str | None = None) -> datetime:
    """Convert a UTC (naive = UTC) instant to naive wall-clock time in the cron timezone."""
    aware = now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now
    return aware.astimezone(_resolve_schedule_tz(tz_name)).replace(tzinfo=None)


def is_task_due(task: ScheduledTask, now: datetime, tz: str | None = None) -> bool:
    """Determine whether an enabled ScheduledTask should run at now.

    ``now`` and ``task.last_run_at`` / ``created_at`` are always UTC (naive = UTC),
    matching what the database stores. Only the cron *field* match is evaluated
    in the scheduler timezone (``SCHEDULER_TIMEZONE``, default Asia/Shanghai), so
    ``0 9 * * *`` means 09:00 local time. The once-per-minute guard keeps comparing
    UTC instants, which is timezone independent.
    """
    if not task.is_enabled:
        return False
    if task.last_run_status == "running":
        return False
    try:
        norm_mode, norm_cfg = validate_schedule_config(task.mode, task.schedule_config)
    except ValidationError:
        return False

    if norm_mode == "interval":
        interval_sec = int(norm_cfg)
        anchor = task.last_run_at or task.created_at
        if anchor is None:
            return True
        return (now - anchor).total_seconds() >= interval_sec

    # cron mode: fire at most once per matching minute
    if not cron_matches(norm_cfg, to_schedule_local(now, tz)):
        return False
    if task.last_run_at is None:
        return True
    last_min = task.last_run_at.replace(second=0, microsecond=0)
    cur_min = now.replace(second=0, microsecond=0)
    return last_min < cur_min


def tick_due_scheduled_tasks(
    db_factory=SessionLocal,
    now: datetime | None = None,
) -> list[str]:
    """Scan enabled tasks, run every due task once, and return executed task IDs."""
    from app.api.v1 import scheduled_tasks as st_api

    current_time = now or datetime.now(timezone.utc).replace(tzinfo=None)
    due_task_ids: list[str] = []
    db: Session = db_factory()
    try:
        tasks = list(
            db.execute(
                select(ScheduledTask).where(ScheduledTask.is_enabled.is_(True))
            )
            .scalars()
            .all()
        )
        for task in tasks:
            if is_task_due(task, current_time):
                due_task_ids.append(task.id)
    finally:
        db.close()

    executed_ids: list[str] = []
    for task_id in due_task_ids:
        with _in_flight_lock:
            if task_id in _in_flight_tasks:
                continue
            _in_flight_tasks.add(task_id)
        try:
            task_db: Session = db_factory()
            try:
                task = task_db.get(ScheduledTask, task_id)
                if not task or not is_task_due(task, current_time):
                    continue
                task_name = task.name
                project_id = task.project_id
                snapshots = st_api._prepare_task_execution_system(task_db, task)
            finally:
                task_db.close()

            run_id = str(_uuid.uuid4())
            results, passed, failed, errored, wall_duration = (
                st_api._execute_task_snapshots(snapshots)
            )
            persist_db: Session = db_factory()
            try:
                st_api._persist_task_run(
                    persist_db,
                    task_id,
                    task_name,
                    project_id,
                    run_id,
                    len(snapshots),
                    passed,
                    failed,
                    errored,
                    wall_duration,
                    results,
                )
            finally:
                persist_db.close()
            executed_ids.append(task_id)
        except Exception:
            logger.exception("定时任务自动调度执行失败 (task_id=%s)", task_id)
        finally:
            with _in_flight_lock:
                _in_flight_tasks.discard(task_id)
    return executed_ids


async def _scheduler_loop(poll_interval: float, stop_event: asyncio.Event) -> None:
    interval = max(0.5, float(poll_interval))
    logger.info("定时任务调度器已启动（轮询间隔 %.1fs）", interval)
    while not stop_event.is_set():
        try:
            await asyncio.to_thread(tick_due_scheduled_tasks)
        except Exception:
            logger.exception("定时任务调度循环异常")
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            pass
    logger.info("定时任务调度器已停止")


def start_scheduler_loop(poll_interval: float = 1.0) -> None:
    """Start the background asyncio scheduler task if not already running."""
    global _scheduler_task, _scheduler_stop
    if _scheduler_task is not None and not _scheduler_task.done():
        return
    _scheduler_stop = asyncio.Event()
    _scheduler_task = asyncio.create_task(
        _scheduler_loop(poll_interval, _scheduler_stop)
    )


async def stop_scheduler_loop() -> None:
    """Gracefully stop the background scheduler task."""
    global _scheduler_task, _scheduler_stop
    if _scheduler_stop is not None:
        _scheduler_stop.set()
    if _scheduler_task is not None:
        _scheduler_task.cancel()
        with suppress(asyncio.CancelledError):
            await _scheduler_task
    _scheduler_task = None
    _scheduler_stop = None
