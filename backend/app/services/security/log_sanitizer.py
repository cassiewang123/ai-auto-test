"""日志脱敏过滤器 (SEC-09).

作为 logging.Filter 挂载到 root/业务/uvicorn logger 及其全部 Handler，
在日志输出前自动将 password / token / secret / Authorization Bearer|Basic /
Cookie / Set-Cookie / X-API-Key / air_... 等敏感信息（含异常堆栈）替换为 ****。
"""
from __future__ import annotations

import logging
import re

# 敏感模式：(正则, 替换模板)
SENSITIVE_PATTERNS: list[tuple[re.Pattern, str]] = [
    (
        re.compile(r'(password|passwd|pwd)["\']?\s*[:=]\s*["\']?[^"\',\s]+', re.I),
        r"\1=****",
    ),
    (
        re.compile(
            r'(token|api_key|apikey|access_token|refresh_token|epToken|cmToken)["\']?\s*[:=]\s*["\']?[^"\',\s]+',
            re.I,
        ),
        r"\1=****",
    ),
    (
        re.compile(r'(secret|client_secret)["\']?\s*[:=]\s*["\']?[^"\',\s]+', re.I),
        r"\1=****",
    ),
    (
        re.compile(r"(Authorization\s*[:=]\s*)(Bearer|Basic)\s+[^\s,;\"']+", re.I),
        r"\1\2 ****",
    ),
    (
        re.compile(r"(X-API-Key|Cookie|Set-Cookie)\s*[:=]\s*[^\r\n]+", re.I),
        r"\1: ****",
    ),
    (
        re.compile(r"\bair_[A-Za-z0-9_-]{8,}\b"),
        "air_****",
    ),
]


def sanitize_text(text: str) -> str:
    """对任意日志文本或异常堆栈执行敏感信息脱敏。"""
    sanitized = text
    for pattern, replacement in SENSITIVE_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


class SanitizingFilter(logging.Filter):
    """日志脱敏过滤器：拦截日志记录，替换消息与异常堆栈中的敏感信息。"""

    def filter(self, record: logging.LogRecord) -> bool:
        if (
            record.name == "uvicorn.access"
            and isinstance(record.args, tuple)
            and len(record.args) == 5
        ) or (hasattr(record, "color_message") and isinstance(record.args, tuple)):
            # Preserve uvicorn AccessFormatter 5-tuple / ColourizedFormatter args
            # while still sanitizing every string argument and message template.
            record.args = tuple(
                sanitize_text(arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
            if isinstance(record.msg, str):
                record.msg = sanitize_text(record.msg)
            if isinstance(getattr(record, "color_message", None), str):
                record.color_message = sanitize_text(record.color_message)
        elif record.args:
            msg = str(record.getMessage())
            record.msg = sanitize_text(msg)
            record.args = ()
        else:
            record.msg = sanitize_text(str(record.msg))

        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = sanitize_text(record.exc_text)
            record.exc_info = None

        if isinstance(record.stack_info, str) and record.stack_info:
            record.stack_info = sanitize_text(record.stack_info)

        return True


def _attach_filter(target: logging.Filterer) -> None:
    if not any(isinstance(f, SanitizingFilter) for f in target.filters):
        target.addFilter(SanitizingFilter())


def install_log_sanitization(
    logger_names: tuple[str, ...] = (
        "",
        "app",
        "uvicorn",
        "uvicorn.error",
        "uvicorn.access",
        "fastapi",
    ),
) -> None:
    """将 SanitizingFilter 挂载到指定 logger 及其全部 handler，覆盖子 logger 与堆栈。"""
    for name in logger_names:
        target_logger = logging.getLogger(name)
        _attach_filter(target_logger)
        for handler in target_logger.handlers:
            _attach_filter(handler)

    for obj in list(logging.root.manager.loggerDict.values()):
        if isinstance(obj, logging.Logger):
            for handler in obj.handlers:
                _attach_filter(handler)
