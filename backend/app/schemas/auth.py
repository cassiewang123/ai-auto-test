"""认证与用户/角色 Schema."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


# ---------------------------------------------------------------------------
# 登录与令牌
# ---------------------------------------------------------------------------
class LoginRequest(BaseModel):
    """登录请求."""

    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class TokenResponse(BaseModel):
    """登录成功返回的 JWT 令牌."""

    access_token: str
    token_type: str = "bearer"
    user: "UserResponse"


class ChangePasswordRequest(BaseModel):
    """普通用户自助修改密码请求."""

    old_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


# ---------------------------------------------------------------------------
# 角色
# ---------------------------------------------------------------------------
class RoleCreate(BaseModel):
    """创建角色."""

    name: str = Field(..., max_length=64)
    description: str | None = Field(default=None, max_length=256)
    permissions: list[str] = Field(default_factory=list)
    is_active: bool = True


class RoleUpdate(BaseModel):
    """更新角色，全部字段可选."""

    name: str | None = Field(default=None, max_length=64)
    description: str | None = Field(default=None, max_length=256)
    permissions: list[str] | None = None
    is_active: bool | None = None


class RoleResponse(BaseModel):
    """角色响应."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: str | None = None
    permissions: list[str] = []
    is_active: bool = True
    created_at: datetime | None = None
    updated_at: datetime | None = None


# ---------------------------------------------------------------------------
# 用户
# ---------------------------------------------------------------------------
MIN_PASSWORD_LENGTH = 8


def validate_password_strength(password: str) -> str:
    """统一密码强度校验：strip 后至少 8 位且不能为纯空白（全环境一致）."""
    raw = password or ""
    stripped = raw.strip()
    if len(stripped) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"密码长度至少为 {MIN_PASSWORD_LENGTH} 位且不能为纯空白")
    return raw


class UserCreate(BaseModel):
    """创建用户（明文密码，含统一密码强度校验）."""

    username: str = Field(..., min_length=1, max_length=64)
    email: str = Field(..., max_length=128)
    password: str = Field(..., min_length=1, max_length=128)
    is_active: bool = True
    is_superuser: bool = False

    @field_validator("password")
    @classmethod
    def _validate_password(cls, value: str) -> str:
        return validate_password_strength(value)


class UserUpdate(BaseModel):
    """更新用户，全部字段可选."""

    username: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=128)
    password: str | None = Field(default=None, max_length=128)
    is_active: bool | None = None
    is_superuser: bool | None = None

    @field_validator("password")
    @classmethod
    def _validate_password(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return validate_password_strength(value)


class UserResponse(BaseModel):
    """用户响应（不含密码）."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    username: str
    email: str
    is_active: bool = True
    is_superuser: bool = False
    roles: list[RoleResponse] = []
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AssignRolesRequest(BaseModel):
    """为用户分配角色（覆盖原有角色）."""

    role_ids: list[str] = []


# 解决 TokenResponse 中 UserResponse 的前向引用
TokenResponse.model_rebuild()
