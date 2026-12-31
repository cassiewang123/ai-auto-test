"""P1-22: 测试计划执行 honoring execution_mode 与 marker_filter."""
from __future__ import annotations

import threading
import time
from unittest.mock import patch

import pytest

import app.models  # noqa: F401
from app.models.project import Project
from app.schemas.execution import ExecutionResult, ResponseData

BASE = "/api/v1/test-plans"
PROJECT_ID = "p122-project"


@pytest.fixture(autouse=True)
def _project(db_session):
    db_session.add(Project(id=PROJECT_ID, name="p122"))
    db_session.commit()


def _case(client, title, markers):  # noqa: ANN001
    resp = client.post(
        "/api/v1/test-cases",
        json={"title": title, "method": "GET", "url": f"https://example.test/{title}",
              "project_id": PROJECT_ID, "markers": markers},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def _plan(client, cases, **overrides):  # noqa: ANN001
    payload = {"name": "plan", "project_id": PROJECT_ID, "execution_mode": "sequential",
               "fail_strategy": "continue", **overrides}
    plan = client.post(BASE, json=payload).json()["data"]
    for idx, case in enumerate(cases):
        client.post(f"{BASE}/{plan['id']}/items", json={"test_case_id": case["id"], "order": idx})
    return plan


def _ok(case_id, status="passed"):  # noqa: ANN001
    return ExecutionResult(
        test_case_id=case_id, status=status,
        response=ResponseData(status_code=200, body={}, text="{}"))


def _slow_executor(delay, threads=None, fail_ids=()):  # noqa: ANN001
    def fake(request_def, assertions=None, variables=None, test_case_id=""):  # noqa: ANN001
        if threads is not None:
            threads.add(threading.get_ident())
        time.sleep(delay)
        return _ok(test_case_id, "failed" if test_case_id in fail_ids else "passed")
    return fake


def test_marker_filter_runs_only_matching_cases(client):  # noqa: ANN001
    smoke1 = _case(client, "s1", ["smoke"])
    smoke2 = _case(client, "s2", ["Smoke", "api"])
    reg = _case(client, "r1", ["regression"])
    plan = _plan(client, [smoke1, reg, smoke2], marker_filter="smoke")
    executed: list[str] = []

    def fake(request_def, assertions=None, variables=None, test_case_id=""):  # noqa: ANN001
        executed.append(test_case_id)
        return _ok(test_case_id)

    with patch("app.api.v1.test_plans._chain_executor.execute", side_effect=fake):
        data = client.post(f"{BASE}/{plan['id']}/execute").json()["data"]

    assert set(executed) == {smoke1["id"], smoke2["id"]}
    assert data["total"] == 2 and data["filtered_out"] == 1
    assert data["status"] == "passed" and data["marker_filter"] == "smoke"


def test_marker_filter_without_match_is_skipped_with_clear_message(client):  # noqa: ANN001
    case = _case(client, "r1", ["regression"])
    plan = _plan(client, [case], marker_filter="nonexistent-tag")
    with patch("app.api.v1.test_plans._chain_executor.execute") as mocked:
        data = client.post(f"{BASE}/{plan['id']}/execute").json()["data"]
        chain = client.post(f"{BASE}/{plan['id']}/execute-chain").json()["data"]
    mocked.assert_not_called()
    assert data["status"] == "skipped" and data["total"] == 0 and data["filtered_out"] == 1
    assert "nonexistent-tag" in data["message"]
    assert chain["status"] == "skipped"


def test_parallel_mode_runs_concurrently_and_sequential_does_not(client):  # noqa: ANN001
    cases = [_case(client, f"c{i}", ["smoke"]) for i in range(3)]
    parallel_plan = _plan(client, cases, execution_mode="parallel")
    sequential_plan = _plan(client, cases, execution_mode="sequential", name="seq")
    threads: set[int] = set()

    with patch("app.api.v1.test_plans._chain_executor.execute",
               side_effect=_slow_executor(0.3, threads)):
        par = client.post(f"{BASE}/{parallel_plan['id']}/execute").json()["data"]
        seq = client.post(f"{BASE}/{sequential_plan['id']}/execute").json()["data"]

    assert par["execution_mode"] == "parallel" and par["passed"] == 3
    assert par["duration"] < 0.8          # 3 × 0.3s 并发 ≈ 0.3s
    assert len(threads) > 1
    assert seq["execution_mode"] == "sequential" and seq["passed"] == 3
    assert seq["duration"] >= 0.85        # 串行 ≈ 0.9s


def test_sequential_fail_strategy_stop_and_failed_status(client):  # noqa: ANN001
    cases = [_case(client, f"f{i}", ["smoke"]) for i in range(3)]
    plan = _plan(client, cases, fail_strategy="stop")
    with patch("app.api.v1.test_plans._chain_executor.execute",
               side_effect=_slow_executor(0, fail_ids={cases[1]["id"]})):
        data = client.post(f"{BASE}/{plan['id']}/execute").json()["data"]
    assert data["status"] == "failed"
    assert data["total"] == 2 and data["passed"] == 1 and data["failed"] == 1


def test_execute_chain_forces_sequential_even_for_parallel_plan(client):  # noqa: ANN001
    cases = [_case(client, f"k{i}", ["smoke"]) for i in range(2)]
    plan = _plan(client, cases, execution_mode="parallel")
    with patch("app.api.v1.test_plans._chain_executor.execute",
               side_effect=_slow_executor(0)):
        data = client.post(f"{BASE}/{plan['id']}/execute-chain").json()["data"]
    assert data["execution_mode"] == "sequential" and data["total"] == 2


def test_empty_plan_is_skipped(client):  # noqa: ANN001
    plan = _plan(client, [])
    data = client.post(f"{BASE}/{plan['id']}/execute").json()["data"]
    assert data["status"] == "skipped" and data["total"] == 0
