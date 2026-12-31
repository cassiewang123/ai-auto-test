"""认证与安全：JWT 令牌与密码哈希."""
from __future__ import annotations

import hashlib
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.config import get_settings

settings = get_settings()

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

ALGORITHM = "HS256"

# 进程内 JWT 吊销表：jti -> 过期时间戳（UNIX 秒）；写入时按过期时间自动清理
_revoked_lock = threading.Lock()
_REVOKED_JTIS: dict[str, float] = {}


def password_fingerprint(hashed_password: str | None) -> str:
    """生成密码哈希短指纹，用于改密/重置密码后立即失效旧 JWT."""
    if not hashed_password:
        return ""
    return hashlib.sha256(hashed_password.encode("utf-8")).hexdigest()[:16]


def _prune_revoked_locked(now: float) -> None:
    expired = [jti for jti, exp in _REVOKED_JTIS.items() if exp <= now]
    for jti in expired:
        _REVOKED_JTIS.pop(jti, None)


def revoke_access_token(token: str) -> bool:
    """将指定 JWT 的 jti 加入吊销表（返回是否成功解析并吊销）."""
    try:
        payload = decode_access_token(token)
    except ValueError:
        return False
    jti = payload.get("jti")
    if not jti:
        return False
    exp = float(payload.get("exp") or (time.time() + 86400))
    now = time.time()
    with _revoked_lock:
        _prune_revoked_locked(now)
        _REVOKED_JTIS[str(jti)] = exp
    return True


def is_token_revoked(jti: str | None) -> bool:
    """检查 jti 是否已被吊销."""
    if not jti:
        return False
    now = time.time()
    with _revoked_lock:
        exp = _REVOKED_JTIS.get(str(jti))
        if exp is None:
            return False
        if exp <= now:
            _REVOKED_JTIS.pop(str(jti), None)
            return False
        return True


def hash_password(password: str) -> str:
    """对明文密码做哈希."""
    return pwd_context.hash(password)


def verify_password(plain: str, hashed: str) -> bool:
    """校验明文密码与哈希是否匹配."""
    return pwd_context.verify(plain, hashed)


def create_access_token(
    subject: str | dict[str, Any],
    expires_delta: timedelta | None = None,
    *,
    password_hash: str | None = None,
) -> str:
    """生成 JWT 访问令牌（含 jti 及可选的密码指纹 pwd_fp）."""
    expire = datetime.now(timezone.utc) + (
        expires_delta
        or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    payload: dict[str, Any] = {
        "exp": expire,
        "jti": str(uuid.uuid4()),
    }
    if isinstance(subject, str):
        payload["sub"] = subject
    else:
        payload.update(subject)
    if password_hash is not None:
        payload["pwd_fp"] = password_fingerprint(password_hash)
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    """解码并验证 JWT 令牌，返回 payload."""
    try:
        payload = jwt.decode(
            token, settings.SECRET_KEY, algorithms=[ALGORITHM]
        )
        return payload
    except JWTError as exc:
        raise ValueError(f"无效的令牌: {exc}") from exc
