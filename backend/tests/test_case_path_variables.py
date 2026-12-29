"""路径参数未替换时不能把占位符原样发给真实接口."""
from __future__ import annotations

import httpx
from sqlalchemy import select

from app.models.call_history import CallHistory
from app.models.test_case import TestCase as ApiTestCase


def test_run_saved_case_blocks_unresolved_path_variable(
    client, monkeypatch, db_session
):
    called = False
    real_client = httpx.Client

    def patched_client(*args, **kwargs):
        nonlocal called
        called = True
        return real_client(*args, **kwargs)

    monkeypatch.setattr("httpx.Client", patched_client)
    case = ApiTestCase(
        title="按手册号查询审核通过的最新表头",
        method="GET",
        url="https://api.test/swgd-custom-phandbook/v1/eml/auditPassHead/:emlNo",
        headers={},
        params={},
    )
    db_session.add(case)
    db_session.commit()

    response = client.post(f"/api/v1/execution/run/{case.id}")

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["status"] == "error"
    assert "URL 中存在未解析路径变量: :emlNo" in data["error_message"]
    assert data["response"] is None
    assert called is False
    history = db_session.scalar(
        select(CallHistory)
        .where(CallHistory.test_case_id == case.id)
        .order_by(CallHistory.executed_at.desc())
    )
    assert history.status == "error"
    assert history.status_code is None
