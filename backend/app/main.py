"""FastAPI 应用入口.

SEC-01 改造要点：
1. CORS 从 allow_origins=["*"] 改为可配置的显式源列表。
2. 所有业务路由统一注入 Depends(get_current_user) 鉴权依赖，
   仅 /auth（登录/注册）、/health 和 /ci/trigger（CI Token 独立鉴权）保持公开。
3. 生产环境（ENVIRONMENT != development）路由加载失败立即 sys.exit(1)，
   不再静默跳过。
"""
from __future__ import annotations

import importlib
import logging
import sys
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.config import get_settings
from app.core.exceptions import AppException
from app.services.auth_service import get_current_user
from app.services.security.log_sanitizer import install_log_sanitization

settings = get_settings()
logger = logging.getLogger(__name__)

# 需要统一 JWT 鉴权的业务路由模块（排除 auth 和 ci_cd）
# auth: login/register 需公开，/me 已自带 Depends(get_current_user)
# ci_cd: /trigger 使用 CI Token 独立鉴权，webhook 管理端点在文件内单独添加 JWT
# jobs: HTTP 端点在各自函数内已自带 Depends(get_current_user)；WebSocket
#       端点（/{id}/stream）不能使用 Depends（浏览器握手无法设置 Authorization
#       头），改为在端点内从查询参数 ?token= 手动验证 JWT，故不注入路由级依赖。
_PUBLIC_ROUTERS = {"app.api.v1.auth", "app.api.v1.ci_cd", "app.api.v1.jobs"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期：初始化本地数据库并恢复被中断的本地模式任务."""
    # tempfile 的目录若被宿主清理（会话 TEMP），openpyxl 导出 xlsx 会 500；
    # 启动时先兜底到项目内 .runtime/temp，保证导出等临时文件操作可用。
    try:
        from app.core.tempdir import ensure_usable_tempdir

        ensure_usable_tempdir()
    except Exception:
        logger.exception("临时目录兜底检查失败")
    if settings.AUTO_CREATE_SCHEMA:
        from app.database import init_db

        init_db()
    if settings.TASK_DISPATCH_MODE == "local":
        try:
            from app.services.execution.job_service import recover_interrupted_local_jobs

            stats = recover_interrupted_local_jobs()
            if stats.get("recovered"):
                logger.info(
                    "启动时恢复本地模式中断任务: %s",
                    stats,
                )
        except Exception:
            logger.exception("启动时恢复本地模式中断任务失败")
    try:
        import os as _os

        from app.services.auto_test_service import recover_interrupted_auto_test_runs

        # 只有服务进程（backend/run_server.py 启动）才接管遗留任务。
        # 测试进程同样会执行 lifespan，若无条件恢复，会把并行的真实任务
        # 误判成「服务重启中断」。
        server_process = _os.environ.get("AIRETEST_SERVER_PROCESS") == "1"
        recovered = (
            recover_interrupted_auto_test_runs() if server_process else 0
        )
        if recovered:
            logger.info("启动时标记中断的自动造数任务: %s", recovered)
    except Exception:
        logger.exception("恢复自动造数任务状态失败")
    scheduler_started = False
    try:
        import os as _os

        from app.services.scheduler_service import (
            start_scheduler_loop,
            stop_scheduler_loop,
        )

        if (
            settings.SCHEDULER_ENABLED
            and _os.environ.get("AIRETEST_SERVER_PROCESS") == "1"
        ):
            start_scheduler_loop(settings.SCHEDULER_POLL_INTERVAL_SECONDS)
            scheduler_started = True
    except Exception:
        logger.exception("启动定时任务调度器失败")
    try:
        yield
    finally:
        if scheduler_started:
            try:
                from app.services.scheduler_service import stop_scheduler_loop

                await stop_scheduler_loop()
            except Exception:
                logger.exception("停止定时任务调度器失败")


def create_app() -> FastAPI:
    """创建并配置 FastAPI 应用实例."""
    # 轻量单机启动提示：保留 DEBUG / 同步执行的可用性，但明确风险边界。
    logger.info(
        "仅监听 127.0.0.1、DEBUG 开启，禁止端口转发 / 公网暴露"
    )
    logger.info(
        "允许 API 进程内同步执行脚本，仅限本机可信输入"
    )
    logger.info(
        "任何本机登录账号均可调用 SSH 控制台，凭据勿共享"
    )
    is_dev_or_test = settings.DEBUG or settings.ENVIRONMENT.strip().lower() in {
        "development",
        "dev",
        "test",
        "testing",
    }
    app = FastAPI(
        title=settings.APP_NAME,
        version="0.1.0",
        lifespan=lifespan,
        openapi_url=f"{settings.API_V1_PREFIX}/openapi.json" if is_dev_or_test else None,
        docs_url="/docs" if is_dev_or_test else None,
        redoc_url="/redoc" if is_dev_or_test else None,
    )

    # --- SEC-01: 严格 CORS ---
    # 从配置解析允许的源列表，生产环境禁止使用 "*"
    cors_origins = [
        origin.strip()
        for origin in settings.CORS_ORIGINS.split(",")
        if origin.strip()
    ]
    if not cors_origins:
        cors_origins = ["http://localhost:5173"]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    )

    # 启动时的 tempdir 兜底只做一次；会话型宿主的 TEMP 目录也可能在服务器
    # 启动后被清理，之后任何依赖 tempfile 的操作都会 FileNotFoundError 500。
    # 每个请求前再复核一次：无效就切回项目内 .runtime/temp。
    @app.middleware("http")
    async def _ensure_usable_tempdir_middleware(request: Request, call_next):
        try:
            from app.core.tempdir import ensure_usable_tempdir

            ensure_usable_tempdir()
        except Exception:
            logger.exception("临时目录兜底检查失败")
        return await call_next(request)

    # SEC-09: 在 root / 业务 / uvicorn logger 及其全部 handler 安装日志脱敏过滤器
    install_log_sanitization()

    # 全局异常处理
    @app.exception_handler(AppException)
    async def app_exception_handler(request: Request, exc: AppException):
        retry_after = getattr(exc, "retry_after", None)
        headers = (
            {"Retry-After": str(retry_after)} if retry_after is not None else None
        )
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "code": -1,
                "message": exc.message,
                "detail": exc.detail,
            },
            headers=headers,
        )

    # --- 健康检查（公开，无需鉴权）---
    @app.get("/health")
    async def health():
        return {"status": "ok", "app": settings.APP_NAME}

    @app.get("/health/live")
    async def health_live():
        """存活检查：进程是否响应."""
        return {"status": "alive"}

    @app.get("/health/ready")
    async def health_ready():
        """就绪检查：数据库等关键依赖是否可用."""
        try:
            from sqlalchemy import select

            from app.database import engine
            with engine.connect() as conn:
                conn.execute(select(1))
            return {"status": "ready", "database": "ok"}
        except Exception:
            logger.exception("就绪检查失败：数据库不可用")
            return JSONResponse(
                status_code=503,
                content={"status": "not_ready", "error": "database unavailable"},
            )

    # 注册路由
    _register_routers(app)

    return app


def _register_routers(app: FastAPI) -> None:
    """注册各 API 路由模块。

    SEC-01 改造：
    - 业务路由统一注入 Depends(get_current_user) 鉴权。
    - /auth 路由保持公开（login/register 需匿名访问，/me 自带鉴权）。
    - /ci 路由保持公开（/trigger 使用 CI Token 独立鉴权），
      webhook 管理端点在 ci_cd.py 内部单独添加 JWT 鉴权。
    - 生产环境路由加载失败立即退出，开发环境仅告警。
    """
    registered: list[str] = []
    failed: list[str] = []
    is_production = settings.ENVIRONMENT != "development"

    for module_path, attr, prefix in [
        ("app.api.v1.environments", "router", "/environments"),
        ("app.api.v1.test_cases", "router", "/test-cases"),
        # Phase 4 用例版本管理：与 test_cases 共用 /test-cases 前缀
        # 端点内自带 Depends(get_current_user) 以注入 user 用于 reviewer/approver
        ("app.api.v1.test_case_versions", "router", "/test-cases"),
        ("app.api.v1.test_plans", "router", "/test-plans"),
        ("app.api.v1.reports", "router", "/reports"),
        ("app.api.v1.report_export", "router", "/report-export"),
        ("app.api.v1.coverage", "router", "/coverage"),
        ("app.api.v1.scheduled_tasks", "router", "/scheduled-tasks"),
        ("app.api.v1.mock_service", "router", "/mock-service"),
        ("app.api.v1.change_logs", "router", "/change-logs"),
        ("app.api.v1.ai", "router", "/ai"),
        ("app.api.v1.execution", "router", "/execution"),
        ("app.api.v1.history", "router", "/history"),
        ("app.api.v1.import_api", "router", "/import"),
        ("app.api.v1.projects", "router", "/projects"),
        ("app.api.v1.capture", "router", "/capture"),
        ("app.api.v1.ui_test_cases", "router", "/ui-test-cases"),
        ("app.api.v1.ui_test_records", "router", "/ui-test-records"),
        ("app.api.v1.ui_test_suites", "router", "/ui-test-suites"),
        ("app.api.v1.ui_elements", "router", "/ui-elements"),
        # Phase 4 UI 定位器版本管理
        ("app.api.v1.ui_locators", "router", "/ui-locators"),
        ("app.api.v1.step_library", "router", "/step-library"),
        ("app.api.v1.visual_regression", "router", "/visual-regression"),
        # ui_junit 模块内部路径已含完整前缀
        ("app.api.v1.ui_junit", "router", ""),
        ("app.api.v1.performance_tests", "router", "/perf-tests"),
        ("app.api.v1.db_assertions", "router", "/db-assertions"),
        ("app.api.v1.knowledge", "router", "/knowledge"),
        # auth 路由保持公开（login/register 需匿名访问）
        ("app.api.v1.auth", "router", "/auth"),
        ("app.api.v1.users", "router", "/users"),
        ("app.api.v1.roles", "router", "/roles"),
        ("app.api.v1.api_tokens", "router", "/api-tokens"),
        # SEC-09: 审计日志查询（需超级管理员权限，权限在端点内校验）
        ("app.api.v1.audit_logs", "router", "/audit-logs"),
        # ci_cd 路由保持公开（/trigger 使用 CI Token 鉴权）
        ("app.api.v1.ci_cd", "router", "/ci"),
        ("app.api.v1.test_data", "router", "/test-data"),
        ("app.api.v1.auto_test", "router", "/auto-test"),
        ("app.api.v1.notifications", "router", "/notifications"),
        ("app.api.v1.variables", "router", "/variables"),
        # 工具集：服务器连接（SSH）执行受限 curl
        ("app.api.v1.server_console", "router", "/tools"),
        # 统一任务中心：HTTP 端点自带 JWT 鉴权，WebSocket 在端点内验证 token
        ("app.api.v1.jobs", "router", "/jobs"),
        # Phase 4：DAG 工作流 / 契约测试 / 质量门禁（均需 JWT 鉴权）
        ("app.api.v1.workflows", "router", "/workflows"),
        ("app.api.v1.contracts", "router", "/contracts"),
        ("app.api.v1.quality_gates", "router", "/quality-gates"),
        # Phase 5：AI 运营治理 / 缺陷集成（均需 JWT 鉴权）
        ("app.api.v1.ai_ops", "router", "/ai-ops"),
        ("app.api.v1.defects", "router", "/defects"),
        ("app.api.v1.requirements", "router", "/requirements"),
        # 需求文档与知识库（RAG）/AI 测试用例生成（均需 JWT 鉴权）
        ("app.api.v1.knowledge_bases", "router", "/knowledge-bases"),
        ("app.api.v1.test_design", "router", "/test-design"),
        # 功能测试用例库（与 API 自动化用例 /test-cases 分离）
        ("app.api.v1.functional_test_cases", "router", "/functional-test-cases"),
        # 接口分组管理（新建/编辑分组，路径与用例 group_path 同步）
        ("app.api.v1.api_groups", "router", "/api-groups"),
        # 接口用例库（用例管理：保存生成结果并支持导出）
        ("app.api.v1.api_cases", "router", "/api-cases"),
    ]:
        try:
            mod = importlib.import_module(module_path)
            router = getattr(mod, attr)
            # SEC-01: 业务路由统一注入 JWT 鉴权依赖
            # auth 和 ci_cd 路由保持公开（各自内部有独立鉴权逻辑）
            auth_deps = []
            if module_path not in _PUBLIC_ROUTERS:
                auth_deps = [Depends(get_current_user)]
            app.include_router(
                router,
                prefix=f"{settings.API_V1_PREFIX}{prefix}",
                dependencies=auth_deps,
            )
            registered.append(module_path)
        except Exception as exc:
            failed.append(module_path)
            logging.exception(
                "Failed to register router %s: %s: %s",
                module_path, type(exc).__name__, exc,
            )

    # P2-10: 公开 Mock 调用入口（仅 mock 分发，无 JWT；管理 CRUD 仍走 /mock-service 鉴权）
    try:
        from app.api.v1.mock_service import public_router as mock_public_router

        app.include_router(
            mock_public_router,
            prefix=settings.API_V1_PREFIX,
        )
        registered.append("app.api.v1.mock_service.public")
    except Exception as exc:
        failed.append("app.api.v1.mock_service.public")
        logging.exception(
            "Failed to register public mock router: %s: %s", type(exc).__name__, exc
        )

    # SEC-01: 生产环境路由加载失败立即退出
    if failed:
        if is_production:
            logger.error(
                "生产环境路由加载失败，退出进程。失败模块: %s",
                ", ".join(failed),
            )
            sys.exit(1)
        else:
            logger.warning(
                "开发环境部分路由加载失败（已跳过）: %s",
                ", ".join(failed),
            )

    if registered:
        app.state.registered_routers = registered
        app.state.failed_routers = failed


app = create_app()
