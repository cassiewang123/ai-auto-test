"""Rework P1-05 tests: perf SLA fails on 100% errors and surfaces failure reasons."""
from __future__ import annotations

from datetime import datetime

from app.api.v1.performance_tests import _serialize_result
from app.models.performance_result import PerformanceResult
from app.models.performance_test import PerformanceTest
from app.models.test_case import TestCase
from app.schemas.execution import AssertionResult, ExecutionResult, ResponseData
from app.services import perf_runner


def test_evaluate_sla_fails_on_total_failure_or_zero_requests() -> None:
    status, details = perf_runner._evaluate_sla(
        {"response_time_p95": 500},
        p95=10.1,
        error_rate_pct=100.0,
        rps=400.0,
        total_requests=100,
        success_requests=0,
    )
    assert status == "failed"
    assert details["availability"]["status"] == "fail"
    assert details["response_time_p95"]["note"] == "仅含失败请求耗时"
    assert details["error_rate"]["status"] == "fail"

    zero_status, zero_details = perf_runner._evaluate_sla(
        {"response_time_p95": 500},
        p95=0.0,
        error_rate_pct=0.0,
        rps=0.0,
        total_requests=0,
        success_requests=0,
    )
    assert zero_status == "failed"
    assert zero_details["availability"]["status"] == "fail"

    ok_status, _ = perf_runner._evaluate_sla(
        {"response_time_p95": 500},
        p95=120.0,
        error_rate_pct=0.0,
        rps=10.0,
        total_requests=10,
        success_requests=10,
    )
    assert ok_status == "passed"


def test_execute_perf_test_records_failure_reasons_and_fails_sla(
    db_session, db_engine, monkeypatch
):
    from sqlalchemy.orm import sessionmaker

    LocalSession = sessionmaker(bind=db_engine, autocommit=False, autoflush=False)
    monkeypatch.setattr(perf_runner, "SessionLocal", LocalSession)

    case = TestCase(
        id="p105-case",
        title="status-500",
        method="GET",
        url="https://example.test/status/500",
        is_active=True,
    )
    pt = PerformanceTest(
        id="p105-test",
        name="p105-fail-sla",
        case_ids=[case.id],
        config={
            "mode": "steady",
            "users": 1,
            "spawn_rate": 1,
            "duration": 1,
            "sla": {"response_time_p95": 500},
        },
        status="idle",
    )
    db_session.add_all([case, pt])
    db_session.commit()

    class _FailExec:
        def __init__(self, request_builder):
            pass

        def execute(self, request_def, assertions, variables):
            return ExecutionResult(
                test_case_id=case.id,
                status="failed",
                duration=0.05,
                request=request_def,
                response=ResponseData(status_code=500, body={}, text="{}", elapsed=0.05),
                assertion_results=[
                    AssertionResult(
                        assertion_type="status_code",
                        operator="eq",
                        expected=200,
                        actual=500,
                        passed=False,
                        message="期望 200（eq），实际 500",
                    )
                ],
                executed_at=datetime.now(),
            )

    monkeypatch.setattr("test_engine.executor.TestCaseExecutor", _FailExec)

    run_id = perf_runner.execute_performance_test(pt.id)
    db_session.expire_all()
    res = (
        db_session.query(PerformanceResult)
        .filter(PerformanceResult.run_id == run_id)
        .one()
    )
    assert res.error_rate == 100.0
    assert res.sla_status == "failed"
    assert res.detail[case.id]["error_reasons"][0]["reason"] == "期望 200（eq），实际 500"
    assert res.detail[case.id]["error_rate"] == 100.0
    assert db_session.get(PerformanceTest, pt.id).status == "failed"

    serialized = _serialize_result(res)
    assert serialized["failure_reasons"][0]["reason"] == "期望 200（eq），实际 500"
