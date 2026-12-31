"""应用配置管理，基于 Pydantic Settings."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET_ENCRYPTION_KEY = "B05PSgXbYda2gKpXbQ_2YvL5P4MzlSlRV03Kpd64NqU="
DEV_JWT_SECRET_KEY = "dev-secret-change-in-production"
UNSAFE_JWT_SECRET_KEYS = frozenset(
    {
        DEV_JWT_SECRET_KEY,
        "change-this-to-a-random-secret-key",
        "changeme",
        "secret",
        "secret-key",
        "your-secret-key",
    }
)


class Settings(BaseSettings):
    """全局配置，从环境变量与 .env 文件加载."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # 应用
    APP_NAME: str = "AI Test Platform"
    API_V1_PREFIX: str = "/api/v1"
    DEBUG: bool = True
    ENVIRONMENT: str = "development"  # development | staging | production

    # CORS — 逗号分隔的允许源列表（生产环境必须显式配置，禁止 *）
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"

    # 默认轻量单机使用 SQLite；Oracle 完整模式通过 .env.oracle 显式覆盖。
    DATABASE_URL: str = "sqlite:///./airetest-lite.db"
    DATABASE_ECHO: bool = False
    DATABASE_POOL_SIZE: int = 10
    DATABASE_MAX_OVERFLOW: int = 20
    DATABASE_POOL_RECYCLE_SECONDS: int = 1800
    SQLITE_BUSY_TIMEOUT_MS: int = 5000
    SQLITE_JOURNAL_MODE: Literal["delete", "wal"] = "wal"
    SQLITE_SYNCHRONOUS: Literal["off", "normal", "full", "extra"] = "normal"
    # 仅本地临时环境允许 create_all；正式环境必须使用 Alembic。
    AUTO_CREATE_SCHEMA: bool = False

    # Redis 仅用于可选的 Oracle/Celery 完整模式。
    REDIS_URL: str = "redis://localhost:6379/0"

    # 异步任务中心
    # auto: Celery 可用时投递 Celery，否则使用 TASK_FALLBACK_MODE
    # celery: 强制投递 Celery；local/eager: 本地后台/当前调用内执行
    TASK_DISPATCH_MODE: Literal["auto", "celery", "local", "eager"] = "local"
    TASK_FALLBACK_MODE: Literal["disabled", "local", "eager"] = "disabled"
    TASK_EAGER_IN_TESTS: bool = True
    CELERY_BROKER_URL: str = ""
    CELERY_RESULT_BACKEND: str = ""
    CELERY_API_QUEUE: str = "airetest.api"
    CELERY_UI_QUEUE: str = "airetest.ui"
    CELERY_PERFORMANCE_QUEUE: str = "airetest.performance"
    CELERY_TASK_ACKS_LATE: bool = True
    CELERY_WORKER_PREFETCH_MULTIPLIER: int = 1
    CELERY_TERMINATE_SIGNAL: str = "SIGTERM"
    CELERY_TASK_TRACK_STARTED: bool = True
    CELERY_TASK_SEND_SENT_EVENT: bool = True
    CELERY_WORKER_SEND_TASK_EVENTS: bool = True
    CELERY_WORKER_MAX_TASKS_PER_CHILD: int = 1000
    CELERY_WORKER_MAX_MEMORY_PER_CHILD: int = 0
    CELERY_RESULT_EXPIRES_SECONDS: int = 86400
    CELERY_BROKER_CONNECTION_RETRY_ON_STARTUP: bool = True

    # JWT & 注册安全
    SECRET_KEY: str = DEV_JWT_SECRET_KEY
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24
    ALLOW_PUBLIC_REGISTRATION: bool | None = None
    LOGIN_RATE_LIMIT_ENABLED: bool = True
    LOGIN_MAX_FAILED_ATTEMPTS: int = 5
    LOGIN_FAILURE_WINDOW_SECONDS: int = 300
    LOGIN_LOCKOUT_SECONDS: int = 60
    LOGIN_IP_MAX_FAILED_ATTEMPTS: int = 15
    LOGIN_IP_WINDOW_SECONDS: int = 60

    @property
    def public_registration_enabled(self) -> bool:
        if self.ALLOW_PUBLIC_REGISTRATION is not None:
            return self.ALLOW_PUBLIC_REGISTRATION
        return self.ENVIRONMENT.strip().lower() in {
            "development",
            "dev",
            "test",
            "testing",
        }

    # 敏感字段认证加密。生产环境必须显式覆盖开发密钥。
    SECRET_ENCRYPTION_KEY: str = DEV_SECRET_ENCRYPTION_KEY
    SECRET_ENCRYPTION_KEY_VERSION: str = "v1"
    # 密钥轮换时保留的历史解密密钥（逗号分隔 "v1:<b64>,v2:<b64>" 或 JSON 对象）
    SECRET_ENCRYPTION_LEGACY_KEYS: str = ""

    # LLM（可选）
    # 总闸：默认关闭外部 LLM 调用；即使误填 OPENAI_API_KEY 也不会外发数据。
    LLM_EXTERNAL_ENABLED: bool = False
    OPENAI_API_KEY: str = ""
    LLM_MODEL: str = "gpt-4"  # 未启用外部 LLM 时的占位模型名
    LLM_BASE_URL: str = ""
    # 生成用例时偏向稳定输出，温度取低值；需要多样性时可调高
    LLM_TEMPERATURE: float = 0.2
    # 单次补全的输出上限；生成大批用例时可调大（<=0 表示不传该参数）
    LLM_MAX_TOKENS: int = 8000

    # InfluxDB（可选）
    INFLUXDB_URL: str = ""
    INFLUXDB_TOKEN: str = ""
    INFLUXDB_ORG: str = ""
    INFLUXDB_BUCKET: str = "metrics"

    # SSRF 防护
    URL_ALLOW_PRIVATE: bool = True  # 默认允许内网/本机地址；生产环境强制关闭
    URL_ALLOWED_DOMAINS: str = ""  # 逗号分隔的域名白名单
    URL_BLOCKED_DOMAINS: str = ""  # 逗号分隔的域名黑名单
    # 出站响应体大小上限（字节），默认 10MB
    URL_MAX_RESPONSE_SIZE: int = 10 * 1024 * 1024

    # 执行安全
    # SSH 控制台启用开关：默认关闭，需在 .env 显式开启并重启后端才生效。
    SSH_CONSOLE_ENABLED: bool = False
    ALLOW_SYNC_EXECUTION: bool = True  # 生产环境应设为 False
    SCRIPT_EXECUTION_TIMEOUT: int = 30  # 脚本执行超时（秒）
    # 批量执行的并发线程数（受限于被调用方的承载能力，默认保守值）
    BATCH_EXECUTE_MAX_WORKERS: int = 8
    # 批量执行中单条请求的超时（秒），比默认 30s 更宽松，避免慢接口直接失败
    BATCH_EXECUTE_REQUEST_TIMEOUT: float = 60.0
    # UI 测试单步失败收敛：单个元素等待/操作的总预算（毫秒），避免多重策略超时累加
    UI_STEP_TIMEOUT_MS: int = 3000
    # 定时任务后台调度循环
    SCHEDULER_ENABLED: bool = True
    SCHEDULER_POLL_INTERVAL_SECONDS: float = 1.0
    # cron 表达式按此时区解释（库内时间戳仍为 UTC）；IANA 名称或 UTC
    SCHEDULER_TIMEZONE: str = "Asia/Shanghai"

    # 文件产物
    ARTIFACT_ROOT: Path = Path(".uploads")
    ALLOW_DIRECT_FILE_PATHS: bool = False
    ALLOWED_SQLITE_ROOTS: str = ""
    AUTO_TEST_ALLOWED_SOURCE_ROOTS: str = ""

    # 项目根目录
    BASE_DIR: Path = Path(__file__).resolve().parent.parent

    @model_validator(mode="after")
    def validate_production_settings(self) -> Settings:
        """Reject unsafe execution and secret settings outside development/test."""
        env_mode = self.ENVIRONMENT.strip().lower()
        if env_mode in {"development", "dev", "test", "testing"}:
            return self

        errors: list[str] = []
        if (
            not self.SECRET_KEY
            or self.SECRET_KEY.strip() in UNSAFE_JWT_SECRET_KEYS
            or len(self.SECRET_KEY.encode("utf-8")) < 32
        ):
            errors.append(
                "Production requires an explicit SECRET_KEY of at least 32 bytes"
            )

        from app.services.security.secret_crypto import (
            SecretConfigurationError,
            SecretCrypto,
        )

        if self.DEBUG:
            errors.append("Production requires DEBUG=false")
        if self.URL_ALLOW_PRIVATE:
            errors.append("Production requires URL_ALLOW_PRIVATE=false")

        cors_origins = [
            origin.strip()
            for origin in self.CORS_ORIGINS.split(",")
            if origin.strip()
        ]
        if not cors_origins or "*" in cors_origins:
            errors.append(
                "Production requires an explicit non-wildcard CORS_ORIGINS"
            )

        if self.DATABASE_URL.startswith("sqlite"):
            errors.append("Production requires a non-SQLite DATABASE_URL")

        if (
            not self.SECRET_ENCRYPTION_KEY
            or self.SECRET_ENCRYPTION_KEY == DEV_SECRET_ENCRYPTION_KEY
        ):
            errors.append(
                "Production requires an explicit SECRET_ENCRYPTION_KEY"
            )
        else:
            try:
                SecretCrypto(
                    self.SECRET_ENCRYPTION_KEY,
                    self.SECRET_ENCRYPTION_KEY_VERSION,
                )
            except SecretConfigurationError as exc:
                errors.append(str(exc))

        if self.ALLOW_SYNC_EXECUTION:
            errors.append(
                "Production requires ALLOW_SYNC_EXECUTION=false"
            )
        if self.TASK_DISPATCH_MODE in {"local", "eager"}:
            errors.append(
                "Production TASK_DISPATCH_MODE must be 'auto' or 'celery'"
            )
        if self.TASK_FALLBACK_MODE != "disabled":
            errors.append(
                "Production requires TASK_FALLBACK_MODE=disabled"
            )
        if self.TASK_EAGER_IN_TESTS:
            errors.append(
                "Production requires TASK_EAGER_IN_TESTS=false"
            )
        if self.TASK_DISPATCH_MODE in {"auto", "celery"}:
            if not self.CELERY_BROKER_URL:
                errors.append(
                    "Production Celery mode requires CELERY_BROKER_URL"
                )
            if not self.CELERY_RESULT_BACKEND:
                errors.append(
                    "Production Celery mode requires CELERY_RESULT_BACKEND"
                )

        if errors:
            raise ValueError(
                "Invalid production configuration: " + "; ".join(errors)
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """返回单例 Settings."""
    return Settings()
