"""审计日志服务 (SEC-09).

提供 log_audit 写入接口与 sanitize_dict 脱敏工具。
敏感字段（password / secret / token / cookie / api_key / private_key）
在写入审计日志前自动替换为 ****。
"""
from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.models.audit_log import AuditLog
from app.services.security.data_redaction import redact_sensitive_data
from app.services.security.log_sanitizer import sanitize_text

# 需要脱敏的敏感字段名（小写匹配）
SENSITIVE_KEYS = {
    "password",
    "secret",
    "token",
    "cookie",
    "api_key",
    "private_key",
}


def _sanitize_value(value):
    if isinstance(value, dict):
        return sanitize_dict(value)
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, str):
        return sanitize_text(str(redact_sensitive_data(value)))
    return value


def sanitize_dict(d: dict) -> dict:
    """脱敏字典中的敏感字段。

    递归处理嵌套字典与列表，将 key 包含敏感词的字段值替换为 ****。
    """
    if not isinstance(d, dict):
        return d

    result: dict = {}
    for k, v in d.items():
        key_lower = str(k).lower()
        if key_lower in SENSITIVE_KEYS or any(s in key_lower for s in SENSITIVE_KEYS):
            result[k] = "****"
        else:
            result[k] = _sanitize_value(v)
    return result


def log_audit(
    db: Session,
    actor_id: str | None = None,
    actor_name: str | None = None,
    action: str = "",
    resource_type: str = "",
    resource_id: str | None = None,
    project_id: str | None = None,
    before: dict | None = None,
    after: dict | None = None,
    result: str = "success",
    error_message: str | None = None,
    source_ip: str | None = None,
    request_id: str | None = None,
    user_agent: str | None = None,
    commit: bool = True,
) -> AuditLog:
    """写入一条审计日志。

    before / after 与 error_message 在写入前经过脱敏处理，
    确保敏感信息不会出现在审计日志中。
    """
    safe_error = (
        sanitize_text(str(redact_sensitive_data(error_message)))
        if error_message is not None
        else None
    )
    log = AuditLog(
        actor_id=actor_id,
        actor_name=actor_name,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        project_id=project_id,
        request_id=request_id,
        source_ip=source_ip,
        user_agent=user_agent,
        before=json.dumps(sanitize_dict(before), ensure_ascii=False) if before else None,
        after=json.dumps(sanitize_dict(after), ensure_ascii=False) if after else None,
        result=result,
        error_message=safe_error,
    )
    db.add(log)
    if commit:
        db.commit()
    else:
        db.flush()
    return log
