"""P2-16: UI 套件状态口径（有失败即 failed）与 serial_estimate_duration 字段."""
from __future__ import annotations

import base64
from datetime import datetime

from app.models.ui_test_case import UiTestCase
from app.models.ui_test_suite import UiTestSuite, UiTestSuiteRun


def _install_fake_executor(monkeypatch, outcomes):  # noqa: ANN001
    from app.api.v1 import ui_test_suites as suite_module

    def fake_execute_single_case(case, _steps, retry_count=0, retry_interval=2.0):
        passed = outcomes[case.id]
        return {
            "case_id": case.id,
            "case_title": case.title,
            "project_id": case.project_id,
            "url": case.url,
            "browser_type": case.browser_type,
            "status": "passed" if passed else "failed",
            "total_steps": 1,
            "passed_steps": 1 if passed else 0,
            "failed_steps": 0 if passed else 1,
            "duration": 0.2,
            "error": None if passed else "assertion failed",
            "step_results": [],
            "screenshots": [],
            "persisted_screenshots": [],
            "started_at": datetime.now(),
            "retry_attempts": [],
            "final_attempt": 1,
        }

    monkeypatch.setattr(suite_module, "_execute_single_case", fake_execute_single_case)


def _make_suite(db_session, name="suite", mode="sequential", count=2):  # noqa: ANN001
    cases = [
        UiTestCase(title=f"{name}-{i}", url=f"https://example.com/{i}", browser_type="chrome", steps=[{"action": "navigate"}])
        for i in range(count)
    ]
    db_session.add_all(cases)
    db_session.flush()
    suite = UiTestSuite(name=name, case_ids=[c.id for c in cases], execution_mode=mode, retry_enabled=False)
    db_session.add(suite)
    db_session.commit()
    return suite, cases


def test_suite_with_failure_is_failed_and_exposes_serial_estimate(client, db_session, monkeypatch):  # noqa: ANN001
    suite, cases = _make_suite(db_session, name="one-fail", mode="parallel", count=2)
    _install_fake_executor(monkeypatch, {cases[0].id: True, cases[1].id: False})

    resp = client.post(f"/api/v1/ui-test-suites/{suite.id}/run")
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["status"] == "failed"
    assert (data["passed"], data["failed"]) == (1, 1)
    # 串行预估 = 各用例耗时之和 = 0.4s；parallel_duration 兼容字段保留
    assert data["serial_estimate_duration"] == 0.4
    assert data["parallel_duration"] == 0.4

    run = db_session.query(UiTestSuiteRun).filter_by(suite_id=suite.id).one()
    assert run.status == "failed"

    runs = client.get(f"/api/v1/ui-test-suites/{suite.id}/runs").json()["data"]
    assert runs[0]["status"] == "failed"
    assert runs[0]["serial_estimate_duration"] == 0.4
    detail = client.get(f"/api/v1/ui-test-suites/runs/{run.id}").json()["data"]
    assert detail["status"] == "failed"
    assert detail["serial_estimate_duration"] == 0.4


def test_all_passed_suite_is_completed(client, db_session, monkeypatch):  # noqa: ANN001
    suite, cases = _make_suite(db_session, name="all-pass", mode="sequential", count=2)
    _install_fake_executor(monkeypatch, {cases[0].id: True, cases[1].id: True})

    data = client.post(f"/api/v1/ui-test-suites/{suite.id}/run").json()["data"]
    assert data["status"] == "completed"
    assert data["failed"] == 0
    assert data["serial_estimate_duration"] == 0.4
    run = db_session.query(UiTestSuiteRun).filter_by(suite_id=suite.id).one()
    assert run.status == "completed"


def test_error_case_counts_as_failed(client, db_session, monkeypatch):  # noqa: ANN001
    from app.api.v1 import ui_test_suites as suite_module

    suite, cases = _make_suite(db_session, name="with-error", mode="parallel", count=1)

    def fake_error(case, _steps, retry_count=0, retry_interval=2.0):
        raise RuntimeError("boom")

    monkeypatch.setattr(suite_module, "_execute_single_case", fake_error)
    data = client.post(f"/api/v1/ui-test-suites/{suite.id}/run").json()["data"]
    assert data["status"] == "failed"
    assert data["failed"] == 1
    run = db_session.query(UiTestSuiteRun).filter_by(suite_id=suite.id).one()
    assert run.status == "failed"
