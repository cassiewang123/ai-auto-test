"""Build database tester configuration from encrypted environment records."""

from __future__ import annotations

from typing import Any

from app.core.exceptions import ValidationError
from app.services.db_tester import DatabaseConfig
from app.services.security.secret_crypto import (
    SecretCryptoError,
    decrypt_db_config,
)


def build_database_config(db_config: dict[str, Any] | None) -> DatabaseConfig:
    """Decrypt an environment database config and map it to DatabaseConfig."""
    try:
        decrypted = decrypt_db_config(db_config) or {}
    except (SecretCryptoError, TypeError) as exc:
        raise ValidationError("数据库配置解密失败", detail=str(exc)) from exc

    kwargs: dict[str, Any] = {"db_type": decrypted.get("db_type", "sqlite")}
    for key in ("host", "port", "database", "driver"):
        if decrypted.get(key) is not None:
            kwargs[key] = decrypted[key]
    username = decrypted.get("username") or decrypted.get("user")
    if username is not None:
        kwargs["username"] = username
    if decrypted.get("password") is not None:
        kwargs["password"] = decrypted["password"]
    return DatabaseConfig(**kwargs)
