"""用例级超时：慢接口不应在默认 30 秒被平台先判超时.

问题背景（线上现象）：
    执行 /api/codeTable/releaseTable 时，页面显示「执行超时」，
    HTTP 状态「--」，耗时固定在 30336 ms，调用历史里是
    ``ReadTimeout: timed out``。直连该网关实测 200 秒以上仍未返回，
    说明是平台按默认 30 秒先放弃了请求 —— 接口本身慢/卡住，平台配置
    无处可调，用户只能看到一句「照时超时」。

本组用例锁定修复后的行为：
    1. 用例 ``timeout`` 能传达到真正发出的 HTTP 请求（单条执行/批量执行）；
    2. 未配置或非法值时回退到历史上的 30 秒，行为不变；
    3. 批量执行不会把用例已放宽的超时改回更小的值。
"""
from __future__ import annotations

import httpx
import pytest

from app.models.test_case import TestCase as ApiTestCase
from app.services.execution.variables import (
    DEFAULT_CASE_TIMEOUT,
    MAX_CASE_TIMEOUT,
    case_timeout,
)


@pytest.fixture(autouse=True)
def allow_private_execution(monkeypatch):
    """这些用例访问 192.168.x.x 的 mock 地址，需显式放行私网."""
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "URL_ALLOW_PRIVATE", True)


def _patch_client(monkeypatch, handler):
    """把 httpx.Client 换成注入 MockTransport 的版本，并记录 timeout."""
    captured: dict = {}
    real_client = httpx.Client

    def recorded(request: httpx.Request) -> httpx.Response:
        captured.setdefault("timeouts", []).append(request.extensions.get("timeout"))
        return handler(request)

    def patched_client(*args, **kwargs):
        captured["timeout"] = kwargs.get("timeout")
        kwargs.setdefault("transport", httpx.MockTransport(recorded))
        return real_client(*args, **kwargs)

    monkeypatch.setattr("httpx.Client", patched_client)
    return captured


# ----------------------------- 单元：取值与兜底 -----------------------------


class _Case:
    def __init__(self, timeout):
        self.timeout = timeout


def test_case_timeout_defaults_when_missing():
    assert case_timeout(_Case(None)) == DEFAULT_CASE_TIMEOUT


@pytest.mark.parametrize("bad", [0, -1, "abc", object()])
def test_case_timeout_falls_back_on_invalid_values(bad):
    """非法值不能让执行直接崩掉，也不能变成 0（等于立即超时）."""
    assert case_timeout(_Case(bad)) == DEFAULT_CASE_TIMEOUT


def test_case_timeout_is_capped():
    assert case_timeout(_Case(10_000)) == MAX_CASE_TIMEOUT


def test_case_timeout_honours_configured_value():
    assert case_timeout(_Case(120)) == 120.0


# ----------------------------- 接口：单条执行 -----------------------------


def test_run_saved_case_uses_configured_timeout(client, monkeypatch, db_session):
    """单条执行应把用例里配置的 120 秒带到真实请求上，而不是写死的 30 秒."""
    case = ApiTestCase(
        title="慢接口（触发远端刷新）",
        method="POST",
        url="http://192.168.120.82:9002/api/codeTable/releaseTable",
        headers={"Content-Type": "application/json"},
        params={},
        body={"tableName": "Z_BBD_HS_CODE"},
        timeout=120,
    )
    db_session.add(case)
    db_session.commit()

    captured = _patch_client(monkeypatch, lambda r: httpx.Response(200, json={"flag": "S"}))

    response = client.post(f"/api/v1/execution/run/{case.id}")

    assert response.status_code == 200
    assert captured["timeout"] == 120


def test_run_saved_case_without_timeout_keeps_30s(client, monkeypatch, db_session):
    """没有单独配置超时的用例保持原有 30 秒，避免影响存量用例."""
    case = ApiTestCase(
        title="默认超时",
        method="GET",
        url="http://192.168.120.82:9002/v1/default",
        headers={},
        params={},
    )
    db_session.add(case)
    db_session.commit()

    captured = _patch_client(monkeypatch, lambda r: httpx.Response(200, json={"ok": True}))

    response = client.post(f"/api/v1/execution/run/{case.id}")

    assert response.status_code == 200
    assert captured["timeout"] == DEFAULT_CASE_TIMEOUT


# ----------------------------- 接口：批量执行 -----------------------------


def test_batch_execute_keeps_widened_case_timeout(client, monkeypatch, db_session):
    """批量执行不能把用例放宽过的超时又压回批量默认值（60 秒）."""
    case = ApiTestCase(
        title="批量里的慢接口",
        method="POST",
        url="http://192.168.120.82:9002/api/codeTable/releaseTable",
        headers={},
        params={},
        body=None,
        timeout=300,
    )
    db_session.add(case)
    db_session.commit()

    captured = _patch_client(monkeypatch, lambda r: httpx.Response(200, json={"ok": True}))

    response = client.post(
        "/api/v1/test-cases/batch-execute",
        json={"case_ids": [case.id]},
    )

    assert response.status_code == 200
    assert captured["timeout"] == 300


def test_batch_execute_lifts_short_case_timeout_to_batch_floor(
    client, monkeypatch, db_session
):
    """批量执行仍保留「比默认 30s 更宽松」的既有约定."""
    case = ApiTestCase(
        title="未配置超时的批量用例",
        method="GET",
        url="http://192.168.120.82:9002/v1/batch",
        headers={},
        params={},
    )
    db_session.add(case)
    db_session.commit()

    captured = _patch_client(monkeypatch, lambda r: httpx.Response(200, json={"ok": True}))

    response = client.post(
        "/api/v1/test-cases/batch-execute",
        json={"case_ids": [case.id]},
    )

    assert response.status_code == 200
    assert captured["timeout"] == 60.0


# ----------------------------- 响应模型 -----------------------------


def test_timeout_round_trips_through_case_api(client, db_session):
    """新建/更新/读取用例时 timeout 必须能持久化，否则改完立刻失效."""
    created = client.post(
        "/api/v1/test-cases",
        json={
            "title": "超时可持久化",
            "method": "GET",
            "url": "http://192.168.120.82:9002/v1/keepalive",
            "timeout": 180,
        },
    )
    assert created.status_code == 200
    case_id = created.json()["data"]["id"]
    assert created.json()["data"]["timeout"] == 180

    updated = client.put(f"/api/v1/test-cases/{case_id}", json={"timeout": 240})
    assert updated.status_code == 200
    assert updated.json()["data"]["timeout"] == 240

    fetched = client.get(f"/api/v1/test-cases/{case_id}")
    assert fetched.json()["data"]["timeout"] == 240


def test_timeout_rejects_out_of_range_values(client):
    """非法超时值应在入口就被拒绝，而不是存进去之后才在执行时兜底."""
    response = client.post(
        "/api/v1/test-cases",
        json={
            "title": "非法超时",
            "method": "GET",
            "url": "http://192.168.120.82:9002/v1/bad",
            "timeout": 0,
        },
    )
    assert response.status_code == 422
