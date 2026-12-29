"""用例手动颜色标记（color_tag）的读写测试。"""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.api.v1.history import save_history
from app.models.call_history import CallHistory
from app.models.test_case import TestCase
from app.schemas.test_case import TestCaseCreate, TestCaseUpdate


def _make_case(db, **overrides) -> TestCase:
    defaults = {
        "title": "color tag case",
        "method": "GET",
        "url": "{{baseUrl}}/demo",
        "headers": {},
        "params": {},
        "markers": [],
        "extract_rules": [],
    }
    defaults.update(overrides)
    case = TestCase(**defaults)
    db.add(case)
    db.commit()
    db.refresh(case)
    return case


def test_color_tag_defaults_to_none(db_session):
    case = _make_case(db_session)
    assert case.color_tag is None


@pytest.mark.parametrize("color", ["green", "red", "yellow", "blue", "gray"])
def test_color_tag_can_be_set(db_session, color):
    case = _make_case(db_session)
    payload = TestCaseUpdate(color_tag=color)
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(case, field, value)
    db_session.commit()
    db_session.refresh(case)
    assert case.color_tag == color


def test_color_tag_can_be_cleared(db_session):
    case = _make_case(db_session, color_tag="red")
    assert case.color_tag == "red"
    # 前端清除标记时传空字符串，应落库为空（恢复自动着色）
    payload = TestCaseUpdate(color_tag="")
    update = payload.model_dump(exclude_unset=True)
    setattr(case, "color_tag", update["color_tag"] or None)
    db_session.commit()
    db_session.refresh(case)
    assert case.color_tag is None


def test_color_tag_is_persisted_across_sessions(db_session):
    """重启/刷新后颜色不消失：值必须落在数据库里。"""
    case = _make_case(db_session, color_tag="blue")
    case_id = case.id
    db_session.expire_all()
    reloaded = db_session.execute(
        select(TestCase).where(TestCase.id == case_id)
    ).scalars().one()
    assert reloaded.color_tag == "blue"


def test_color_tag_in_create_schema():
    payload = TestCaseCreate(
        title="t",
        method="GET",
        url="/x",
        color_tag="green",
    )
    assert payload.color_tag == "green"


def test_color_tag_rejects_overlong_value():
    with pytest.raises(Exception):
        TestCaseUpdate(color_tag="x" * 21)


def _create_case(client, **overrides) -> dict:
    payload = {
        "title": "handle failed case",
        "method": "POST",
        "url": "http://example.com/demo",
        "headers": {},
        "params": {},
        "body": {"value": 1},
    }
    payload.update(overrides)
    response = client.post("/api/v1/test-cases", json=payload)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _add_history(db, case_id: str, status: str) -> None:
    db.add(
        CallHistory(
            method="POST",
            url="http://example.com/demo",
            status=status,
            test_case_id=case_id,
        )
    )
    db.commit()


def test_editing_failed_request_marks_it_resolved(client, db_session):
    case = _create_case(client)
    _add_history(db_session, case["id"], "failed")

    response = client.put(
        f"/api/v1/test-cases/{case['id']}",
        json={"body": {"value": 2}},
    )

    assert response.status_code == 200, response.text
    assert response.json()["data"]["color_tag"] == "blue"
    db_session.expire_all()
    assert db_session.get(TestCase, case["id"]).color_tag == "blue"


def test_editing_without_failed_history_keeps_auto_status(client, db_session):
    case = _create_case(client)
    _add_history(db_session, case["id"], "passed")

    response = client.put(
        f"/api/v1/test-cases/{case['id']}",
        json={"body": {"value": 2}},
    )

    assert response.status_code == 200
    assert response.json()["data"]["color_tag"] is None


def test_group_change_does_not_mark_failed_case_resolved(client, db_session):
    case = _create_case(client)
    _add_history(db_session, case["id"], "failed")

    response = client.put(
        f"/api/v1/test-cases/{case['id']}",
        json={"group_path": "new/group"},
    )

    assert response.status_code == 200
    assert response.json()["data"]["color_tag"] is None


def test_explicit_manual_color_is_not_overwritten_when_editing(client, db_session):
    case = _create_case(client, color_tag="red")
    _add_history(db_session, case["id"], "failed")

    response = client.put(
        f"/api/v1/test-cases/{case['id']}",
        json={"body": {"value": 2}},
    )

    assert response.status_code == 200
    assert response.json()["data"]["color_tag"] == "red"


def test_new_execution_clears_resolved_and_restores_auto_status(db_session):
    case = _make_case(db_session, color_tag="blue")

    save_history(
        db_session,
        method="GET",
        url=case.url,
        status="passed",
        duration=0.1,
        test_case_id=case.id,
    )

    db_session.expire_all()
    assert db_session.get(TestCase, case.id).color_tag is None
