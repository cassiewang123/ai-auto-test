"""数据库连接自检测试。"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import create_engine, text

from app.services.db_probe import probe_database_connection
from app.services.db_tester import DatabaseConfig


def _sqlite_file(tmp_path: Path) -> Path:
    database_path = tmp_path / "probe.db"
    engine = create_engine(f"sqlite:///{database_path.as_posix()}")
    with engine.begin() as connection:
        connection.execute(text("create table demo (id integer)"))
        connection.execute(text("insert into demo (id) values (1)"))
    engine.dispose()
    return database_path


def test_probe_sqlite_success(tmp_path):
    path = _sqlite_file(tmp_path)
    result = probe_database_connection(
        DatabaseConfig(db_type="sqlite", database=str(path))
    )
    assert result.ok is True
    assert result.db_type == "sqlite"
    assert result.object_count == 1
    assert result.error_message is None


def test_probe_reports_missing_database_file(tmp_path):
    missing = tmp_path / "no-such-dir" / "missing.db"
    result = probe_database_connection(
        DatabaseConfig(db_type="sqlite", database=str(missing))
    )
    assert result.ok is False
    assert result.error_code in {"connect_failed", "database_not_found", "connection_refused"}
    assert result.error_message


def test_probe_unreachable_host_returns_hint():
    result = probe_database_connection(
        DatabaseConfig(
            db_type="mysql",
            host="127.0.0.1",
            port=1,
            username="nobody",
            password="nobody",
            database="missing",
        )
    )
    assert result.ok is False
    assert result.hints
    assert result.elapsed_ms >= 0


def test_probe_api_reuses_saved_password(db_session, client, monkeypatch):
    """密码显示为 **** 时应复用已保存的真实密码。"""
    from app.models.environment import Environment
    from app.services.security.secret_crypto import encrypt_db_config

    env = Environment(
        name="probe-env",
        base_url="http://127.0.0.1:9",
        variables={},
        db_config=encrypt_db_config(
            {"db_type": "sqlite", "database": ":memory:"}
        ),
    )
    db_session.add(env)
    db_session.commit()
    db_session.refresh(env)

    captured: dict = {}

    def fake_probe(config):
        captured["password"] = config.password
        from app.services.db_probe import ConnectionProbeResult

        return ConnectionProbeResult(ok=True, db_type=config.db_type)

    monkeypatch.setattr(
        "app.api.v1.environments.probe_database_connection", fake_probe
    )
    response = client.post(
        "/api/v1/environments/db-test",
        json={
            "db_type": "sqlite",
            "database": ":memory:",
            "password": "****",
            "environment_id": env.id,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["ok"] is True
    assert captured["password"] in (None, "")


def test_probe_api_requires_db_type(client):
    response = client.post("/api/v1/environments/db-test", json={})
    assert response.status_code == 422


def test_probe_api_maps_form_user_field(db_session, client, monkeypatch):
    """表单字段叫 user，必须映射为 DatabaseConfig.username."""
    captured: dict = {}

    def fake_probe(config):
        captured["username"] = config.username
        from app.services.db_probe import ConnectionProbeResult

        return ConnectionProbeResult(ok=True, db_type=config.db_type)

    monkeypatch.setattr(
        "app.api.v1.environments.probe_database_connection", fake_probe
    )
    response = client.post(
        "/api/v1/environments/db-test",
        json={
            "db_type": "sqlite",
            "database": ":memory:",
            "user": "swgd_handbook",
            "password": "secret",
        },
    )
    assert response.status_code == 200, response.text
    assert captured["username"] == "swgd_handbook"


def test_dameng_auth_error_is_classified_as_auth_failed():
    """达梦驱动错误码 -2501 应识别为认证失败，而不是笼统的连接失败。"""
    from app.services.db_probe import _classify_error

    exc = RuntimeError(
        "(dmPython.DatabaseError) [CODE:-2501]用户名或密码错误"
    )
    code, message, hints = _classify_error(exc)
    assert code == "auth_failed"
    assert "用户名或密码错误" in message
    assert hints


def test_dameng_socket_error_is_classified_as_connection_refused():
    from app.services.db_probe import _classify_error

    exc = RuntimeError(
        "(dmPython.DatabaseError) [CODE:-70028]创建SOCKET连接失败"
    )
    code, message, hints = _classify_error(exc)
    assert code == "connection_refused"
    assert hints
