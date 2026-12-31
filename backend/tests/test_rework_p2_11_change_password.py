"""P2-11: 普通用户自助改密，旧 JWT 立即失效，新密码可登录。"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.database import get_db
from app.main import create_app
from app.models.user import User
from app.services.auth_service import create_user_token
from app.core.security import hash_password


def _make_client(db_session):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    return TestClient(app)


def test_change_password_flow(db_session):
    user = User(
        id="p211-user",
        username="p211user",
        email="p211@test.com",
        hashed_password=hash_password("OldPass1234"),
        is_active=True,
        is_superuser=False,
    )
    db_session.add(user)
    db_session.commit()

    client = _make_client(db_session)
    login = client.post("/api/v1/auth/login", json={"username": "p211user", "password": "OldPass1234"})
    assert login.status_code == 200, login.text
    old_token = login.json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {old_token}"}

    # 弱密码拒绝
    weak = client.post(
        "/api/v1/auth/change-password",
        json={"old_password": "OldPass1234", "new_password": "123"},
        headers=headers,
    )
    assert weak.status_code == 422, weak.text

    # 旧密码错误拒绝
    wrong = client.post(
        "/api/v1/auth/change-password",
        json={"old_password": "WrongOld1234", "new_password": "NewPass5678"},
        headers=headers,
    )
    assert wrong.status_code == 401, wrong.text

    # 正常修改
    ok = client.post(
        "/api/v1/auth/change-password",
        json={"old_password": "OldPass1234", "new_password": "NewPass5678"},
        headers=headers,
    )
    assert ok.status_code == 200, ok.text
    data = ok.json()["data"]
    new_token = data["access_token"]
    assert new_token and new_token != old_token

    # 旧 JWT 立即失效（401）
    me_old = client.get("/api/v1/auth/me", headers=headers)
    assert me_old.status_code == 401, me_old.text

    # 新令牌可用
    me_new = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {new_token}"})
    assert me_new.status_code == 200, me_new.text

    # 旧密码无法登录，新密码可以登录
    old_login = client.post("/api/v1/auth/login", json={"username": "p211user", "password": "OldPass1234"})
    assert old_login.status_code == 401
    new_login = client.post("/api/v1/auth/login", json={"username": "p211user", "password": "NewPass5678"})
    assert new_login.status_code == 200, new_login.text

    # 新密码不能与旧密码相同
    same = client.post(
        "/api/v1/auth/change-password",
        json={"old_password": "NewPass5678", "new_password": "NewPass5678"},
        headers={"Authorization": f"Bearer {new_login.json()['data']['access_token']}"},
    )
    assert same.status_code == 422
