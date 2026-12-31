"""认证 API：登录、注册、获取当前用户."""
from __future__ import annotations

import threading

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import AuthenticationError, ForbiddenError, ValidationError
from app.core.security import hash_password, revoke_access_token
from app.database import get_db
from app.models.user import User
from app.schemas.auth import LoginRequest, TokenResponse, UserCreate, UserResponse
from app.schemas.common import DataResponse
from app.services.auth_service import (
    authenticate_user,
    build_user_response,
    create_user_token,
    get_current_user,
    is_first_user,
    oauth2_scheme,
)
from app.services.security.login_rate_limiter import (
    extract_client_ip,
    login_rate_limiter,
)

router = APIRouter()
_register_lock = threading.Lock()


@router.post("/login", response_model=DataResponse[TokenResponse])
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """用户名 + 密码登录，返回 JWT 令牌."""
    client_ip = extract_client_ip(request)
    login_rate_limiter.check_allowed(client_ip, payload.username)
    try:
        user = authenticate_user(db, payload.username, payload.password)
    except AuthenticationError:
        login_rate_limiter.record_failure(client_ip, payload.username)
        raise
    login_rate_limiter.record_success(client_ip, payload.username)
    token = create_user_token(user)
    return DataResponse[TokenResponse](
        data=TokenResponse(
            access_token=token,
            token_type="bearer",
            user=build_user_response(user, db),
        )
    )


@router.post("/logout", response_model=DataResponse[dict])
def logout(
    token: str | None = Depends(oauth2_scheme),
    _current_user: User = Depends(get_current_user),
):
    """注销当前访问令牌，将其 jti 加入吊销列表。"""
    revoked = revoke_access_token(token) if token else False
    return DataResponse[dict](data={"revoked": revoked})


@router.get("/me", response_model=DataResponse[UserResponse])
def get_me(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """获取当前登录用户信息."""
    return DataResponse[UserResponse](data=build_user_response(current_user, db))


@router.post("/register", response_model=DataResponse[UserResponse])
def register(payload: UserCreate, db: Session = Depends(get_db)):
    """注册新用户；首个用户自动成为超级管理员。"""
    settings = get_settings()
    env_mode = settings.ENVIRONMENT.strip().lower()
    if env_mode not in {"development", "dev", "test", "testing"} and len(payload.password) < 8:
        raise ValidationError("密码长度至少为 8 位")

    with _register_lock:
        exists = db.execute(
            select(User).where(
                (User.username == payload.username)
                | (User.email == payload.email)
            )
        ).scalar_one_or_none()
        if exists:
            raise ValidationError("用户名或邮箱已存在")

        first = is_first_user(db)
        if not first and not settings.public_registration_enabled:
            raise ForbiddenError("当前环境已关闭公开注册")

        user = User(
            username=payload.username,
            email=payload.email,
            hashed_password=hash_password(payload.password),
            is_active=payload.is_active,
            # 注册接口不允许显式指定超级管理员，仅首个用户自动获得
            is_superuser=first,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
    return DataResponse[UserResponse](data=build_user_response(user, db))
