"""数据库测试服务.

支持 Oracle(python-oracledb) / MySQL(PyMySQL) / PostgreSQL(psycopg2) /
SQLite(内置) / MongoDB(pymongo) / 达梦 DM(dmPython)。
- Oracle/MySQL/PG/SQLite/DM 走 SQLAlchemy create_engine
- MongoDB 走 pymongo（延迟导入）
- 写操作通过 execute_isolated 实现事务回滚隔离：begin → 执行 → rollback
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote, quote_plus

from pydantic import BaseModel, field_validator
from sqlalchemy import create_engine, text


def _resolve_platform_sqlite_path() -> Path | None:
    """Resolve the platform SQLite database file when configured."""
    from app.config import get_settings

    settings = get_settings()
    url = (settings.DATABASE_URL or "").strip()
    if not url.lower().startswith("sqlite:///"):
        return None
    raw_path = url[len("sqlite:///") :].split("?", 1)[0]
    if not raw_path or raw_path == ":memory:":
        return None
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        return (settings.BASE_DIR / candidate).resolve()
    return candidate.resolve()


def validate_sqlite_database_path(
    database: str,
    *,
    allow_direct_files: bool = True,
) -> str:
    """Validate SQLite database path against URI tricks, platform DB, and allowlist."""
    raw = (database or "").strip()
    if not raw or raw == ":memory:":
        return raw
    if raw.lower().startswith("file:") or "?" in raw or "\x00" in raw:
        raise ValueError("非法的 SQLite 数据库路径")

    resolved = Path(raw).expanduser().resolve()
    platform_db = _resolve_platform_sqlite_path()
    if platform_db is not None and resolved == platform_db:
        raise ValueError("禁止连接平台自身 SQLite 数据库文件")
    # Also guard relative path resolved against cwd (default sqlite:///./airetest-lite.db)
    from app.config import get_settings

    settings = get_settings()
    url = (settings.DATABASE_URL or "").strip()
    if url.lower().startswith("sqlite:///"):
        rel = url[len("sqlite:///") :].split("?", 1)[0]
        if rel and rel != ":memory:" and resolved == Path(rel).expanduser().resolve():
            raise ValueError("禁止连接平台自身 SQLite 数据库文件")

    if not allow_direct_files and not settings.ALLOW_DIRECT_FILE_PATHS:
        roots = [
            Path(r.strip()).expanduser().resolve()
            for r in settings.ALLOWED_SQLITE_ROOTS.split(",")
            if r.strip()
        ]
        if not roots:
            raise ValueError(
                "禁止通过接口访问服务器本地 SQLite 文件路径（请使用内存库或配置 ALLOWED_SQLITE_ROOTS）"
            )
        if not any(resolved.is_relative_to(root) for root in roots):
            raise ValueError("SQLite 数据库路径不在 ALLOWED_SQLITE_ROOTS 允许范围内")
    return raw


class DatabaseConfig(BaseModel):
    """数据库连接配置."""

    db_type: Literal[
        "oracle", "mysql", "postgresql", "sqlite", "mongodb", "dm"
    ] = "sqlite"
    host: str = "localhost"
    port: int | None = None
    username: str = ""
    password: str = ""
    database: str = ""
    driver: str = ""

    @field_validator("db_type", mode="before")
    @classmethod
    def normalize_db_type(cls, value: Any) -> Any:
        """兼容早期前端保存的 ``postgres`` 写法."""
        return "postgresql" if value == "postgres" else value


class DatabaseTester:
    """数据库测试器：查询、断言、事务隔离."""

    _SUPPORTED_OPERATORS = {"eq", "ne", "gt", "lt", "ge", "le", "contains"}

    # ------------------------------------------------------------------
    # URL 构建
    # ------------------------------------------------------------------
    def build_url(self, config: DatabaseConfig) -> str:
        """根据 db_type 构建连接 URL（纯字符串，不触发驱动导入）."""
        if config.db_type == "sqlite":
            validated = validate_sqlite_database_path(
                config.database, allow_direct_files=True
            )
            if not validated or validated == ":memory:":
                return "sqlite://"
            return f"sqlite:///{validated}"

        if config.db_type == "oracle":
            auth = (
                f"{quote(config.username, safe='')}:"
                f"{quote(config.password, safe='')}@"
            )
            service_name = quote_plus(config.database)
            return (
                f"oracle+oracledb://{auth}{config.host}:{config.port or 1521}/"
                f"?service_name={service_name}"
            )

        auth = (
            f"{quote(config.username, safe='')}:"
            f"{quote(config.password, safe='')}@"
        )
        if config.db_type == "mysql":
            port = config.port or 3306
            return f"mysql+pymysql://{auth}{config.host}:{port}/{config.database}"
        if config.db_type == "postgresql":
            port = config.port or 5432
            return f"postgresql+psycopg2://{auth}{config.host}:{port}/{config.database}"
        if config.db_type == "dm":
            # 达梦一个实例对应一个库，模式名通常与用户名一致，URL 不接受库名路径
            port = config.port or 5236
            return f"dm+dmPython://{auth}{config.host}:{port}"
        if config.db_type == "mongodb":
            port = config.port or 27017
            return f"mongodb://{auth}{config.host}:{port}/{config.database}"

        raise ValueError(f"Unsupported db_type: {config.db_type}")

    # ------------------------------------------------------------------
    # 连接
    # ------------------------------------------------------------------
    def create_connection(self, config: DatabaseConfig):
        """创建连接对象：SQLAlchemy Engine 或 pymongo MongoClient."""
        if config.db_type == "mongodb":
            # 延迟导入 pymongo
            from pymongo import MongoClient

            return MongoClient(self.build_url(config))

        if config.db_type == "dm":
            # 达梦驱动仅在 Windows/Linux 提供 wheel（requirements.txt 已按平台标记），
            # 缺失时给出可执行的明确提示，避免 SQLAlchemy 抛出晦涩的 NoSuchModuleError。
            missing: list[str] = []
            try:
                import dmPython  # noqa: F401
            except Exception:
                missing.append("dmPython")
            try:
                import sqlalchemy_dm  # noqa: F401
            except Exception:
                missing.append("sqlalchemy-dm-dialect")
            if missing:
                import sys

                raise RuntimeError(
                    "DmDriverMissingError: 缺少达梦数据库驱动 "
                    + "、".join(missing)
                    + f"（当前平台 {sys.platform}）。"
                    "达梦驱动仅提供 Windows/Linux wheel：请在 Windows/Linux 后端安装 "
                    "`pip install dmPython sqlalchemy-dm-dialect`；"
                    "macOS 上无法直连达梦，请改用可连接达梦的后端实例或改用其他数据库类型。"
                )

        url = self.build_url(config)
        connect_args: dict[str, Any] = {}
        if config.db_type == "sqlite":
            connect_args = {"check_same_thread": False}
            if not config.database:
                # 内存库需 StaticPool 才能在不同连接间共享数据
                from sqlalchemy.pool import StaticPool

                return create_engine(
                    "sqlite://",
                    connect_args=connect_args,
                    poolclass=StaticPool,
                )
        return create_engine(url, connect_args=connect_args)

    # ------------------------------------------------------------------
    # 查询
    # ------------------------------------------------------------------
    def execute_query(
        self, config: DatabaseConfig, sql: str, params: dict | None = None
    ) -> list[dict]:
        """执行 SELECT，返回 list[dict]."""
        if config.db_type == "mongodb":
            return self._execute_mongodb(config, params)

        engine = self.create_connection(config)
        try:
            with engine.connect() as conn:
                result = conn.execute(text(sql), params or {})
                return [dict(row._mapping) for row in result.fetchall()]
        finally:
            engine.dispose()

    def _execute_mongodb(
        self, config: DatabaseConfig, params: dict | None
    ) -> list[dict]:
        """MongoDB 简单查询：params={"collection": ..., "query": {...}}."""
        from pymongo import MongoClient

        client = MongoClient(self.build_url(config))
        try:
            db = client[config.database]
            params = params or {}
            collection_name = params.get("collection")
            if not collection_name:
                return []
            query = params.get("query", {})
            return list(db[collection_name].find(query))
        finally:
            client.close()

    # ------------------------------------------------------------------
    # 事务回滚隔离
    # ------------------------------------------------------------------
    def execute_isolated(
        self, config: DatabaseConfig, sql: str, params: dict | None = None
    ) -> int:
        """事务回滚隔离：begin → 执行 → rollback，返回受影响行数.

        适用于 INSERT/UPDATE/DELETE 的“试运行”，确保不污染数据库。
        """
        engine = self.create_connection(config)
        conn = None
        trans = None
        try:
            conn = engine.connect()
            trans = conn.begin()
            result = conn.execute(text(sql), params or {})
            rowcount = result.rowcount
            return int(rowcount or 0)
        finally:
            if trans is not None:
                try:
                    trans.rollback()
                except Exception:
                    pass
            if conn is not None:
                conn.close()
            engine.dispose()

    # ------------------------------------------------------------------
    # 断言
    # ------------------------------------------------------------------
    @staticmethod
    def _get_scalar(rows: list[dict]) -> Any:
        """取第一行第一列的标量值."""
        if not rows:
            return None
        first = rows[0]
        return list(first.values())[0]

    def _compare(self, actual: Any, expected: Any, operator: str) -> bool:
        if operator not in self._SUPPORTED_OPERATORS:
            raise ValueError(f"Unknown operator: {operator}")
        if operator == "eq":
            return bool(actual == expected)
        if operator == "ne":
            return bool(actual != expected)
        if operator == "gt":
            return bool(actual > expected)
        if operator == "lt":
            return bool(actual < expected)
        if operator == "ge":
            return bool(actual >= expected)
        if operator == "le":
            return bool(actual <= expected)
        if operator == "contains":
            return bool(expected in actual)
        return False  # 理论不可达

    def assert_query(
        self,
        config: DatabaseConfig,
        sql: str,
        expected: Any,
        operator: str = "eq",
    ) -> bool:
        """执行 SQL 并与期望值比对，返回是否通过."""
        rows = self.execute_query(config, sql)
        actual = self._get_scalar(rows)
        return self._compare(actual, expected, operator)
