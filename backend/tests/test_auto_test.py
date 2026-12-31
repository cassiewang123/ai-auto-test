"""Tests for the code/database-assisted automated API test workbench."""

from __future__ import annotations

import io
import json
from datetime import datetime

from openpyxl import load_workbook
from sqlalchemy import create_engine, select, text

from app.models.auto_test import AutoTestRun
from app.models.call_history import CallHistory
from app.models.environment import Environment
from app.models.global_variable import GlobalVariable
from app.models.test_case import TestCase
from app.schemas.auto_test import AutoTestAnalyzeRequest, AutoTestRunCreate
from app.schemas.execution import ExecutionResult, ResponseData
from app.services import auto_test_service
from app.services.security.data_redaction import redact_sensitive_data


class _SharedSession:
    """Session-compatible wrapper that keeps the test's transaction visible."""

    def __init__(self, session):
        self._session = session

    def __enter__(self):
        return self._session

    def __exit__(self, exc_type, exc, tb):
        return False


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
        create_like=True,
    )
    assert body["tableName"] == "orders"
    # 新建时主键必须重新生成，不能复用用例里的示例值
    assert body["id"] != "1"
    # 其余字段使用数据库里的真实样例，而不是 "string" 占位或假数据
    assert body["name"] == "existing"


def test_write_body_prefers_database_sample_over_fake_example():
    """用例里的示例值（BTEST0000001 之类）应被数据库真实值替换。"""
    table = auto_test_service.TableAnalysis(
        name="npts_no_head",
        columns=[{"name": "EML_NO"}, {"name": "DCL_ETPS_NO"}],
        primary_key=["ID"],
        samples=[{"EML_NO": "2201W0000123", "DCL_ETPS_NO": "3111915005"}],
    )
    body = auto_test_service._generate_write_body(
        {"emlNo": "BTEST0000001", "dclEtpsNo": "200000001"},
        table,
        "AITEST_ABC123",
        0,
    )
    assert body["emlNo"] == "2201W0000123"
    assert body["dclEtpsNo"] == "3111915005"


def test_write_body_uses_documented_code_table_first():
    table = auto_test_service.TableAnalysis(
        name="npts_no_head",
        columns=[{"name": "DCL_ETPS_NO"}],
        primary_key=[],
        samples=[{"DCL_ETPS_NO": "from-db"}],
    )
    body = auto_test_service._generate_write_body(
        {"dclEtpsNo": "BTEST0000001"},
        table,
        "AITEST_ABC123",
        0,
        code_table_values={"申报单位编号": ["3122260001"]},
    )
    assert body["dclEtpsNo"] == "3122260001"


def test_write_body_keeps_original_when_no_real_value_available():
    body = auto_test_service._generate_write_body(
        {"reportYear": "2026", "remark": "接口文档示例"},
        None,
        "AITEST_ABC123",
        0,
    )
    assert body["reportYear"] == "2026"
    assert body["remark"] == "接口文档示例"


def test_is_create_like_distinguishes_create_and_update():
    assert auto_test_service._is_create_like("POST", "/v1/noHead/add") is True
    assert auto_test_service._is_create_like("POST", "/v1/noHead/save") is True
    assert auto_test_service._is_create_like("POST", "/v1/noHead/update") is False
    assert auto_test_service._is_create_like("POST", "/v1/noHead/delete") is False
    assert auto_test_service._is_create_like("DELETE", "/v1/noHead/{id}") is False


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


def test_analysis_path_param_prefers_database_sample_over_global_variable(
    db_session, client, tmp_path
):
    """全局变量 id=1000001 不能盖掉 :id 路径参数应取的数据库真实样例."""
    source_root = _create_source(tmp_path)
    db_env, api_env = _create_environments(db_session, tmp_path)
    engine = create_engine(f"sqlite:///{(tmp_path / 'source.db').as_posix()}")
    with engine.begin() as connection:
        connection.execute(text("alter table orders add column ID varchar(20)"))
        connection.execute(
            text("update orders set ID = '42' where CODE = 'A001'")
        )
    engine.dispose()
    db_session.add(
        GlobalVariable(
            name="id",
            value="1000001",
            var_type="string",
            scope="global",
            is_active=True,
        )
    )
    db_session.add(
        TestCase(
            title="订单详情",
            group_path="demo/orders",
            method="GET",
            url="/api/orders/detail/:id",
            headers={"Accept": "application/json"},
            params={},
            body={"tableName": "orders"},
            is_active=True,
        )
    )
    db_session.commit()

    response = client.post(
        "/api/v1/auto-test/analyze",
        json=_payload(source_root, db_env, api_env).model_dump(),
    )
    assert response.status_code == 200
    data = response.json()["data"]
    path_plan = next(
        item for item in data["plans"] if item["url"] == "/api/orders/detail/:id"
    )
    assert path_plan["path_values"] == {"id": "42"}


def test_run_persists_case_details_and_exports_xlsx(db_session, client, tmp_path):
    source_root = _create_source(tmp_path)
    db_env, api_env = _create_environments(db_session, tmp_path)
    query_case, write_case = _create_cases(db_session)
    payload = _payload(source_root, db_env, api_env, max_cases=2)
    from app.models.user import User

    db_session.add(
        User(
            id="test-admin-id",
            username="testadmin",
            email="admin@test.com",
            hashed_password="",
            is_active=True,
            is_superuser=True,
        )
    )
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
    original_factory = auto_test_service._session_factory
    auto_test_service._build_executor = lambda _environment: FakeExecutor()
    auto_test_service._session_factory = lambda: _SharedSession(db_session)
    try:
        completed = auto_test_service.execute_auto_test_run(db_session, run.id)
    finally:
        auto_test_service._build_executor = original
        auto_test_service._session_factory = original_factory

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

    histories = list(
        db_session.execute(
            select(CallHistory).where(CallHistory.source == "auto_test")
        )
        .scalars()
        .all()
    )
    assert len(histories) == 2
    assert {item.test_case_id for item in histories} == {
        query_case.id,
        write_case.id,
    }
    assert all(item.status == "passed" for item in histories)
    assert {item.id for item in histories} == {
        item["history_id"]
        for item in completed.report["execution"]["results"]
    }

    detail = client.get(f"/api/v1/auto-test/runs/{run.id}")
    assert detail.status_code == 200
    assert detail.json()["data"]["report"]["execution"]["results"][0]["status"] == "passed"

    recent = client.get("/api/v1/history/recent-summary")
    assert recent.status_code == 200
    assert {row["test_case_id"] for row in recent.json()["data"]} >= {
        query_case.id,
        write_case.id,
    }

    export = client.get(f"/api/v1/auto-test/runs/{run.id}/export")
    assert export.status_code == 200
    assert export.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert export.content.startswith(b"PK")

    workbook = load_workbook(io.BytesIO(export.content))
    details = workbook["接口明细"]
    headers = [cell.value for cell in details[1]]
    assert "关联表" in headers
    assert "测试数据" in headers
    table_column = headers.index("关联表") + 1
    data_column = headers.index("测试数据") + 1
    rows = list(details.iter_rows(min_row=2, values_only=True))
    assert rows
    assert all(row[table_column - 1] for row in rows)
    assert all(row[data_column - 1] for row in rows)
    assert any("orders" in str(row[table_column - 1]) for row in rows)
    workbook.close()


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
