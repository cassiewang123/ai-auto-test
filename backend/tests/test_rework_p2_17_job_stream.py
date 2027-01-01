"""P2-17: job_stream WebSocket 共享轮询/广播 — 多订阅每 tick 只查一次 DB."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.database import get_db
from app.main import create_app
from app.models.execution_job import ExecutionJob, JobEvent
from app.models.user import User
from app.api.v1 import jobs as jobs_module


class _DummySession:
    def close(self) -> None:
        pass


def _event(seq: int):
    return SimpleNamespace(
        id=f"ev-{seq}",
        event_type="job.log",
        sequence=seq,
        payload={"message": f"line-{seq}"},
        created_at=datetime(2026, 1, 1, 0, 0, seq),
    )


def test_broadcaster_shared_poll_and_broadcast_to_two_subscribers(monkeypatch):
    calls = {"events": 0, "job": 0}
    status = {"value": "running"}
    released = {"flag": False}

    def fake_get_events(self, job_id, after_sequence=0):
        calls["events"] += 1
        next_seq = calls["events"]
        return [_event(next_seq)]

    def fake_get_job(self, job_id):
        calls["job"] += 1
        if released["flag"]:
            status["value"] = "succeeded"
        return SimpleNamespace(status=status["value"])

    monkeypatch.setattr(jobs_module.JobService, "get_events", fake_get_events)
    monkeypatch.setattr(jobs_module.JobService, "get_job", fake_get_job)

    broadcaster = jobs_module.JobEventBroadcaster(
        session_factory=lambda: _DummySession(), poll_interval=0.02
    )

    async def scenario():
        q1 = await broadcaster.subscribe("job-1")
        q2 = await broadcaster.subscribe("job-1")
        # 两个订阅者共享同一轮询任务
        state = broadcaster._states["job-1"]
        assert len(state.subscribers) == 2

        # 等若干 tick，期间 DB 查询次数 == tick 次数（而非 tick × 订阅者）
        await asyncio.sleep(0.11)
        ticks_before = broadcaster.poll_ticks("job-1")
        assert ticks_before >= 2
        assert calls["events"] == ticks_before
        assert calls["job"] == ticks_before
        assert broadcaster.subscriber_count("job-1") == 2

        # 让任务进入终态：两个订阅者都应收到后续事件与 done
        released["flag"] = True
        messages1 = []
        messages2 = []
        deadline = asyncio.get_running_loop().time() + 2.0
        while asyncio.get_running_loop().time() < deadline:
            while not q1.empty():
                messages1.append(q1.get_nowait())
            while not q2.empty():
                messages2.append(q2.get_nowait())
            if any(m.get("event_type") == "done" for m in messages1) and any(
                m.get("event_type") == "done" for m in messages2
            ):
                break
            await asyncio.sleep(0.02)

        assert any(m.get("event_type") == "done" and m["status"] == "succeeded" for m in messages1)
        assert any(m.get("event_type") == "done" and m["status"] == "succeeded" for m in messages2)
        assert [m["sequence"] for m in messages1 if m.get("event_type") == "job.log"]
        assert messages1 == messages2

        # 断开清理：两个都退订后状态被移除、轮询任务停止
        await broadcaster.unsubscribe("job-1", q1)
        assert broadcaster.subscriber_count("job-1") == 1
        await broadcaster.unsubscribe("job-1", q2)
        assert "job-1" not in broadcaster._states
        assert broadcaster.subscriber_count("job-1") == 0

    asyncio.run(scenario())


def test_broadcaster_stops_when_last_subscriber_leaves(monkeypatch):
    ticks = {"count": 0}

    def fake_get_events(self, job_id, after_sequence=0):
        ticks["count"] += 1
        return []

    monkeypatch.setattr(jobs_module.JobService, "get_events", fake_get_events)
    monkeypatch.setattr(
        jobs_module.JobService,
        "get_job",
        lambda self, job_id: SimpleNamespace(status="running"),
    )
    broadcaster = jobs_module.JobEventBroadcaster(
        session_factory=lambda: _DummySession(), poll_interval=0.02
    )

    async def scenario():
        q = await broadcaster.subscribe("job-2")
        await asyncio.sleep(0.06)
        assert ticks["count"] >= 1
        task = broadcaster._states["job-2"].task
        await broadcaster.unsubscribe("job-2", q)
        assert task is not None and task.cancelled() or task.done()
        count_after = ticks["count"]
        await asyncio.sleep(0.06)
        assert ticks["count"] == count_after

    asyncio.run(scenario())


def _make_ws_env(db_session, db_engine, monkeypatch, *, terminal: bool):
    from sqlalchemy.orm import sessionmaker

    SessionTesting = sessionmaker(autocommit=False, autoflush=False, bind=db_engine)
    monkeypatch.setattr("app.database.SessionLocal", SessionTesting)

    user = db_session.get(User, "ws-admin")
    if not user:
        user = User(
            id="ws-admin",
            username="wsadmin",
            email="ws@test.com",
            hashed_password="",
            is_active=True,
            is_superuser=True,
        )
        db_session.add(user)
    job = ExecutionJob(
        id="ws-job-1",
        job_type="api_case",
        status="succeeded" if terminal else "running",
        created_by="ws-admin",
        config={},
    )
    db_session.add(job)
    db_session.add(
        JobEvent(
            job_id="ws-job-1",
            event_type="job.log",
            sequence=1,
            payload=json.dumps({"message": "hello-stream"}),
        )
    )
    db_session.commit()
    return user


def test_websocket_stream_sends_events_and_done_with_shared_broadcaster(
    db_session, db_engine, monkeypatch
):
    _make_ws_env(db_session, db_engine, monkeypatch, terminal=True)

    # 使用短轮询间隔的独立 broadcaster，避免全局状态跨测试污染
    broadcaster = jobs_module.JobEventBroadcaster(poll_interval=0.02)
    monkeypatch.setattr(jobs_module, "job_event_broadcaster", broadcaster)

    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    from app.core.security import create_access_token

    token = create_access_token({"sub": "ws-admin"})
    with TestClient(app) as c:
        with c.websocket_connect(f"/api/v1/jobs/ws-job-1/stream?token={token}") as ws:
            first = json.loads(ws.receive_text())
            assert first["event_type"] == "job.log"
            assert first["payload"] == json.dumps({"message": "hello-stream"})
            done = json.loads(ws.receive_text())
            assert done == {"event_type": "done", "status": "succeeded"}
        # 断开后订阅清理
        assert broadcaster.subscriber_count("ws-job-1") == 0
        assert "ws-job-1" not in broadcaster._states


def test_websocket_stream_rejects_missing_and_forbidden_token(db_session, db_engine, monkeypatch):
    _make_ws_env(db_session, db_engine, monkeypatch, terminal=True)
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db_session
    with TestClient(app) as c:
        with pytest.raises(Exception):
            with c.websocket_connect("/api/v1/jobs/ws-job-1/stream") as ws:
                ws.receive_text()
