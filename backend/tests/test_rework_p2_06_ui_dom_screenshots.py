"""P2-06: UI 失败 DOM 截断脱敏、截图持久化并在记录详情返回。"""
from __future__ import annotations

import base64
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import create_app
from app.models.ui_test_case import UiTestCase
from app.models.ui_test_record import UiTestRecord
from app.models.user import User
from app.services.auth_service import get_current_user
from app.services.ui import execution_service


def _client_as(db_session, user):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _big_html() -> str:
    body = "<div>" + ("A" * 40000) + "</div>"
    secret = "<span>password=SuperSecret123456 token=abcdef1234567890</span>"
    return f"<html><body>{body}{secret}</body></html>"


def test_truncate_dom_snapshot_limits_size_and_sanitizes():
    html = _big_html()
    out = execution_service.truncate_dom_snapshot(html)
    assert out is not None
    assert len(out) <= execution_service.MAX_DOM_SNAPSHOT_CHARS + 80
    assert "DOM 快照已截断" in out
    assert "SuperSecret123456" not in out
    assert out.startswith("<html>")


def test_sanitize_step_results_truncates_dom():
    steps = [
        {"step": 1, "action": "click", "status": "failed", "dom_snapshot": _big_html()},
        {"step": 2, "action": "assert", "status": "passed"},
    ]
    cleaned = execution_service.sanitize_step_results(steps)
    assert len(cleaned[0]["dom_snapshot"]) < 25 * 1024
    assert "DOM 快照已截断" in cleaned[0]["dom_snapshot"]
    assert cleaned[1] == {"step": 2, "action": "assert", "status": "passed"}
    assert "dom_snapshot" not in cleaned[1]


def test_collect_persistable_screenshots_limits_count_and_size():
    small = base64.b64encode(b"x" * 100).decode()
    huge = base64.b64encode(b"x" * (600 * 1024)).decode()
    shots = [small] * 3 + [huge, small] + [small] * 5
    out = execution_service.collect_persistable_screenshots(shots)
    assert len(out) == execution_service.MAX_PERSISTED_SCREENSHOTS
    assert all(len(base64.b64decode(s)) <= execution_service.MAX_SCREENSHOT_BYTES for s in out)


def test_ui_record_detail_returns_screenshots_and_truncated_dom(db_session):
    admin = User(
        id="p206-admin",
        username="p206admin",
        email="p206@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=True,
    )
    db_session.add(admin)
    db_session.add(
        UiTestCase(
            id="p206-case",
            title="P206 用例",
            url="/ui-test-page",
            browser_type="chrome",
            steps=[],
        )
    )
    db_session.add(
        UiTestRecord(
            id="p206-rec",
            case_id="p206-case",
            case_title="P206 用例",
            url="/ui-test-page",
            browser_type="chrome",
            status="failed",
            total_steps=1,
            passed_steps=0,
            failed_steps=1,
            duration=1.2,
            error="步骤 1 (click) 失败",
            step_results=[
                {
                    "step": 1,
                    "action": "click",
                    "status": "failed",
                    "dom_snapshot": execution_service.truncate_dom_snapshot(_big_html()),
                }
            ],
            screenshots=["ZmFrZS1zY3JlZW4="],
            triggered_by="manual",
        )
    )
    db_session.commit()

    with _client_as(db_session, admin) as client:
        resp = client.get("/api/v1/ui-test-records/p206-rec")
        assert resp.status_code == 200, resp.text
        data = resp.json()["data"]
        assert data["screenshots"] == ["ZmFrZS1zY3JlZW4="]
        dom = data["step_results"][0]["dom_snapshot"]
        assert len(dom) < 25 * 1024
        assert "DOM 快照已截断" in dom
        assert "SuperSecret123456" not in dom


def test_run_endpoint_persists_screenshots_and_truncated_dom(db_session, monkeypatch):
    admin = User(
        id="p206-admin2",
        username="p206admin2",
        email="p206b@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=True,
    )
    case = UiTestCase(
        id="p206-case2",
        title="P206 运行",
        url="http://127.0.0.1:18081/ui-test-page",
        browser_type="chrome",
        steps=[{"action": "click", "selector": "#nonexistent"}],
        retry_count=0,
    )
    db_session.add_all([admin, case])
    db_session.commit()

    fake_shot = base64.b64encode(b"\x89PNG fake").decode()

    def fake_execute(**kwargs):
        return (
            {
                "status": "failed",
                "total_steps": 1,
                "passed_steps": 0,
                "failed_steps": 1,
                "error": "步骤 1 (click) 失败: 点击失败",
                "steps": execution_service.sanitize_step_results([
                    {"step": 1, "action": "click", "status": "failed", "dom_snapshot": _big_html()}
                ]),
                "screenshots": [fake_shot],
                "persisted_screenshots": [fake_shot],
                "final_url": kwargs["url"],
                "errors": [],
                "trace_path": None,
            },
            [{"attempt": 1, "status": "failed", "duration": 0.2, "error": "x"}],
            1,
        )

    monkeypatch.setattr("app.api.v1.ui_test_cases.execute_ui_case", fake_execute)
    with _client_as(db_session, admin) as client:
        resp = client.post("/api/v1/ui-test-cases/p206-case2/run")
        assert resp.status_code == 200, resp.text
        payload = resp.json()["data"]
        assert payload["status"] == "failed"
        record_id = payload["record_id"]
        db_session.expire_all()
        record = db_session.get(UiTestRecord, record_id)
        assert record is not None
        assert record.screenshots == [fake_shot]
        dom = record.step_results[0]["dom_snapshot"]
        assert len(dom) < 25 * 1024
        assert "DOM 快照已截断" in dom

        detail = client.get(f"/api/v1/ui-test-records/{record_id}")
        assert detail.status_code == 200
        assert detail.json()["data"]["screenshots"] == [fake_shot]
