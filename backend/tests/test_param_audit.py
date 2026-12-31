"""传参校验、自动修正造数、回写接口与执行链路测试。"""

from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import create_engine, select, text

from app.models.auto_test import AutoTestRun
from app.models.change_log import InterfaceChangeLog
from app.models.environment import Environment
from app.models.project import Project
from app.models.project_member import ProjectMember
from app.models.test_case import TestCase
from app.models.user import User
from app.schemas.auto_test import AutoTestAnalyzeRequest
from app.schemas.execution import ExecutionResult, ResponseData
from app.services import auto_test_service
from app.services.param_audit import audit_and_synthesize_plan
from app.services.source_param_extractor import (
    EndpointParamContract,
    FieldConstraint,
)


def _table():
    return auto_test_service.TableAnalysis(
        name="npts_order",
        columns=[
            {"name": "ID", "type": "VARCHAR(32)", "nullable": False},
            {"name": "DCL_ETPS_NO", "type": "VARCHAR(10)", "nullable": False},
            {"name": "QTY", "type": "INTEGER", "nullable": True},
        ],
        primary_key=["ID"],
        samples=[{"ID": "OLD_1", "DCL_ETPS_NO": "3111915005", "QTY": 5}],
    )


def _make_case(**kwargs):
    defaults = {
        "id": "case-1",
        "title": "测试接口",
        "method": "POST",
        "url": "/api/orders/save",
        "params": {},
        "body": None,
        "headers": {},
    }
    defaults.update(kwargs)
    return type("FakeCase", (), defaults)()


def test_audit_valid_case_passes():
    contract = EndpointParamContract(
        http_method="POST",
        path="/api/orders/save",
        controller="OrderController",
        method_name="save",
        file="OrderController.java",
        body_type_name="OrderReq",
        body_required=True,
        body_fields=[
            FieldConstraint("dclEtpsNo", "dclEtpsNo", "string", "String", required=True, max_length=10),
            FieldConstraint("qty", "qty", "integer", "Integer", required=False),
        ],
    )
    case = _make_case(body={"dclEtpsNo": "3111915005", "qty": 3})
    result = audit_and_synthesize_plan(
        case=case,
        contract=contract,
        table=_table(),
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="AUTO_T1",
        seed=0,
        create_like=False,
    )
    assert result.param_audit["status"] == "valid"
    assert result.param_audit["error_count"] == 0


def test_audit_detects_method_location_rename_unknown_type_and_length():
    contract = EndpointParamContract(
        http_method="POST",
        path="/api/orders/save",
        controller="OrderController",
        method_name="save",
        file="OrderController.java",
        body_type_name="OrderReq",
        body_required=True,
        body_fields=[
            FieldConstraint("dclEtpsNo", "dclEtpsNo", "string", "String", required=True, max_length=10),
            FieldConstraint("qty", "qty", "integer", "Integer", required=True),
            FieldConstraint("remark", "remark", "string", "String", required=False, max_length=5),
        ],
    )
    case = _make_case(
        method="GET",  # method_mismatch
        params={"dclEtpsNm": "BTEST0000001", "qty": "abc", "ghostField": "x", "remark": "12345678"},
        body=None,  # location_mismatch (params -> body)
    )
    result = audit_and_synthesize_plan(
        case=case,
        contract=contract,
        table=_table(),
        fallback_tables=[],
        code_table_values={"申报单位编号": ["3122260001"]},
        variables={},
        existing_path_values={},
        run_token="AUTO_T2",
        seed=1,
        create_like=False,
    )
    assert result.param_audit["status"] == "mismatch"
    codes = {item["code"] for item in result.param_audit["issues"]}
    assert "method_mismatch" in codes
    assert "location_mismatch" in codes
    assert "unknown_field" in codes
    assert "type_mismatch" in codes
    assert "length_exceeded" in codes
    assert result.corrected_method == "POST"
    assert result.corrected_params == {}
    assert "ghostField" not in result.corrected_body
    # 码表优先且满足长度约束
    assert result.corrected_body["dclEtpsNo"] == "3122260001"
    assert isinstance(result.corrected_body["qty"], int)
    assert len(result.corrected_body["remark"]) <= 5


def test_audit_open_map_does_not_flag_unknown_fields():
    contract = EndpointParamContract(
        http_method="POST",
        path="/api/orders/dynamic",
        controller="OrderController",
        method_name="dynamic",
        file="OrderController.java",
        body_type_name="Map<String, Object>",
        body_is_open=True,
        body_required=True,
        body_fields=[FieldConstraint("knownKey", "knownKey", "any", "Object")],
    )
    case = _make_case(body={"knownKey": "v1", "customKey": "keep-me"})
    result = audit_and_synthesize_plan(
        case=case,
        contract=contract,
        table=None,
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="AUTO_T3",
        seed=0,
        create_like=False,
    )
    assert result.param_audit["status"] == "valid"
    assert result.corrected_body["customKey"] == "keep-me"


def test_audit_query_endpoint_does_not_overfill_optional_filters():
    contract = EndpointParamContract(
        http_method="POST",
        path="/api/orders/query",
        controller="OrderController",
        method_name="query",
        file="OrderController.java",
        body_type_name="QueryReq",
        body_fields=[
            FieldConstraint("pageNum", "pageNum", "integer", "Integer", default_value=1),
            FieldConstraint("keyword", "keyword", "string", "String", required=False),
            FieldConstraint("status", "status", "string", "String", required=False),
            FieldConstraint("extraFilter", "extraFilter", "string", "String", required=False),
        ],
    )
    case = _make_case(url="/api/orders/query", body={"keyword": "abc"})
    result = audit_and_synthesize_plan(
        case=case,
        contract=contract,
        table=_table(),
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="AUTO_T4",
        seed=0,
        create_like=False,
    )
    assert result.corrected_body["keyword"] == "abc"
    assert result.corrected_body["pageNum"] == 1
    assert "status" not in result.corrected_body
    assert "extraFilter" not in result.corrected_body


def test_audit_create_like_regenerates_pk_and_fills_db_not_null():
    contract = EndpointParamContract(
        http_method="POST",
        path="/api/orders/add",
        controller="OrderController",
        method_name="add",
        file="OrderController.java",
        body_type_name="OrderReq",
        body_fields=[
            FieldConstraint("id", "id", "string", "String", required=False, max_length=32),
            FieldConstraint("dclEtpsNo", "dclEtpsNo", "string", "String", required=True, max_length=10),
            FieldConstraint("qty", "qty", "integer", "Integer", required=False),
        ],
    )
    case = _make_case(url="/api/orders/add", body={"id": "OLD_1"})
    result = audit_and_synthesize_plan(
        case=case,
        contract=contract,
        table=_table(),
        fallback_tables=[],
        code_table_values=None,
        variables={},
        existing_path_values={},
        run_token="AUTO_T5",
        seed=2,
        create_like=True,
    )
    assert result.corrected_body["id"] != "OLD_1"
    assert result.corrected_body["dclEtpsNo"] == "3111915005"
    assert result.corrected_body["qty"] == 5


def test_audit_template_placeholder_validated_against_resolved_value():
    contract = EndpointParamContract(
        http_method="POST",
        path="/api/orders/save",
        controller="OrderController",
        method_name="save",
        file="OrderController.java",
        body_type_name="OrderReq",
        body_fields=[
            FieldConstraint("qty", "qty", "integer", "Integer", required=True),
        ],
    )
    case = _make_case(body={"qty": "{{orderQty}}"})
    result = audit_and_synthesize_plan(
        case=case,
        contract=contract,
        table=None,
        fallback_tables=[],
        code_table_values=None,
        variables={"orderQty": 12},
        existing_path_values={},
        run_token="AUTO_T6",
        seed=0,
        create_like=False,
    )
    assert result.param_audit["status"] == "valid"
    assert result.corrected_body["qty"] == "{{orderQty}}"


def test_end_to_end_apply_fixes_execution_and_export(db_session, client, tmp_path):
    source_root = tmp_path / "svc"
    source_root.mkdir()
    (source_root / "SaveReq.java").write_text(
        """
        package demo;
        import javax.validation.constraints.*;
        public class SaveReq {
            @NotBlank
            @Size(max = 10)
            private String dclEtpsNo;
            @NotNull
            private Integer qty;
        }
        """,
        encoding="utf-8",
    )
    (source_root / "DemoController.java").write_text(
        """
        package demo;
        import org.springframework.web.bind.annotation.*;
        @RestController
        @RequestMapping("/api/demo")
        public class DemoController {
            @PostMapping("/save")
            public Object save(@RequestBody SaveReq req) { return null; }
        }
        """,
        encoding="utf-8",
    )
    db_file = tmp_path / "demo.db"
    engine = create_engine(f"sqlite:///{db_file.as_posix()}")
    with engine.begin() as conn:
        conn.execute(text("create table npts_demo (DCL_ETPS_NO varchar(10), QTY integer)"))
        conn.execute(text("insert into npts_demo values ('3111915005', 8)"))
    engine.dispose()

    db_env = Environment(
        name="demo-db",
        base_url="http://127.0.0.1:9",
        variables={},
        db_config={"db_type": "sqlite", "database": str(db_file)},
    )
    api_env = Environment(
        name="demo-api",
        base_url="http://127.0.0.1:9",
        variables={},
        db_config=None,
    )
    case = TestCase(
        title="保存示例",
        group_path="demo/audit",
        method="GET",
        url="/api/demo/save",
        headers={},
        params={"dclEtpsNo": "BTEST0000001"},
        body=None,
        is_active=True,
    )
    db_session.add_all([db_env, api_env, case])
    db_session.commit()
    db_session.refresh(case)

    analyze_resp = client.post(
        "/api/v1/auto-test/analyze",
        json={
            "group_path": "demo/audit",
            "source_path": str(source_root),
            "db_environment_id": db_env.id,
            "api_environment_id": api_env.id,
        },
    )
    assert analyze_resp.status_code == 200, analyze_resp.text
    data = analyze_resp.json()["data"]
    assert data["param_mismatch_count"] == 1
    assert data["source"]["dto_count"] >= 1
    plan = data["plans"][0]
    assert plan["corrected_method"] == "POST"
    assert plan["param_audit"]["status"] == "mismatch"
    assert plan["request_data"]["params"] == {}
    assert plan["request_data"]["body"]["dclEtpsNo"] == "3111915005"
    assert plan["request_data"]["body"]["qty"] == 8

    # 回写修正到用例
    fix_resp = client.post(
        "/api/v1/auto-test/apply-fixes",
        json={
            "fixes": [
                {
                    "case_id": case.id,
                    "method": plan["corrected_method"],
                    "params": plan["request_data"]["params"],
                    "body": plan["request_data"]["body"],
                    "update_body": True,
                }
            ]
        },
    )
    assert fix_resp.status_code == 200, fix_resp.text
    assert fix_resp.json()["data"]["updated_count"] == 1
    db_session.refresh(case)
    assert case.method == "POST"
    assert case.params == {}
    assert case.body == {"dclEtpsNo": "3111915005", "qty": 8}

    logs = list(
        db_session.execute(
            select(InterfaceChangeLog).where(InterfaceChangeLog.test_case_id == case.id)
        )
        .scalars()
        .all()
    )
    assert len(logs) == 1
    assert logs[0].action == "auto_test_fix"

    # 验证执行阶段使用修正后请求并导出带传参校验列的 Excel
    case.method = "GET"
    case.params = {"dclEtpsNo": "BTEST0000001"}
    case.body = None
    from app.models.user import User

    if db_session.get(User, "test-admin-id") is None:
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
        name="审计执行测试",
        group_path="demo/audit",
        source_path=str(source_root),
        db_environment_id=db_env.id,
        api_environment_id=api_env.id,
        status="queued",
        options={"max_cases": 10, "use_corrected_params": True},
        created_by="test-admin-id",
    )
    db_session.add(run)
    db_session.commit()
    db_session.refresh(run)

    captured_requests = []

    class FakeExecutor:
        def execute(self, request_def, assertions, variables, test_case_id):
            captured_requests.append(request_def)
            return ExecutionResult(
                test_case_id=test_case_id,
                status="passed",
                duration=0.02,
                request=request_def,
                response=ResponseData(status_code=200, body={"ok": True}, text='{"ok":true}', elapsed=0.02),
                executed_at=datetime.now(),
            )

    class _SharedSession:
        def __enter__(self_inner):
            return db_session

        def __exit__(self_inner, *args):
            return False

    orig_builder = auto_test_service._build_executor
    orig_factory = auto_test_service._session_factory
    auto_test_service._build_executor = lambda _env: FakeExecutor()
    auto_test_service._session_factory = lambda: _SharedSession()
    try:
        completed = auto_test_service.execute_auto_test_run(db_session, run.id)
    finally:
        auto_test_service._build_executor = orig_builder
        auto_test_service._session_factory = orig_factory

    assert len(captured_requests) == 1
    assert captured_requests[0].method == "POST"
    assert captured_requests[0].params == {}
    assert captured_requests[0].body == {"dclEtpsNo": "3111915005", "qty": 8}
    assert completed.summary["param_fixed_count"] == 1

    wb = load_workbook(io.BytesIO(auto_test_service.run_report_workbook(completed)))
    headers = [cell.value for cell in wb["接口明细"][1]]
    assert "传参校验" in headers
    assert "传参修正说明" in headers
    wb.close()


def test_apply_fixes_rejects_viewer_without_developer_role(db_session):
    from fastapi.testclient import TestClient

    from app.database import get_db
    from app.main import create_app
    from app.services.auth_service import get_current_user

    viewer = User(
        id="viewer-test-id",
        username="viewer_user",
        email="viewer@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=False,
    )
    project = Project(name="受限项目")
    db_session.add_all([viewer, project])
    db_session.flush()
    db_session.add(ProjectMember(project_id=project.id, user_id=viewer.id, role="viewer"))
    case = TestCase(
        title="受保护接口",
        group_path="sec/a",
        method="GET",
        url="/api/sec/a",
        project_id=project.id,
        is_active=True,
    )
    db_session.add(case)
    db_session.commit()

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: viewer
    with TestClient(app) as local_client:
        resp = local_client.post(
            "/api/v1/auto-test/apply-fixes",
            json={"fixes": [{"case_id": case.id, "method": "POST"}]},
        )
    app.dependency_overrides.clear()
    assert resp.status_code == 403
