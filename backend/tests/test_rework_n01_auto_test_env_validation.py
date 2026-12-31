"""Rework N-01 tests: POST /auto-test/runs validates env IDs & code table before insert."""
from __future__ import annotations

import sqlite3

from app.models.auto_test import AutoTestRun
from app.models.environment import Environment
from app.models.test_case import TestCase


def _seed(db_session, tmp_path):
    db_file = tmp_path / "n01.db"
    conn = sqlite3.connect(db_file)
    conn.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    conn.commit()
    conn.close()

    valid_db = Environment(
        id="n01-valid-db",
        name="valid-db",
        base_url="http://127.0.0.1:9999",
        db_config={"db_type": "sqlite", "database": str(db_file)},
        is_active=True,
    )
    no_dbcfg = Environment(
        id="n01-no-dbcfg",
        name="no-dbcfg",
        base_url="http://127.0.0.1:9999",
        db_config=None,
        is_active=True,
    )
    inactive_api = Environment(
        id="n01-inactive-api",
        name="inactive-api",
        base_url="http://127.0.0.1:9999",
        is_active=False,
    )
    valid_api = Environment(
        id="n01-valid-api",
        name="valid-api",
        base_url="http://127.0.0.1:9999",
        is_active=True,
    )
    case = TestCase(
        id="n01-case",
        title="n01 case",
        group_path="n01grp",
        method="GET",
        url="/ping",
        is_active=True,
    )
    db_session.add_all([valid_db, no_dbcfg, inactive_api, valid_api, case])
    db_session.commit()
    return str(tmp_path)


def test_runs_rejects_invalid_environments_and_code_table_with_422(
    db_session, client, tmp_path, monkeypatch
):
    src = _seed(db_session, tmp_path)
    monkeypatch.setattr("app.api.v1.auto_test.run_auto_test_job", lambda _id: None)

    invalid_cases = [
        ({"db_environment_id": "missing-db", "api_environment_id": "n01-valid-api"}, "数据库环境不存在"),
        ({"db_environment_id": "n01-valid-db", "api_environment_id": "missing-api"}, "接口环境不存在"),
        ({"db_environment_id": "n01-no-dbcfg", "api_environment_id": "n01-valid-api"}, "未配置数据库连接"),
        ({"db_environment_id": "n01-valid-db", "api_environment_id": "n01-inactive-api"}, "已停用"),
        (
            {
                "db_environment_id": "n01-valid-db",
                "api_environment_id": "n01-valid-api",
                "code_table_document_id": "missing-doc",
            },
            "码表文档不存在",
        ),
    ]
    for overrides, expected_msg in invalid_cases:
        payload = {
            "group_path": "n01grp",
            "source_path": src,
            **overrides,
        }
        resp = client.post("/api/v1/auto-test/runs", json=payload)
        assert resp.status_code == 422, (overrides, resp.status_code, resp.text)
        assert expected_msg in resp.text, (overrides, resp.text)

    assert db_session.query(AutoTestRun).count() == 0
