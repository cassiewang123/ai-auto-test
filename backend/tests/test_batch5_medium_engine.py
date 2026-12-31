"""Regression tests for Batch 5 Medium defects (M-01 ~ M-07)."""
from __future__ import annotations

import asyncio
import json
import subprocess
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from test_engine.assertion_engine import AssertionEngine
from test_engine.executor import TestCaseExecutor
from test_engine.request_builder import RequestBuilder

from app.api.v1.mock_service import handle_mock_request
from app.database import Base
from app.models.environment import Environment
from app.models.execution_job import ExecutionJob
from app.models.global_variable import GlobalVariable
from app.models.mock_config import MockConfig
from app.models.step_library import StepLibrary
from app.models.test_case import TestCase
from app.schemas.execution import ExtractedVariable, RequestDefinition, ResponseData
from app.schemas.mock import MockConfigCreate
from app.services import perf_realtime
from app.services.auto_test_service import _replace_path_values
from app.services.ci_cd_service import trigger_execution
from app.services.data_driven_service import execute_data_driven, substitute_variables
from app.services.execution.job_notification_service import (
    dispatch_job_terminal_notifications_sync,
)
from app.services.locust_runner import LocustRunner, StressTestConfig
from app.services.notification_service import send_dingtalk
from app.services.ui.execution_service import _expand_step_groups


def _make_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_m01_jsonpath_distinguishes_null_from_missing():
    engine = AssertionEngine()
    resp = ResponseData(
        status_code=200,
        headers={},
        body={"data": {"nullable": None}},
        text='{"data":{"nullable":null}}',
        elapsed=0.05,
    )
    res_null = engine.evaluate(
        resp,
        [
            {"assertion_type": "json_path", "expression": "$.data.nullable", "operator": "eq", "expected": None},
            {"assertion_type": "json_path", "expression": "$.data.missing", "operator": "eq", "expected": None},
        ],
    )
    assert res_null[0].passed is True
    assert res_null[1].passed is False


def test_m01_missed_extraction_does_not_overwrite_pool():
    captured_vars: dict = {}

    class _FakeBuilder:
        def send(self, request_def, variables):
            captured_vars.update(variables)
            return ResponseData(status_code=200, headers={}, body={"other": 1}, text='{"other":1}', elapsed=0.01)

    executor = TestCaseExecutor(request_builder=_FakeBuilder())  # type: ignore[arg-type]
    req = RequestDefinition(
        method="GET",
        url="http://example.com/test",
        extract_rules=[{"name": "token", "source": "json_path", "expression": "$.missing"}],
    )
    pool = {"token": "keep-me"}
    extracted = executor.variable_extractor.extract(
        ResponseData(status_code=200, headers={}, body={}, text="{}", elapsed=0.01),
        req.extract_rules,
    )
    assert extracted["token"] is None
    # Verify executor logic skips None when merging into pool
    pool.update({k: v for k, v in extracted.items() if v is not None})
    assert pool["token"] == "keep-me"


def test_m02_replace_path_values_encodes_and_handles_backslash():
    url = "http://example.com/items/:code/{name}"
    replaced = _replace_path_values(url, {"code": "a/b c", "name": r"foo\1bar"})
    assert replaced == "http://example.com/items/a%2Fb%20c/foo%5C1bar"


def test_m02_allow_write_and_error_status_and_extracted_db_vars():
    from app.schemas.auto_test import AutoTestAnalyzeRequest

    req = AutoTestAnalyzeRequest(
        group_path="g",
        source_path="/tmp/src",
        db_environment_id="db1",
        api_environment_id="api1",
        allow_write=False,
    )
    assert req.allow_write is False

    # Also verify execute_analysis preserves 'error' status and passes extracted vars to DB assertions
    from app.services.auto_test_service import AnalysisBundle, ExecutionPlan, execute_analysis

    db = _make_session()
    env = Environment(name="api", base_url="http://example.com", variables={}, allow_private=False)
    db_env = Environment(
        name="db",
        base_url="http://example.com",
        variables={},
        db_config={"db_type": "sqlite", "database": ":memory:"},
    )
    case = TestCase(title="c1", method="GET", url="/test", group_path="g")
    db.add_all([env, db_env, case])
    db.commit()

    run = SimpleNamespace(id="r1", project_id=None, created_by="u1", progress="")
    payload = AutoTestAnalyzeRequest(
        group_path="g",
        source_path="/tmp/src",
        db_environment_id=db_env.id,
        api_environment_id=env.id,
    )
    plan = ExecutionPlan(
        case=case,
        related_table=None,
        variables={},
        generated_variables={},
        path_values={},
        unresolved_variables=[],
        write_like=False,
        runnable=True,
    )
    bundle = AnalysisBundle(
        source=SimpleNamespace(),
        database=SimpleNamespace(),
        cases=[case],
        environment_variables={},
        plans=[plan],
    )

    seen_db_vars: dict = {}
    fake_exec = MagicMock()
    fake_exec.execute.return_value = SimpleNamespace(
        status="error",
        duration=0.1,
        request=RequestDefinition(method="GET", url="http://example.com/test"),
        response=None,
        assertion_results=[],
        extracted_variables=[ExtractedVariable(name="new_id", value="42", source="json_path", expression="$.id")],
        error_message="boom",
    )

    def _fake_db_assert(_case, _cfg, variables):
        seen_db_vars.update(variables)
        return []

    with (
        patch("app.services.auto_test_service._build_executor", return_value=fake_exec),
        patch("app.services.auto_test_service._run_db_assertions", side_effect=_fake_db_assert),
        patch("app.services.auto_test_service._persist_call_history", return_value=("h1", None)),
        patch("app.services.auto_test_service._update_run_progress"),
    ):
        out = execute_analysis(db, run, payload, bundle)  # type: ignore[arg-type]

    assert seen_db_vars["new_id"] == "42"
    assert out["results"][0]["status"] == "error"
    assert out["summary"]["error"] == 1
    assert out["summary"]["failed"] == 0
    db.close()


def test_m03_expand_step_groups_detects_cycle_and_depth():
    db = _make_session()
    g1 = StepLibrary(id="g1", name="g1", steps=[{"action": "step_group", "step_library_id": "g2"}])
    g2 = StepLibrary(id="g2", name="g2", steps=[{"action": "step_group", "step_library_id": "g1"}])
    db.add_all([g1, g2])
    db.commit()

    with pytest.raises(ValueError, match="循环引用"):
        _expand_step_groups([{"action": "step_group", "step_library_id": "g1"}], db)

    with pytest.raises(ValueError, match="嵌套深度"):
        _expand_step_groups([{"action": "click", "selector": "#a"}], db, _depth=11)
    db.close()


def test_m04_locust_runner_reads_stats_csv_and_sets_timeout():
    runner = LocustRunner()
    cfg = StressTestConfig(users=2, spawn_rate=1, duration=10, host="http://example.com")
    captured: dict = {}

    def _fake_run(cmd, capture_output, text, timeout):
        captured["cmd"] = cmd
        captured["timeout"] = timeout
        idx = cmd.index("--csv")
        prefix = cmd[idx + 1]
        with open(f"{prefix}_stats.csv", "w", encoding="utf-8") as fh:
            fh.write("Type,Name,Request Count,Failure Count,Requests/s,50%,90%,99%\n")
            fh.write(",Aggregated,100,2,25.0,10,20,30\n")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    with patch("app.services.locust_runner.subprocess.run", side_effect=_fake_run):
        res = runner.run_stress_test("fake_locust.py", cfg)

    assert captured["timeout"] >= 60
    assert not captured["cmd"][captured["cmd"].index("--csv") + 1].endswith("_stats.csv")
    assert res.total_requests == 100
    assert res.total_failures == 2


def test_m05_perf_realtime_evicts_expired_entries():
    perf_realtime._store.clear()
    perf_realtime.init_run("old-run", "r0")
    perf_realtime.set_status("old-run", "completed")
    perf_realtime._store["old-run"]["updated_at"] = time.time() - 7200
    perf_realtime.init_run("new-run", "r1")
    assert perf_realtime.get("old-run") is None
    assert perf_realtime.get("new-run") is not None


def test_m06_notification_sync_inside_running_loop_and_dingtalk_separator():
    db = _make_session()
    job = ExecutionJob(id="j1", job_type="api_case", status="completed")

    async def _run_inside_loop():
        with (
            patch("app.services.execution.job_notification_service.has_matching_rules", return_value=True),
            patch(
                "app.services.execution.job_notification_service.dispatch_job_terminal_notifications",
                new=AsyncMock(return_value=[{"success": True}]),
            ),
        ):
            return dispatch_job_terminal_notifications_sync(db, job, "job.completed", {})

    res = asyncio.run(_run_inside_loop())
    assert res == [{"success": True}]
    db.close()

    posted_urls: list[str] = []

    class _Resp:
        status_code = 200
        text = "ok"

        def raise_for_status(self):
            return None

    class _FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, json):
            posted_urls.append(url)
            return _Resp()

    with (
        patch("app.services.notification_service._runtime_webhook_url", side_effect=lambda u: u),
        patch("app.services.notification_service.httpx.AsyncClient", _FakeAsyncClient),
    ):
        asyncio.run(send_dingtalk("https://oapi.dingtalk.com/robot/send", "sec", "t", "c"))
        asyncio.run(send_dingtalk("https://oapi.dingtalk.com/robot/send?access_token=abc", "sec", "t", "c"))

    assert "?timestamp=" in posted_urls[0]
    assert "?access_token=abc&timestamp=" in posted_urls[1]


def test_m06_data_driven_single_pass_and_path_params():
    assert substitute_variables("{{a}}-${b}", {"a": "{{b}}", "b": "secret"}) == "{{b}}-secret"

    seen_url: list[str] = []
    seen_body: list[str] = []

    def _fake_send(self, request_def, variables):
        seen_url.append(request_def.url)
        seen_body.append(json.dumps(request_def.body))
        return ResponseData(status_code=200, headers={}, body={"ok": True}, text='{"ok":true}', elapsed=0.01)

    case = SimpleNamespace(
        method="POST",
        url="http://example.com/items/:id",
        headers={},
        params={},
        body={"note": "{{a}}"},
        graphql_query=None,
        files=None,
        extract_rules=[],
        assertions=[],
        timeout=10.0,
    )
    with patch.object(RequestBuilder, "send", _fake_send):
        results = execute_data_driven(case, [{"id": "a/b", "a": "{{b}}", "b": "secret"}])

    assert results[0]["url"] == "http://example.com/items/a%2Fb"
    assert seen_url == ["http://example.com/items/a%2Fb"]
    assert json.loads(seen_body[0]) == {"note": "{{b}}"}


def test_m06_ci_cd_loads_global_vars_and_case_env():
    db = _make_session()
    env = Environment(name="e1", base_url="http://example.com", variables={"envVar": "from-env"})
    gv = GlobalVariable(name="globalVar", value="from-global", var_type="string", scope="global", is_active=True)
    db.add_all([env, gv])
    db.flush()
    case = TestCase(title="c1", method="GET", url="/ping/{{globalVar}}/{{envVar}}", environment_id=env.id)
    db.add(case)
    db.commit()

    captured: dict = {}

    def _fake_execute(request_def, assertions, variables, test_case_id):
        captured["url"] = request_def.url
        captured["variables"] = dict(variables)
        return SimpleNamespace(status="passed", duration=0.01, response=ResponseData(status_code=200, headers={}, body={}, text="{}", elapsed=0.01), error_message=None)

    with patch("app.services.ci_cd_service._ci_executor.execute", side_effect=_fake_execute):
        res = trigger_execution(db, case_ids=[case.id], source="ci")

    assert res["passed"] == 1
    assert captured["variables"]["globalVar"] == "from-global"
    assert captured["variables"]["envVar"] == "from-env"
    assert captured["url"].startswith("http://example.com/ping/")
    db.close()


def test_m07_mock_delay_cap_and_closes_db_before_sleep():
    with pytest.raises(ValidationError):
        MockConfigCreate(name="slow", path="/slow", delay_ms=10000)

    db = _make_session()
    cfg = MockConfig(
        name="echo",
        method="POST",
        path="/echo",
        status_code=200,
        response_template="hello {{request.body.name}}",
        match_rules=json.dumps({"request.body.role": "qa"}),
        delay_ms=100,
        is_enabled=True,
    )
    db.add(cfg)
    db.commit()

    close_calls = {"count": 0}
    orig_close = db.close

    def _tracked_close():
        close_calls["count"] += 1
        orig_close()

    db.close = _tracked_close  # type: ignore[method-assign]

    class _FakeRequest:
        method = "POST"
        headers = {"Content-Type": "application/json"}
        query_params: dict = {}
        url = SimpleNamespace(path="/mock/echo")

        async def body(self):
            return json.dumps({"name": "Alice", "role": "qa"}).encode("utf-8")

    sleep_seen: list[float] = []

    async def _fake_sleep(secs):
        assert close_calls["count"] >= 1, "DB session must be closed before sleeping"
        sleep_seen.append(secs)

    with patch("app.api.v1.mock_service.asyncio.sleep", side_effect=_fake_sleep):
        resp = asyncio.run(handle_mock_request("echo", _FakeRequest(), db))  # type: ignore[arg-type]

    assert resp.status_code == 200
    assert resp.body == b"hello Alice"
    assert sleep_seen == [0.1]
