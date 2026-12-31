"""P1-18: DAG 工作流真实执行（不再硬编码 succeeded）."""
from __future__ import annotations

import time

from app.models.test_case import TestCase


def _create_published(client, nodes, edges):  # noqa: ANN001
    created = client.post(
        "/api/v1/workflows",
        json={"name": "p118", "nodes": nodes, "edges": edges},
    )
    assert created.status_code == 200, created.text
    wf_id = created.json()["data"]["id"]
    pub = client.post(f"/api/v1/workflows/{wf_id}/publish")
    assert pub.status_code == 200, pub.text
    return wf_id


def _run(client, wf_id, context=None):  # noqa: ANN001
    resp = client.post(f"/api/v1/workflows/{wf_id}/run", json={"context": context})
    assert resp.status_code == 200, resp.text
    return resp.json()["data"]


def _by_id(run):  # noqa: ANN001
    return {r["node_id"]: r for r in run["node_results"]}


def test_missing_test_case_fails_and_downstream_skipped(client):  # noqa: ANN001
    wf_id = _create_published(
        client,
        [
            {"id": "n1", "type": "test_case", "config": {"test_case_id": "does-not-exist"}},
            {"id": "n2", "type": "delay", "config": {"seconds": 0}},
        ],
        [{"source": "n1", "target": "n2"}],
    )
    run = _run(client, wf_id)
    nodes = _by_id(run)
    assert nodes["n1"]["status"] == "failed"
    assert "不存在" in nodes["n1"]["error"]
    assert nodes["n2"]["status"] == "skipped"
    assert run["status"] == "failed"
    assert run["error_message"]


def test_unreachable_http_node_fails(client):  # noqa: ANN001
    wf_id = _create_published(
        client,
        [{"id": "h1", "type": "http_request",
          "config": {"method": "GET", "url": "http://127.0.0.1:1/never-connect", "timeout": 2}}],
        [],
    )
    run = _run(client, wf_id)
    node = _by_id(run)["h1"]
    assert node["status"] == "failed"
    assert node["error"]
    assert run["status"] == "failed"


def test_unknown_node_type_fails_instead_of_fake_success(client):  # noqa: ANN001
    wf_id = _create_published(client, [{"id": "x", "type": "teleport"}], [])
    run = _run(client, wf_id)
    assert _by_id(run)["x"]["status"] == "failed"
    assert run["status"] == "failed"


def test_real_nodes_succeed_with_measured_duration(client, db_session, monkeypatch):  # noqa: ANN001
    db_session.add(
        TestCase(id="p118-case", title="ok", method="GET",
                 url="https://example.test/ok", is_active=True)
    )
    db_session.commit()
    seen: dict = {}

    def fake_exec(snapshot):  # noqa: ANN001
        seen["url"] = snapshot["url"]
        return {"case_id": snapshot["case_id"], "title": snapshot["title"],
                "method": snapshot["method"], "url": snapshot["url"],
                "status": "passed", "duration": 0.01, "status_code": 200, "error": None}

    monkeypatch.setattr("app.api.v1.scheduled_tasks._execute_single_snapshot", fake_exec)
    wf_id = _create_published(
        client,
        [
            {"id": "a", "type": "set_variable", "config": {"name": "token", "value": "abc"}},
            {"id": "b", "type": "condition",
             "config": {"variable": "token", "operator": "eq", "value": "abc"}},
            {"id": "c", "type": "test_case", "config": {"test_case_id": "p118-case"}},
            {"id": "d", "type": "delay", "config": {"seconds": 0.2}},
        ],
        [{"source": "a", "target": "b"}, {"source": "b", "target": "c"},
         {"source": "c", "target": "d"}],
    )
    started = time.perf_counter()
    run = _run(client, wf_id)
    elapsed = time.perf_counter() - started
    nodes = _by_id(run)
    assert run["status"] == "succeeded", run
    assert all(n["status"] == "succeeded" for n in nodes.values())
    assert seen["url"] == "https://example.test/ok"
    assert nodes["d"]["duration_ms"] >= 190
    assert elapsed >= 0.19


def test_failed_condition_skips_downstream_unless_run_on_upstream_failure(client):  # noqa: ANN001
    wf_id = _create_published(
        client,
        [
            {"id": "c1", "type": "condition",
             "config": {"variable": "missing", "operator": "exists"}},
            {"id": "d1", "type": "delay", "config": {"seconds": 0}},
            {"id": "d2", "type": "delay", "config": {"seconds": 0, "run_on_upstream_failure": True}},
        ],
        [{"source": "c1", "target": "d1"}, {"source": "c1", "target": "d2"}],
    )
    run = _run(client, wf_id)
    nodes = _by_id(run)
    assert nodes["c1"]["status"] == "failed"
    assert nodes["d1"]["status"] == "skipped"
    assert nodes["d2"]["status"] == "succeeded"
    assert run["status"] == "failed"


def test_empty_workflow_still_succeeds(client):  # noqa: ANN001
    wf_id = _create_published(client, [], [])
    run = _run(client, wf_id)
    assert run["status"] == "succeeded"
    assert run["node_results"] == []
