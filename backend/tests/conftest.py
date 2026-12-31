"""后端测试共享 fixture：内存数据库 + 测试客户端."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database import Base, get_db
from app.main import create_app
from app.models.user import User
from app.services.auth_service import get_current_user
import app.models  # noqa: F401  注册所有模型元数据


def _mock_current_user() -> User:
    """测试用 mock 超级管理员用户（无需 JWT 认证）。"""
    return User(
        id="test-admin-id",
        username="testadmin",
        email="admin@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=True,
    )


@pytest.fixture(autouse=True)
def _reset_login_rate_limiter():
    """Reset in-memory login rate-limit state around every test."""
    from app.services.security.login_rate_limiter import reset_login_rate_limiter

    reset_login_rate_limiter()
    yield
    reset_login_rate_limiter()


@pytest.fixture(scope="function")
def db_engine():
    """每个测试函数使用独立的内存 SQLite 数据库."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture(scope="function")
def db_session(db_engine):
    """提供独立数据库 Session."""
    TestingSessionLocal = sessionmaker(
        autocommit=False, autoflush=False, bind=db_engine
    )
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="function")
def client(db_session):
    """提供 FastAPI TestClient，注入测试数据库."""
    app = create_app()

    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_current_user] = _mock_current_user
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    _wait_background_workers()


def _wait_background_workers(timeout: float = 10.0) -> None:
    """等测试触发的后台任务结束，避免污染下一个测试.

    需求分析是后台线程执行的（见 requirement_analysis_runner）。测试函数
    返回时线程可能还在跑，而下一个测试会重建内存数据库——后台线程继续写入
    已被清空的表，就会抛 StaleDataError（UPDATE ... 0 rows matched），
    表现为「单独跑每个文件都通过，一起跑就随机报错」。

    以 runner 里登记的运行中集合为准，比按线程名判断可靠：线程可能在收尾
    阶段已改名，但登记表要等 finally 才清除。

    超时后强制重置登记：``_running`` 是模块级全局状态，若某个线程异常退出
    没清理干净，会永久残留并让后续每个测试都白等满超时，进而拖慢或干扰
    整轮测试。重置是安全的——测试进程内不存在需要跨用例等待的真实任务。
    """
    import time as _time

    try:
        from app.services.requirement_analysis_runner import (
            reset_running_registry,
            running_count,
        )
    except Exception:  # noqa: BLE001 - 模块缺失时无需等待
        return

    deadline = _time.time() + timeout
    while _time.time() < deadline:
        if running_count() == 0:
            return
        _time.sleep(0.05)

    # 超时仍未归零：说明有线程没有正常收尾，重置以免影响后续用例
    reset_running_registry()
