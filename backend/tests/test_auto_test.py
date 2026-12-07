"""Tests for the code/database-assisted automated API test workbench."""

from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import create_engine, text

from app.models.auto_test import AutoTestRun
from app.models.environment import Environment
from app.models.test_case import TestCase
from app.schemas.auto_test import AutoTestAnalyzeRequest, AutoTestRunCreate
from app.schemas.execution import ExecutionResult, ResponseData
from app.services import auto_test_service
from app.services.security.data_redaction import redact_sensitive_data


def test_ep_token_is_redacted():
    redacted = redact_sensitive_data(
        {"epToken": "secret-value", "cmToken": "another-value", "name": "keep"}
    )
    assert redacted == {"epToken": "****", "cmToken": "****", "name": "keep"}


def test_write_body_uses_isolated_values():
    table = auto_test_service.TableAnalysis(
        name="orders",
        columns=[{"name": "ID"}, {"name": "NAME"}],
        primary_key=["ID"],
        samples=[{"ID": 1, "NAME": "existing"}],
    )
    body = auto_test_service._generate_write_body(
        {"tableName": "orders", "id": "1", "name": "string"},
        table,
        "AITEST_ABC123",
        3,
    )
    assert body["tableName"] == "orders"
    assert body["id"] != "1"
    assert body["name"].startswith("AITEST")


def _create_source(tmp_path):
    source_root = tmp_path / "module"
    source_root.mkdir()
    (source_root / "OrderController.java").write_text(
        """
        package demo;
        import org.springframework.web.bind.annotation.*;
        @RestController
        @RequestMapping("/api/orders")
        class OrderController {
            @PostMapping("query")
            public Object query(@RequestBody Object body) { return null; }
            @PostMapping("save")
            public Object save(@RequestBody Order body) { return null; }
        }
        """,
        encoding="utf-8",
    )
    (source_root / "Order.java").write_text(
        """
        package demo;
        import javax.persistence.*;
        @Entity
        @Table(name = "orders")
        class Order {
            @Column(name = "CODE")
            private String code;
            @Column(name = "NAME")
            private String name;
        }
        """,
        encoding="utf-8",
    )
    return source_root


def _create_environments(db_session, tmp_path):
    database_path = tmp_path / "source.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(
            text("create table orders (CODE varchar(20), NAME varchar(40))")
        )
        connection.execute(
            text("insert into orders (CODE, NAME) values ('A001', 'Sample order')")
        )
    engine.dispose()
    db_env = Environment(
        name="test-db",
        base_url="http://127.0.0.1:9",
        variables={},
        db_config={"db_type": "sqlite", "database": str(database_path)},
    )
    api_env = Environment(
        name="test-api",
        base_url="http://127.0.0.1:9",
        variables={"epToken": "token-value"},
        db_config=None,
    )
    db_session.add_all([db_env, api_env])
    db_session.commit()
    db_session.refresh(db_env)
    db_session.refresh(api_env)
    return db_env, api_env


def _create_cases(db_session):
    query_case = TestCase(
        title="订单查询",
        group_path="demo/orders",
        method="POST",
        url="/api/orders/query",
        headers={"Accept": "application/json", "epToken": "{{epToken}}"},
        params={"page": 1},
        body={"tableName": "orders", "code": "{{code}}"},
        is_active=True,
    )
    write_case = TestCase(
        title="订单保存",
        group_path="demo/orders",
        method="POST",
        url="/api/orders/save",
        headers={"Accept": "application/json"},
        params={},
        body={"code": "{{code}}", "name": "{{name}}"},
        is_active=True,
    )
    db_session.add_all([query_case, write_case])
    db_session.commit()
    return query_case, write_case


def _payload(source_root, db_env, api_env, **overrides):
    values = {
        "group_path": "demo/orders",
        "source_path": str(source_root),
        "db_environment_id": db_env.id,
        "api_environment_id": api_env.id,
        "max_cases": 20,
    }
    values.update(overrides)
    return AutoTestAnalyzeRequest(**values)


def test_analysis_derives_values_from_source_and_database(
    db_session, client, tmp_path
):
    source_root = _create_source(tmp_path)
    db_env, api_env = _create_environments(db_session, tmp_path)
    _create_cases(db_session)

    response = client.post(
        "/api/v1/auto-test/analyze",
        json=_payload(source_root, db_env, api_env).model_dump(),
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["source"]["endpoint_count"] == 2
    assert data["source"]["entity_count"] >= 1
    assert data["case_count"] == 2
    assert data["database"]["tables"][0]["name"] == "orders"

    query_plan = next(
        item for item in data["plans"] if item["url"] == "/api/orders/query"
    )
    write_plan = next(
        item for item in data["plans"] if item["url"] == "/api/orders/save"
    )
    assert query_plan["related_table"] == "orders"
    assert query_plan["generated_variables"]["code"] == "A001"
    assert "epToken" not in query_plan["generated_variables"]
    assert query_plan["runnable"] is True
    assert write_plan["write_like"] is True
    assert write_plan["runnable"] is True
    assert write_plan["skip_reason"] is None


def test_run_persists_case_details_and_exports_xlsx(db_session, client, tmp_path):
    source_root = _create_source(tmp_path)
    db_env, api_env = _create_environments(db_session, tmp_path)
    query_case, write_case = _create_cases(db_session)
    payload = _payload(source_root, db_env, api_env, max_cases=2)
    run = AutoTestRun(
        name="订单自动造数测试",
        group_path=payload.group_path,
        source_path=payload.source_path,
        db_environment_id=db_env.id,
        api_environment_id=api_env.id,
        status="queued",
        options={
            "max_cases": 2,
            "case_ids": [query_case.id, write_case.id],
        },
        created_by="test-admin-id",
    )
    db_session.add(run)
    db_session.commit()
    db_session.refresh(run)

    class FakeExecutor:
        def execute(self, request_def, assertions, variables, test_case_id):
            assert variables["code"] == "A001"
            return ExecutionResult(
                test_case_id=test_case_id,
                status="passed",
                duration=0.01,
                request=request_def,
                response=ResponseData(
                    status_code=200,
                    body={"code": "A001"},
                    text='{"code":"A001"}',
                    elapsed=0.01,
                ),
                executed_at=datetime.now(),
            )

    original = auto_test_service._build_executor
    auto_test_service._build_executor = lambda _environment: FakeExecutor()
    try:
        completed = auto_test_service.execute_auto_test_run(db_session, run.id)
    finally:
        auto_test_service._build_executor = original

    assert completed.status == "succeeded"
    assert completed.summary["total"] == 2
    assert completed.summary["passed"] == 2
    assert completed.summary["failed"] == 0
    assert completed.summary["error"] == 0
    assert completed.summary["skipped"] == 0
    assert all(
        item["generated_variables"]["code"] == "A001"
        for item in completed.report["execution"]["results"]
    )
    assert "token-value" not in json.dumps(completed.report, ensure_ascii=False)

    detail = client.get(f"/api/v1/auto-test/runs/{run.id}")
    assert detail.status_code == 200
    assert detail.json()["data"]["report"]["execution"]["results"][0]["status"] == "passed"

    export = client.get(f"/api/v1/auto-test/runs/{run.id}/export")
    assert export.status_code == 200
    assert export.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert export.content.startswith(b"PK")


def test_create_run_queues_background_job(
    db_session, client, tmp_path, monkeypatch
):
    source_root = _create_source(tmp_path)
    db_env, api_env = _create_environments(db_session, tmp_path)
    _create_cases(db_session)
    called: list[str] = []
    monkeypatch.setattr(
        "app.api.v1.auto_test.run_auto_test_job",
        lambda run_id: called.append(run_id),
    )
    payload = AutoTestRunCreate(
        **_payload(
            source_root,
            db_env,
            api_env,
            max_cases=2,
        ).model_dump(),
    )
    payload.name = "queued test"
    response = client.post(
        "/api/v1/auto-test/runs",
        json=payload.model_dump(),
    )
    assert response.status_code == 200, response.text
    run_id = response.json()["data"]["id"]
    assert called == [run_id]
    listed = client.get("/api/v1/auto-test/runs")
    assert listed.status_code == 200
    assert listed.json()["data"][0]["id"] == run_id


def test_unknown_group_is_rejected(db_session, client, tmp_path):
    source_root = _create_source(tmp_path)
    db_env, api_env = _create_environments(db_session, tmp_path)
    response = client.post(
        "/api/v1/auto-test/analyze",
        json=AutoTestRunCreate(
            **_payload(
                source_root,
                db_env,
                api_env,
                group_path="missing/group",
            ).model_dump(),
            name="missing",
        ).model_dump(),
    )
    assert response.status_code == 422, response.text
    assert "接口分组不存在" in response.json()["message"]
