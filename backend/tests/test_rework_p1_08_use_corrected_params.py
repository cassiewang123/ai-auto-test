"""Rework P1-08 tests: use_corrected_params=false preserves original request body."""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import sessionmaker

from app.models.auto_test import AutoTestRun
from app.models.environment import Environment
from app.models.test_case import TestCase
from app.models.user import User
from app.schemas.execution import ExecutionResult, ResponseData
from app.services import auto_test_service


def _seed_env_and_case(db_session, tmp_path: Path):
    src_dir = tmp_path / "p108_src"
    src_dir.mkdir()
    (src_dir / "app.py").write_text(
        """
from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI()

class OrderReq(BaseModel):
    order_no: str
    amount: int

@app.post("/api/orders")
def create_order(payload: OrderReq):
    return {"ok": True, "order_no": payload.order_no, "amount": payload.amount}
""",
        encoding="utf-8",
    )

    sample_db = tmp_path / "p108.db"
    conn = sqlite3.connect(sample_db)
    conn.execute(
        "CREATE TABLE orders (id INTEGER PRIMARY KEY, order_no TEXT, amount INTEGER)"
    )
    conn.execute(
        "INSERT INTO orders (id, order_no, amount) VALUES (1, 'ORD-9001', 42)"
    )
    conn.commit()
    conn.close()

    admin = User(
        id="p108-admin",
        username="p108admin",
        email="p108admin@test.com",
        hashed_password="",
        is_active=True,
        is_superuser=True,
    )
    db_env = Environment(
        id="p108-db-env",
        name="p108-db",
        base_url="http://127.0.0.1:9999",
        db_config={"db_type": "sqlite", "database": str(sample_db)},
        allow_private=True,
        is_active=True,
    )
    api_env = Environment(
        id="p108-api-env",
        name="p108-api",
        base_url="http://127.0.0.1:9999",
        allow_private=True,
        is_active=True,
    )
    orig_body = {"legacy_field": "keep-me", "amount": "orig"}
    orig_params = {"orig_q": "1"}
    case = TestCase(
        id="p108-case-1",
        title="P108 create order",
        group_path="p108grp",
        method="POST",
        url="/api/orders",
        params=orig_params,
        body=orig_body,
        is_active=True,
    )
    db_session.add_all([admin, db_env, api_env, case])
    db_session.commit()
    return src_dir, sample_db, admin, db_env, api_env, case, orig_body, orig_params


def test_use_corrected_params_false_preserves_original_body(
    db_session, db_engine, tmp_path, monkeypatch
) -> None:
    LocalSession = sessionmaker(bind=db_engine, autocommit=False, autoflush=False)
    monkeypatch.setattr(auto_test_service, "SessionLocal", LocalSession)
    monkeypatch.setattr(auto_test_service, "_session_factory", LocalSession)
    src_dir, _sample_db, admin, db_env, api_env, case, orig_body, orig_params = (
        _seed_env_and_case(db_session, tmp_path)
    )
    from app.config import get_settings

    monkeypatch.setenv("ALLOWED_SQLITE_ROOTS", str(tmp_path))
    monkeypatch.setenv("AUTO_TEST_ALLOWED_SOURCE_ROOTS", str(tmp_path))
    get_settings.cache_clear()

    captured = []

    class _FakeExecutor:
        def execute(self, request_def, assertions, variables, test_case_id=None):
            captured.append(request_def)
            return ExecutionResult(
                test_case_id=test_case_id or case.id,
                status="passed",
                duration=0.01,
                request=request_def,
                response=ResponseData(
                    status_code=200,
                    body={"ok": True},
                    text='{"ok": true}',
                    elapsed=0.01,
                ),
                assertion_results=[],
                executed_at=datetime.now(),
            )

    monkeypatch.setattr(
        auto_test_service, "_build_executor", lambda _env: _FakeExecutor()
    )

    try:
        # Case A: use_corrected_params = False
        run_false = AutoTestRun(
            id="p108-run-false",
            name="p108-false",
            group_path="p108grp",
            source_path=str(src_dir),
            db_environment_id=db_env.id,
            api_environment_id=api_env.id,
            status="queued",
            created_by=admin.id,
            options={"use_corrected_params": False, "allow_write": True},
        )
        db_session.add(run_false)
        db_session.commit()

        auto_test_service.execute_auto_test_run(db_session, run_false.id)
        db_session.refresh(run_false)
        assert run_false.status == "succeeded"
        assert len(captured) == 1
        assert captured[0].body == orig_body
        assert captured[0].params == orig_params
        assert captured[0].method == "POST"
        assert run_false.report["execution"]["results"][0]["param_fixed"] is False

        # Case B: use_corrected_params = True
        run_true = AutoTestRun(
            id="p108-run-true",
            name="p108-true",
            group_path="p108grp",
            source_path=str(src_dir),
            db_environment_id=db_env.id,
            api_environment_id=api_env.id,
            status="queued",
            created_by=admin.id,
            options={"use_corrected_params": True, "allow_write": True},
        )
        db_session.add(run_true)
        db_session.commit()

        auto_test_service.execute_auto_test_run(db_session, run_true.id)
        db_session.refresh(run_true)
        assert run_true.status == "succeeded"
        assert len(captured) == 2
        assert captured[1].body != orig_body
        assert "order_no" in captured[1].body
        assert "amount" in captured[1].body
        assert run_true.report["execution"]["results"][0]["param_fixed"] is True
    finally:
        get_settings.cache_clear()
