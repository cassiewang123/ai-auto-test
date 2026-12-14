"""用例手动颜色标记（color_tag）的读写测试。"""

from __future__ import annotations

import pytest
from sqlalchemy import select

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
