"""P2-15: Mock 高级字段表单/接口契约 — 部分更新不丢字段，预留字段拒绝非空写入."""
from __future__ import annotations

from app.models.mock_config import MockConfig


def _create(client, **overrides):  # noqa: ANN001
    payload = {
        "name": "adv-mock",
        "method": "POST",
        "path": "/orders/adv",
        "status_code": 200,
        "response_headers": {"Content-Type": "application/json"},
        "response_body": '{"ok": true}',
        "delay_ms": 10,
        "is_enabled": True,
        "priority": 7,
        "match_rules": {"request.headers.x-token": "ok", "request.body.role": "qa"},
        "response_template": '{"greeting":"hello-{{request.headers.x-token}}"}',
        "fault_injection": {
            "delay_ms": 25,
            "error_rate": 0.0,
            "error_status": 503,
            "timeout": False,
            "disconnect": False,
        },
    }
    payload.update(overrides)
    return client.post("/api/v1/mock-service", json=payload)


def test_create_roundtrips_advanced_fields_and_partial_update_preserves_them(client):  # noqa: ANN001
    resp = _create(client)
    assert resp.status_code == 200, resp.text
    cfg_id = resp.json()["data"]["id"]

    detail = client.get(f"/api/v1/mock-service/{cfg_id}").json()["data"]
    assert detail["priority"] == 7
    assert detail["match_rules"] == {
        "request.headers.x-token": "ok",
        "request.body.role": "qa",
    }
    assert detail["response_template"] == '{"greeting":"hello-{{request.headers.x-token}}"}'
    assert detail["fault_injection"]["delay_ms"] == 25
    assert detail["fault_injection"]["error_status"] == 503

    # 只改名称（部分更新）：其它高级字段不得被清空
    partial = client.put(f"/api/v1/mock-service/{cfg_id}", json={"name": "renamed"})
    assert partial.status_code == 200, partial.text
    after = client.get(f"/api/v1/mock-service/{cfg_id}").json()["data"]
    assert after["name"] == "renamed"
    assert after["priority"] == 7
    assert after["match_rules"] == detail["match_rules"]
    assert after["response_template"] == detail["response_template"]
    assert after["fault_injection"] == detail["fault_injection"]

    # 高级字段可单独更新
    upd = client.put(
        f"/api/v1/mock-service/{cfg_id}",
        json={"priority": 9, "match_rules": {"request.body.role": "dev"}},
    )
    assert upd.status_code == 200, upd.text
    again = client.get(f"/api/v1/mock-service/{cfg_id}").json()["data"]
    assert again["priority"] == 9
    assert again["match_rules"] == {"request.body.role": "dev"}
    assert again["response_template"] == detail["response_template"]
    assert again["fault_injection"] == detail["fault_injection"]


def test_public_mock_endpoint_honors_template_and_match_rules(client):  # noqa: ANN001
    resp = _create(client, path="/orders/public-adv", priority=3)
    assert resp.status_code == 200, resp.text
    ok = client.post(
        "/api/v1/mock/orders/public-adv",
        headers={"X-Token": "ok"},
        json={"role": "qa"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json() == {"greeting": "hello-ok"}

    miss = client.post(
        "/api/v1/mock/orders/public-adv",
        headers={"X-Token": "bad"},
        json={"role": "qa"},
    )
    assert miss.status_code == 404


def test_unimplemented_reserved_fields_are_rejected_not_silently_ignored(client):  # noqa: ANN001
    stateful = _create(client, stateful_config={"counter": 1})
    assert stateful.status_code == 422, stateful.text
    assert "stateful_config" in stateful.text

    rate = _create(
        client,
        fault_injection={"delay_ms": 0, "rate_limit": 10},
    )
    assert rate.status_code == 422, rate.text
    assert "rate_limit" in rate.text

    # 更新接口同样拒绝
    cfg_id = _create(client).json()["data"]["id"]
    bad_update = client.put(
        f"/api/v1/mock-service/{cfg_id}",
        json={"stateful_config": {"counter": 1}},
    )
    assert bad_update.status_code == 422, bad_update.text
    bad_rate = client.put(
        f"/api/v1/mock-service/{cfg_id}",
        json={"fault_injection": {"rate_limit": 5}},
    )
    assert bad_rate.status_code == 422, bad_rate.text
    assert client.get(f"/api/v1/mock-service/{cfg_id}").json()["data"]["name"] == "adv-mock"
