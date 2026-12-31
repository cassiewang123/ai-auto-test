"""数据库连接自检：在保存环境前验证连通性与最低权限.

环境里的连接信息一旦保存错（端口、库名、密码），失败会推迟到「造数」或
「数据库断言」时才暴露，且错误信息往往只是一句 ReadTimeout。这里提供一个
即刻可用的探测：真实建立连接、读一条数据、返回耗时与数据库版本。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from app.services.db_tester import DatabaseConfig, DatabaseTester

# 连接阶段的超时（秒）。达梦/Oracle 握手较慢，给到 10 秒。
CONNECT_TIMEOUT_SECONDS = 10
# 版本探测超时（秒）。
PROBE_TIMEOUT_SECONDS = 5


@dataclass
class ConnectionProbeResult:
    """Result of a database connectivity probe."""

    ok: bool
    db_type: str
    host: str = ""
    database: str = ""
    elapsed_ms: int = 0
    version: str | None = None
    object_count: int | None = None
    error_code: str | None = None
    error_message: str | None = None
    hints: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "db_type": self.db_type,
            "host": self.host,
            "database": self.database,
            "elapsed_ms": self.elapsed_ms,
            "version": self.version,
            "object_count": self.object_count,
            "error_code": self.error_code,
            "error_message": self.error_message,
            "hints": self.hints,
        }


def _classify_error(exc: Exception) -> tuple[str, str, list[str]]:
    """Map a driver exception to a code, readable message and next steps."""
    name = type(exc).__name__
    text = str(exc) or name
    lowered = text.lower()

    # 达梦驱动把错误放在 [CODE:-xxxx] 里，需先按错误码归类
    dm_code = _dm_error_code(text)
    if dm_code == -2501:
        return (
            "auth_failed",
            "认证失败：用户名或密码错误",
            [
                "确认用户名与密码（达梦区分大小写）",
                "确认该用户存在且允许登录",
            ],
        )
    if dm_code == -70028:
        return (
            "connection_refused",
            "无法建立到数据库的连接（socket 创建失败）",
            [
                "确认主机地址与端口正确且服务已启动",
                "确认本机与该地址网络互通、防火墙放行",
            ],
        )
    if dm_code == -70019:
        return (
            "service_unavailable",
            "数据库服务未就绪或正在启动",
            ["稍后重试；确认实例已完全启动"],
        )

    if isinstance(exc, (TimeoutError,)) or "timeout" in lowered or "超时" in text:
        return (
            "connect_timeout",
            "连接超时：目标主机没有在限定时间内响应",
            [
                "确认主机地址和端口填写正确，且当前网络可达",
                "确认数据库允许来自本机的连接（监听地址/防火墙）",
                "内网地址需要在环境里开启「允许访问内网地址」",
            ],
        )
    if (
        "密码" in text
        or "用户名" in text
        or "password" in lowered
        or "authentication" in lowered
        or "登录" in text
        or "凭据" in text
    ):
        return (
            "auth_failed",
            "认证失败：用户名或密码不正确",
            [
                "确认用户名与密码（达梦通常区分大小写）",
                "确认该用户已被授予登录权限",
            ],
        )
    if "unknown database" in lowered or "不存在" in text or "does not exist" in lowered:
        return (
            "database_not_found",
            "数据库或实例不存在",
            [
                "确认数据库名填写正确",
                "达梦一个实例通常只有一个库，库名可留空或与用户名一致",
            ],
        )
    if "name or service not known" in lowered or "getaddrinfo" in lowered or "无法解析" in text:
        return (
            "host_unreachable",
            "无法解析或连接主机地址",
            [
                "确认主机地址没有拼写错误",
                "确认本机 DNS/VPN 可以解析该地址",
            ],
        )
    if (
        "refused" in lowered
        or "拒绝" in text
        or "socket" in lowered
        or "网络" in text
    ):
        return (
            "connection_refused",
            "无法连接到数据库：服务未启动或端口/网络不通",
            [
                "确认数据库服务已启动",
                "确认端口号（MySQL 3306 / 达梦 5236 / PostgreSQL 5432）",
                "确认本机与该地址网络互通",
            ],
        )
    if (
        "dmdrivermissingerror" in lowered
        or "dmPython".lower() in lowered
        or "driver" in lowered
        or "module" in lowered
        or "no module named" in lowered
    ):
        hints = ["确认已安装后端依赖（requirements.txt 中的驱动包）"]
        if "dm" in text.lower() or "达梦" in text:
            hints = [
                "达梦驱动（dmPython / sqlalchemy-dm-dialect）仅提供 Windows/Linux wheel",
                "请在 Windows/Linux 后端安装 pip install dmPython sqlalchemy-dm-dialect",
                "macOS 上无法直连达梦，请改用可连接达梦的后端实例或改用其他数据库类型",
            ]
            return ("driver_missing", "缺少达梦数据库驱动（dmPython / sqlalchemy-dm-dialect）", hints)
        return (
            "driver_missing",
            "缺少数据库驱动",
            hints,
        )
    return ("connect_failed", text[:500], ["检查连接参数后重试"])


def _dm_error_code(text: str) -> int | None:
    """Extract the Dameng driver error code from an exception message."""
    import re

    match = re.search(r"\[CODE:(-?\d+)\]", text)
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def _probe_sql(db_type: str) -> tuple[str, str]:
    """Return (version SQL, object count SQL) for a database type."""
    if db_type == "oracle":
        return (
            "SELECT banner FROM v$version WHERE ROWNUM = 1",
            "SELECT COUNT(*) AS c FROM user_tables",
        )
    if db_type == "mysql":
        return ("SELECT VERSION() AS v", "SELECT COUNT(*) AS c FROM information_schema.tables WHERE table_schema = DATABASE()")
    if db_type == "postgresql":
        return ("SELECT version() AS v", "SELECT COUNT(*) AS c FROM information_schema.tables WHERE table_schema = 'public'")
    if db_type == "dm":
        return (
            "SELECT banner AS v FROM v$version WHERE ROWNUM = 1",
            "SELECT COUNT(*) AS c FROM user_tables",
        )
    return ("SELECT sqlite_version() AS v", "SELECT COUNT(*) AS c FROM sqlite_master WHERE type = 'table'")


def probe_database_connection(config: DatabaseConfig) -> ConnectionProbeResult:
    """Open a real connection, read the version and count objects."""
    result = ConnectionProbeResult(
        ok=False,
        db_type=config.db_type,
        host=config.host or "",
        database=config.database or "",
    )
    tester = DatabaseTester()
    started = time.perf_counter()

    if config.db_type == "mongodb":
        client = None
        try:
            from pymongo import MongoClient

            client = MongoClient(
                tester.build_url(config),
                serverSelectionTimeoutMS=CONNECT_TIMEOUT_SECONDS * 1000,
            )
            database = client[config.database or "admin"]
            version = client.server_info().get("version")
            result.version = f"MongoDB {version}" if version else "MongoDB"
            result.object_count = len(database.list_collection_names())
            result.elapsed_ms = int((time.perf_counter() - started) * 1000)
            result.ok = True
            return result
        except Exception as exc:  # noqa: BLE001 - surfaced as probe result
            code, user_message, hints = _classify_error(exc)
            result.error_code = code
            result.error_message = user_message
            result.hints = hints
            result.elapsed_ms = int((time.perf_counter() - started) * 1000)
            return result
        finally:
            if client is not None:
                client.close()

    engine = None
    try:
        engine = tester.create_connection(config)
        version_sql, count_sql = _probe_sql(config.db_type)
        with engine.connect() as connection:
            if config.db_type == "postgresql":
                try:
                    connection.execute(
                        _text(f"SET LOCAL statement_timeout = {int(CONNECT_TIMEOUT_SECONDS * 1000)}")
                    )
                except Exception:  # noqa: BLE001
                    pass
            elif config.db_type == "mysql":
                try:
                    connection.execute(
                        _text(f"SET SESSION max_execution_time = {int(CONNECT_TIMEOUT_SECONDS * 1000)}")
                    )
                except Exception:  # noqa: BLE001
                    pass
            try:
                row = connection.execute(_text(version_sql)).first()
                if row is not None:
                    result.version = str(row[0])[:200]
            except Exception:  # noqa: BLE001 - version is optional
                result.version = None
            try:
                row = connection.execute(_text(count_sql)).first()
                if row is not None:
                    result.object_count = int(row[0])
            except Exception:  # noqa: BLE001 - object count is optional
                result.object_count = None
        result.elapsed_ms = int((time.perf_counter() - started) * 1000)
        result.ok = True
        return result
    except Exception as exc:  # noqa: BLE001 - surfaced as probe result
        code, user_message, hints = _classify_error(exc)
        result.error_code = code
        result.error_message = user_message
        result.hints = hints
        result.elapsed_ms = int((time.perf_counter() - started) * 1000)
        return result
    finally:
        if engine is not None:
            engine.dispose()


def _text(sql: str):
    from sqlalchemy import text

    return text(sql)
