"""P2-10: Mock 公开免 JWT 调用入口，管理接口仍需鉴权。"""
from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import create_app
from app.models.mock_config import MockConfig
from app.models.user import User
from app.services.auth_service import get_current_user


def _client_as(db_session, user):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def _client_public(db_session):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    return TestClient(app)


def test_public_mock_dispatch_works_without_jwt_and_keeps_crud_protected(db_session):
    admin = User(
        id="p210-admin",
        username="p210admin",
        email="p210@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=True,
    )
    db_session.add(admin)
    cfg = MockConfig(
        id="p210-cfg",
        name="p210-mock",
        method="POST",
        path="/orders/ping",
        status_code=200,
        response_body='{"pong": true}',
        is_enabled=True,
        priority=5,
        match_rules='{"request.headers.x-token": "ok"}',
        response_template='{"greeting":"hello-{{request.headers.x-token}}"}',
    )
    db_session.add(cfg)
    db_session.commit()

    # 先验证匿名访问管理接口被拒（不会触发 mock handler 关闭 session）
    with _client_public(db_session) as c:
        assert c.get("/api/v1/mock-service").status_code == 401
        assert c.get("/api/v1/mock-service/p210-cfg").status_code == 401

    # 登录用户（管理员）可访问管理接口与原鉴权 Mock 路径，公开入口同样可用
    with _client_as(db_session, admin) as authed:
        assert authed.get("/api/v1/mock-service").status_code == 200
        legacy = authed.post(
            "/api/v1/mock-service/mock/orders/ping",
            headers={"X-Token": "ok"},
            json={},
        )
        assert legacy.status_code == 200
        assert legacy.json() == {"greeting": "hello-ok"}

    # 全新的匿名客户端验证公开入口（match_rules / response_template 生效）
    db_session.add(admin)
    db_session.commit()
    with _client_public(db_session) as c:
        ok = c.post(
            "/api/v1/mock/orders/ping",
            headers={"X-Token": "ok"},
            json={"a": 1},
        )
        assert ok.status_code == 200, ok.text
        assert ok.json() == {"greeting": "hello-ok"}

        # 未满足 match_rules 时返回 404
        miss = c.post("/api/v1/mock/orders/ping", headers={"X-Token": "bad"}, json={})
        assert miss.status_code == 404
