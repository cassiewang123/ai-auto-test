"""P2-18: 密码强度全环境统一 >=8 位（strip 后非空白）+ 公开注册默认关闭."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import get_db
from app.main import create_app


@pytest.fixture()
def public_client(db_session, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "development")
    monkeypatch.delenv("ALLOW_PUBLIC_REGISTRATION", raising=False)
    get_settings.cache_clear()
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    try:
        with TestClient(app) as c:
            yield c
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


def _register(client, username, password, email=None):
    return client.post(
        "/api/v1/auth/register",
        json={
            "username": username,
            "email": email or f"{username}@example.test",
            "password": password,
        },
    )


def test_default_settings_registration_closed_and_config_endpoint(public_client):
    assert get_settings().public_registration_enabled is False
    cfg = public_client.get("/api/v1/auth/registration-config")
    assert cfg.status_code == 200
    assert cfg.json()["data"] == {"public_registration_enabled": False}


def test_development_env_rejects_weak_passwords_for_first_and_all_users(public_client):
    # strip 后不足 8 位 / 纯空白 / 全角空白均 422
    for weak in ["short", "1234567", "        ", "　　", "   abc   "]:
        resp = _register(public_client, "weakuser", weak)
        assert resp.status_code == 422, f"{weak!r} -> {resp.status_code} {resp.text}"

    # 首个用户（引导管理员）用强密码可注册成功（不受公开注册关闭影响）
    first = _register(public_client, "firstadmin", "  strongpass1  ")
    assert first.status_code == 200, first.text
    assert first.json()["data"]["is_superuser"] is True

    # 默认公开注册关闭：第二个用户即使强密码也被 403
    second = _register(public_client, "seconduser", "strongpass2")
    assert second.status_code == 403
    assert "公开注册" in second.text


def test_public_registration_enabled_only_by_explicit_env(public_client, monkeypatch):
    monkeypatch.setenv("ALLOW_PUBLIC_REGISTRATION", "true")
    get_settings.cache_clear()
    assert public_client.get("/api/v1/auth/registration-config").json()["data"] == {
        "public_registration_enabled": True
    }
    assert _register(public_client, "admin1", "adminpass1").status_code == 200
    # 开启后仍需强密码
    weak = _register(public_client, "weak2", "1234567")
    assert weak.status_code == 422
    strong = _register(public_client, "user2", "userpass22")
    assert strong.status_code == 200, strong.text


def test_admin_create_and_update_user_enforce_password_strength(public_client, monkeypatch):
    monkeypatch.setenv("ALLOW_PUBLIC_REGISTRATION", "true")
    get_settings.cache_clear()
    admin = _register(public_client, "admin2", "adminpass2").json()["data"]
    login = public_client.post(
        "/api/v1/auth/login", json={"username": "admin2", "password": "adminpass2"}
    )
    assert login.status_code == 200, login.text
    token = login.json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert admin["is_superuser"] is True

    for weak in ["short", "1234567", "        ", "　　"]:
        resp = public_client.post(
            "/api/v1/users",
            json={"username": "newbie", "email": "newbie@example.test", "password": weak},
            headers=headers,
        )
        assert resp.status_code == 422, f"{weak!r} -> {resp.status_code}"

    created = public_client.post(
        "/api/v1/users",
        json={"username": "newbie", "email": "newbie@example.test", "password": "goodpass88"},
        headers=headers,
    )
    assert created.status_code == 200, created.text
    uid = created.json()["data"]["id"]

    weak_update = public_client.put(
        f"/api/v1/users/{uid}", json={"password": "short"}, headers=headers
    )
    assert weak_update.status_code == 422
    ok_update = public_client.put(
        f"/api/v1/users/{uid}", json={"password": "anotherpass9"}, headers=headers
    )
    assert ok_update.status_code == 200, ok_update.text
