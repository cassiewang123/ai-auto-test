"""Rework P1-24 tests: /auth/login per-account and per-IP failure rate limiting."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.api.v1 import auth as auth_module
from app.database import get_db
from app.main import create_app
from app.services.security.login_rate_limiter import LoginRateLimiter


@pytest.fixture()
def auth_client(db_session, monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("ALLOW_PUBLIC_REGISTRATION", "true")
    get_settings.cache_clear()
    app = create_app()

    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


def _register_user(client: TestClient, username: str, password: str = "correct-pw") -> None:
    resp = client.post(
        "/api/v1/auth/register",
        json={"username": username, "email": f"{username}@example.test", "password": password},
    )
    assert resp.status_code == 200, resp.text


def test_account_lockout_and_other_user_unaffected(auth_client: TestClient) -> None:
    _register_user(auth_client, "alice")
    _register_user(auth_client, "bob")

    for _ in range(5):
        resp = auth_client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": "wrong"}
        )
        assert resp.status_code == 401

    locked = auth_client.post(
        "/api/v1/auth/login", json={"username": "alice", "password": "correct-pw"}
    )
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0
    assert "登录失败次数过多" in locked.json()["message"]

    # Another account from the same IP is not cross-locked.
    bob_resp = auth_client.post(
        "/api/v1/auth/login", json={"username": "bob", "password": "correct-pw"}
    )
    assert bob_resp.status_code == 200


def test_lockout_expires_after_cooldown(auth_client: TestClient, monkeypatch) -> None:
    _register_user(auth_client, "alice")
    now = [100.0]
    limiter = LoginRateLimiter(clock=lambda: now[0])
    monkeypatch.setattr(auth_module, "login_rate_limiter", limiter)

    for _ in range(5):
        r = auth_client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": "wrong"}
        )
        assert r.status_code == 401

    assert (
        auth_client.post(
            "/api/v1/auth/login", json={"username": "alice", "password": "correct-pw"}
        ).status_code
        == 429
    )

    now[0] += 61.0
    ok = auth_client.post(
        "/api/v1/auth/login", json={"username": "alice", "password": "correct-pw"}
    )
    assert ok.status_code == 200


def test_success_resets_non_locked_failure_count(auth_client: TestClient) -> None:
    _register_user(auth_client, "carol")

    for _ in range(3):
        assert (
            auth_client.post(
                "/api/v1/auth/login", json={"username": "carol", "password": "wrong"}
            ).status_code
            == 401
        )
    assert (
        auth_client.post(
            "/api/v1/auth/login", json={"username": "carol", "password": "correct-pw"}
        ).status_code
        == 200
    )
    for _ in range(3):
        assert (
            auth_client.post(
                "/api/v1/auth/login", json={"username": "carol", "password": "wrong"}
            ).status_code
            == 401
        )
    # 3 + reset + 3 should not hit the 5-failure threshold.
    assert (
        auth_client.post(
            "/api/v1/auth/login", json={"username": "carol", "password": "correct-pw"}
        ).status_code
        == 200
    )


def test_ip_rate_limit_blocks_password_spray(auth_client: TestClient) -> None:
    _register_user(auth_client, "freshuser")

    for idx in range(15):
        resp = auth_client.post(
            "/api/v1/auth/login",
            json={"username": f"spray-{idx}", "password": "wrong"},
        )
        assert resp.status_code == 401

    blocked = auth_client.post(
        "/api/v1/auth/login",
        json={"username": "freshuser", "password": "correct-pw"},
    )
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


def test_spoofed_x_forwarded_for_cannot_bypass_lockout(auth_client: TestClient) -> None:
    _register_user(auth_client, "dave")

    for idx in range(5):
        resp = auth_client.post(
            "/api/v1/auth/login",
            json={"username": "dave", "password": "wrong"},
            headers={"X-Forwarded-For": f"10.0.0.{idx + 1}"},
        )
        assert resp.status_code == 401

    bypass = auth_client.post(
        "/api/v1/auth/login",
        json={"username": "dave", "password": "correct-pw"},
        headers={"X-Forwarded-For": "203.0.113.99"},
    )
    assert bypass.status_code == 429
    assert int(bypass.headers["Retry-After"]) > 0
