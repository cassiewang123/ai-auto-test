"""Rework P1-07 tests: failure backoff, progressive active_users, duration bound, unified cap."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from sqlalchemy.orm import sessionmaker

from app.models.performance_result import PerformanceResult
from app.models.performance_test import PerformanceTest
from app.models.test_case import TestCase
from app.schemas.execution import ExecutionResult, ResponseData
from app.services import perf_realtime, perf_runner


def _seed_perf_case(db_session, suffix: str, config: dict) -> tuple[TestCase, PerformanceTest]:
    case = TestCase(
        id=f"p107-case-{suffix}",
        title=f"p107-{suffix}",
        method="GET",
        url="https://example.test/p107",
        is_active=True,
    )
    pt = PerformanceTest(
        id=f"p107-test-{suffix}",
        name=f"p107-{suffix}",
        case_ids=[case.id],
        config=config,
        status="idle",
    )
    db_session.add_all([case, pt])
    db_session.commit()
    return case, pt


def test_error_storm_applies_backoff(db_session, db_engine, monkeypatch) -> None:
    LocalSession = sessionmaker(bind=db_engine, autocommit=False, autoflush=False)
    monkeypatch.setattr(perf_runner, "SessionLocal", LocalSession)
    case, pt = _seed_perf_case(
        db_session,
        "backoff",
        {"mode": "steady", "users": 3, "spawn_rate": 3, "duration": 2},
    )

    class _InstantFailExec:
        def __init__(self, request_builder):
            pass

        def execute(self, request_def, assertions, variables):
            return ExecutionResult(
                test_case_id=case.id,
                status="failed",
                duration=0.001,
                request=request_def,
                response=ResponseData(status_code=500, body={}, text="{}", elapsed=0.001),
                assertion_results=[],
                executed_at=datetime.now(),
            )

    monkeypatch.setattr("test_engine.executor.TestCaseExecutor", _InstantFailExec)

    run_id = perf_runner.execute_performance_test(pt.id)
    db_session.expire_all()
    res = db_session.query(PerformanceResult).filter(PerformanceResult.run_id == run_id).one()
    # Without backoff, 3 workers in 2s generate thousands of requests.
    # With 50ms->1000ms exponential backoff, each worker does ~5-7 requests.
    assert 3 <= res.total_requests < 60
    assert res.fail_requests == res.total_requests
    perf_realtime.clear(pt.id)


def test_active_users_ramps_progressively_with_spawn_rate(
    db_session, db_engine, monkeypatch
) -> None:
    LocalSession = sessionmaker(bind=db_engine, autocommit=False, autoflush=False)
    monkeypatch.setattr(perf_runner, "SessionLocal", LocalSession)
    case, pt = _seed_perf_case(
        db_session,
        "ramp",
        {"mode": "steady", "users": 5, "spawn_rate": 2, "duration": 3},
    )

    class _PassingExec:
        def __init__(self, request_builder):
            pass

        def execute(self, request_def, assertions, variables):
            time.sleep(0.05)
            return ExecutionResult(
                test_case_id=case.id,
                status="passed",
                duration=0.05,
                request=request_def,
                response=ResponseData(status_code=200, body={}, text="{}", elapsed=0.05),
                assertion_results=[],
                executed_at=datetime.now(),
            )

    monkeypatch.setattr("test_engine.executor.TestCaseExecutor", _PassingExec)

    perf_runner.execute_performance_test(pt.id)
    rt = perf_realtime.get(pt.id)
    assert rt is not None
    active_series = [snap["active_users"] for snap in rt["snapshots"]]
    assert len(set(active_series)) >= 2, f"Expected progressive ramp, got {active_series}"
    assert active_series[0] < max(active_series) <= 5
    perf_realtime.clear(pt.id)


def test_slow_spawn_is_bounded_by_stage_duration(db_session, db_engine, monkeypatch) -> None:
    LocalSession = sessionmaker(bind=db_engine, autocommit=False, autoflush=False)
    monkeypatch.setattr(perf_runner, "SessionLocal", LocalSession)
    case, pt = _seed_perf_case(
        db_session,
        "bound",
        {"mode": "steady", "users": 10, "spawn_rate": 1, "duration": 2},
    )

    class _FastPassExec:
        def __init__(self, request_builder):
            pass

        def execute(self, request_def, assertions, variables):
            time.sleep(0.05)
            return ExecutionResult(
                test_case_id=case.id,
                status="passed",
                duration=0.05,
                request=request_def,
                response=ResponseData(status_code=200, body={}, text="{}", elapsed=0.05),
                assertion_results=[],
                executed_at=datetime.now(),
            )

    monkeypatch.setattr("test_engine.executor.TestCaseExecutor", _FastPassExec)

    t0 = time.perf_counter()
    run_id = perf_runner.execute_performance_test(pt.id)
    elapsed = time.perf_counter() - t0
    db_session.expire_all()
    res = db_session.query(PerformanceResult).filter(PerformanceResult.run_id == run_id).one()
    assert elapsed < 3.5, f"Expected duration bounded near 2s, took {elapsed:.2f}s"
    assert res.duration < 3.5
    perf_realtime.clear(pt.id)


def test_unified_concurrency_cap(db_session, db_engine, monkeypatch) -> None:
    LocalSession = sessionmaker(bind=db_engine, autocommit=False, autoflush=False)
    monkeypatch.setattr(perf_runner, "SessionLocal", LocalSession)
    case, pt = _seed_perf_case(
        db_session,
        "cap",
        {"mode": "steady", "users": 150, "spawn_rate": 150, "duration": 1},
    )

    seen_max_workers: list[int] = []
    real_executor = ThreadPoolExecutor

    def _spy_executor(*args, **kwargs):
        seen_max_workers.append(kwargs.get("max_workers") if "max_workers" in kwargs else args[0])
        return real_executor(*args, **kwargs)

    class _QuickExec:
        def __init__(self, request_builder):
            pass

        def execute(self, request_def, assertions, variables):
            time.sleep(0.05)
            return ExecutionResult(
                test_case_id=case.id,
                status="passed",
                duration=0.05,
                request=request_def,
                response=ResponseData(status_code=200, body={}, text="{}", elapsed=0.05),
                assertion_results=[],
                executed_at=datetime.now(),
            )

    monkeypatch.setattr(perf_runner, "ThreadPoolExecutor", _spy_executor)
    monkeypatch.setattr("test_engine.executor.TestCaseExecutor", _QuickExec)

    perf_runner.execute_performance_test(pt.id)
    assert seen_max_workers == [perf_runner.MAX_CONCURRENT_USERS]
    perf_realtime.clear(pt.id)
