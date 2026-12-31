"""P1-19: 质量门禁评估必须基于真实 run_id 聚合指标，不信任客户端自报 metrics."""
from __future__ import annotations

import json

from app.models.project import Project
from app.models.quality_gate import QualityGate
from app.models.test_run_summary import TestRunSummary


def _seed(db_session):  # noqa: ANN001
    project = Project(id="p119-proj", name="P119")
    other = Project(id="p119-other", name="P119 other")
    gate = QualityGate(
        id="p119-gate",
        name="gate",
        project_id=project.id,
        rules=json.dumps([{"metric": "pass_rate", "op": ">=", "threshold": 0.9}]),
    )
    failed_run = TestRunSummary(
        run_id="p119-failed-run", source="manual", project_id=project.id,
        total=10, passed=2, failed=8, error=0, skipped=0)
    good_run = TestRunSummary(
        run_id="p119-good-run", source="manual", project_id=project.id,
        total=10, passed=10, failed=0, error=0, skipped=0)
    foreign_run = TestRunSummary(
        run_id="p119-foreign-run", source="manual", project_id=other.id,
        total=10, passed=10, failed=0, error=0, skipped=0)
    db_session.add_all([project, other, gate, failed_run, good_run, foreign_run])
    db_session.commit()
    return gate


def _evaluate(client, body):  # noqa: ANN001
    return client.post("/api/v1/quality-gates/p119-gate/evaluate", json=body)


def _results_total(client) -> int:  # noqa: ANN001
    return client.get("/api/v1/quality-gates/p119-gate/results").json()["total"]


def test_fake_run_id_rejected_and_not_persisted(client, db_session):  # noqa: ANN001
    _seed(db_session)
    resp = _evaluate(client, {"run_id": "fabricated-run", "metrics": {"pass_rate": 1.0}})
    assert resp.status_code == 404, resp.text
    assert _results_total(client) == 0


def test_missing_run_id_requires_explicit_dry_run(client, db_session):  # noqa: ANN001
    _seed(db_session)
    resp = _evaluate(client, {"metrics": {"pass_rate": 1.0}})
    assert resp.status_code == 422, resp.text
    assert _results_total(client) == 0


def test_spoofed_metrics_ignored_failed_run_stays_failed(client, db_session):  # noqa: ANN001
    _seed(db_session)
    resp = _evaluate(client, {"run_id": "p119-failed-run", "metrics": {"pass_rate": 1.0}})
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["passed"] is False
    assert data["persisted"] is True
    assert data["metrics_source"] == "test_run_summary"
    assert data["metrics"]["pass_rate"] == 0.2
    assert _results_total(client) == 1


def test_real_passing_run_passes(client, db_session):  # noqa: ANN001
    _seed(db_session)
    resp = _evaluate(client, {"run_id": "p119-good-run"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["data"]["passed"] is True


def test_run_from_other_project_rejected(client, db_session):  # noqa: ANN001
    _seed(db_session)
    resp = _evaluate(client, {"run_id": "p119-foreign-run"})
    assert resp.status_code == 422, resp.text
    assert _results_total(client) == 0


def test_dry_run_does_not_persist_and_rejects_run_id(client, db_session):  # noqa: ANN001
    _seed(db_session)
    resp = _evaluate(client, {"dry_run": True, "metrics": {"pass_rate": 1.0}})
    assert resp.status_code == 200, resp.text
    data = resp.json()["data"]
    assert data["passed"] is True
    assert data["dry_run"] is True
    assert data["persisted"] is False
    assert _results_total(client) == 0

    mixed = _evaluate(client, {"dry_run": True, "run_id": "p119-good-run", "metrics": {}})
    assert mixed.status_code == 422, mixed.text
