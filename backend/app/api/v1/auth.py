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
from app.schemas.auth import (
    ChangePasswordRequest,
    LoginRequest,
    TokenResponse,
    UserCreate,
    UserResponse,
)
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


@router.post("/change-password", response_model=DataResponse[dict])
def change_password(
    payload: ChangePasswordRequest,
    token: str | None = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """当前登录用户自助修改密码.

    - 校验旧密码是否正确
    - 新密码至少 8 位且不能为纯空白，且不得与旧密码相同
    - 更新密码哈希（pwd_fp 随之变化，旧 JWT 立即失效）
    - 同时吊销当前会话令牌并返回新令牌，避免当前会话被踢出
    """
    from app.core.security import verify_password

    if not verify_password(payload.old_password, current_user.hashed_password):
        raise AuthenticationError("旧密码不正确")
    new_password = payload.new_password or ""
    if len(new_password.strip()) < 8 or not new_password.strip():
        raise ValidationError("新密码至少需要 8 位且不能为纯空白")
    if new_password == payload.old_password:
        raise ValidationError("新密码不能与旧密码相同")

    current_user.hashed_password = hash_password(new_password)
    db.add(current_user)
    db.commit()
    db.refresh(current_user)

    # 吊销当前旧令牌，并签发携带新 pwd_fp 的新令牌
    if token:
        revoke_access_token(token)
    new_token = create_user_token(current_user)
    return DataResponse[dict](
        data={
            "message": "密码修改成功，请使用新密码重新登录或继续使用新令牌",
            "access_token": new_token,
            "token_type": "bearer",
            "user": build_user_response(current_user, db).model_dump(),
        }
    )


@router.post("/logout", response_model=DataResponse[dict])
def logout(
    token: str | None = Depends(oauth2_scheme),
    _current_user: User = Depends(get_current_user),
):
    """注销当前访问令牌，将其 jti 加入吊销列表。"""
    revoked = revoke_access_token(token) if token else False
    return DataResponse[dict](data={"revoked": revoked})


@router.get("/registration-config", response_model=DataResponse[dict])
def get_registration_config():
    """公开只读：当前是否允许公开注册（首个管理员引导注册始终允许，不受此限制）."""
    settings = get_settings()
    return DataResponse[dict](
        data={"public_registration_enabled": settings.public_registration_enabled}
    )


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
    # 密码强度已在 UserCreate Schema 层统一校验（strip 后 >= 8 位，全环境一致）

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
