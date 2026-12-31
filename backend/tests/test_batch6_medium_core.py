"""Regression tests for Batch 6 Medium defects (M-08 ~ M-12)."""
from __future__ import annotations

import base64
import io
import os
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    is_token_revoked,
    revoke_access_token,
)
from app.database import Base, get_db
from app.main import create_app
from app.models.api_token import ApiToken
from app.models.functional_test_case import FunctionalTestCase
from app.models.performance_result import PerformanceResult
from app.models.performance_test import PerformanceTest
from app.models.project import Project
from app.models.quality_gate import QualityGate, QualityGateResult
from app.models.test_case import TestCase
from app.models.test_plan import TestPlan, TestPlanItem
from app.models.ui_test_case import UiTestCase
from app.models.user import User
from app.models.visual_baseline import VisualBaseline
from app.models.workflow import WorkflowDefinition, WorkflowRun
from app.schemas.test_case import TestCaseResponse
from app.services.auth_service import create_user_token, get_current_user
from app.services.ci_cd_service import create_token, validate_token
from app.services.security.audit_service import log_audit, sanitize_dict
from app.services.security.secret_crypto import SecretCrypto


def _make_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _client_as(db, user=None):
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    if user is not None:
        app.dependency_overrides[get_current_user] = lambda: user
    return TestClient(app)


def test_m08_jwt_revocation_and_password_fingerprint_invalidation():
    db = _make_session()
    user = User(
        username="m08u",
        email="m08@example.com",
        hashed_password=hash_password("OldPass123!"),
        is_active=True,
        is_superuser=False,
    )
    db.add(user)
    db.commit()

    token = create_user_token(user)
    payload = decode_access_token(token)
    assert payload.get("jti")
    assert payload.get("pwd_fp")
    assert get_current_user(token=token, db=db).id == user.id

    # 改密后旧 token 立即失效
    user.hashed_password = hash_password("NewPass456!")
    db.commit()
    with pytest.raises(Exception, match="密码已变更"):
        get_current_user(token=token, db=db)

    # 新 token 吊销后失效
    new_token = create_user_token(user)
    assert revoke_access_token(new_token) is True
    assert is_token_revoked(decode_access_token(new_token)["jti"]) is True
    with pytest.raises(Exception, match="注销"):
        get_current_user(token=new_token, db=db)
    db.close()


def test_m08_secret_crypto_legacy_key_rotation():
    k1 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    k2 = base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")
    old_crypto = SecretCrypto(k1, "v1")
    ct_v1 = old_crypto.encrypt("top-secret-token")
    assert ct_v1 and ct_v1.startswith("enc:v1:")

    rotated = SecretCrypto(k2, "v2", legacy_keys={"v1": k1})
    assert rotated.decrypt(ct_v1) == "top-secret-token"
    ct_v2 = rotated.encrypt("new-secret")
    assert ct_v2 and ct_v2.startswith("enc:v2:")
    assert rotated.decrypt(ct_v2) == "new-secret"


def test_m08_api_token_aware_expiry_comparison():
    from app.core.exceptions import AuthenticationError

    db = _make_session()
    record, plaintext = create_token(
        db,
        name="t1",
        scopes=["ci:run"],
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
    )
    validated = validate_token(db, plaintext, required_scope="ci:run")
    assert validated.id == record.id

    # Aware expired timestamp passed to create_token
    _, expired_plain = create_token(
        db,
        name="t2",
        scopes=["ci:run"],
        expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
    )
    with pytest.raises(AuthenticationError):
        validate_token(db, expired_plain, required_scope="ci:run")

    # Direct aware attribute comparison without SQLite roundtrip
    record.expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
    assert validate_token(db, plaintext, required_scope="ci:run").id == record.id
    db.close()


def test_m09_audit_sanitize_lists_error_message_and_no_commit():
    sanitized = sanitize_dict(
        {
            "items": [{"password": "p1", "note": "Bearer eyJhbGciOiJIUzI1NiJ9.a.b"}],
            "ok": "value",
        }
    )
    assert sanitized["items"][0]["password"] == "****"
    assert "eyJhbGciOiJIUzI1NiJ9" not in sanitized["items"][0]["note"]

    db = _make_session()
    log = log_audit(
        db,
        action="test",
        resource_type="r",
        error_message="failed with token=supersecret123",
        commit=False,
    )
    assert "supersecret123" not in (log.error_message or "")
    db.rollback()
    assert db.query(type(log)).count() == 0
    db.close()


def test_m09_server_console_read_limited_and_user_scoped_trust():
    from app.api.v1 import server_console as sc

    # _read_limited must stop at limit + 1 bytes instead of reading unbounded
    calls: list[int] = []

    class _FakeChannel:
        def __init__(self):
            self._rem = b"x" * 500000

        def read(self, n=-1):
            calls.append(n)
            if n == -1:
                raise AssertionError("unbounded read() must not be called")
            out = self._rem[:n]
            self._rem = self._rem[n:]
            return out

    data, truncated = sc._read_limited(_FakeChannel(), 100)  # type: ignore[arg-type]
    assert data == b"x" * 100
    assert truncated is True
    assert all(c > 0 for c in calls)

    # Host key trust must be isolated per user_id
    sc._TRUSTED_HOST_KEYS.clear()
    fake_key = MagicMock()
    fake_key.asbytes.return_value = b"host-key-bytes"
    fp = sc._key_fingerprint(fake_key)
    p1 = sc._ExplicitTrustPolicy("host.example", 22, fp, user_id="u1")
    p1.missing_host_key(MagicMock(), "host.example", fake_key)
    p2 = sc._ExplicitTrustPolicy("host.example", 22, None, user_id="u2")
    with pytest.raises(Exception):
        p2.missing_host_key(MagicMock(), "host.example", fake_key)


def test_m10_testcase_response_includes_version_fields():
    fields = set(TestCaseResponse.model_fields.keys())
    assert {"version", "case_status", "reviewer_id", "approved_by", "published_at", "parent_case_id"} <= fields


def test_m10_functional_cases_empty_module_and_perf_trend_latest():
    db = _make_session()
    admin = User(username="m10a", email="m10a@example.com", hashed_password="x", is_superuser=True, is_active=True)
    p = Project(name="p1")
    db.add_all([admin, p])
    db.flush()
    fc_empty = FunctionalTestCase(title="no-mod", module="", project_id=p.id, is_active=True)
    fc_mod = FunctionalTestCase(title="has-mod", module="auth", project_id=p.id, is_active=True)
    fc_del = FunctionalTestCase(title="deleted", module="", project_id=p.id, is_active=False)
    pt = PerformanceTest(name="pt1", case_ids=[], config={}, project_id=p.id)
    db.add_all([fc_empty, fc_mod, fc_del, pt])
    db.flush()
    base_ts = datetime(2026, 1, 1)
    for i in range(5):
        db.add(
            PerformanceResult(
                test_id=pt.id,
                run_id=f"r{i}",
                rps=float(i + 1),
                created_at=base_ts + timedelta(minutes=i),
            )
        )
    db.commit()

    with _client_as(db, admin) as c:
        res = c.get("/api/v1/functional-test-cases", params={"module": "", "project_id": p.id})
        assert res.status_code == 200
        titles = [row["title"] for row in res.json()["data"]]
        assert titles == ["no-mod"]

        trend = c.get(f"/api/v1/perf-tests/trends?test_ids={pt.id}&metric=rps&limit=2")
        assert trend.status_code == 200
        values = [pt_["value"] for pt_ in trend.json()["data"]["series"][0]["points"]]
        assert values == [4.0, 5.0]
    db.close()


def test_m11_circular_ref_duplicate_plan_item_and_set_cookie_expires():
    from app.api.v1.execution import _extract_cookies
    from app.api.v1.import_api import ParsedEndpoint

    parser = ParsedEndpoint.__new__(ParsedEndpoint)
    spec = {
        "components": {
            "schemas": {
                "Node": {
                    "type": "object",
                    "properties": {"next": {"$ref": "#/components/schemas/Node"}},
                }
            }
        }
    }
    example = parser._generate_example_from_schema({"$ref": "#/components/schemas/Node"}, spec)
    assert isinstance(example, dict)

    cookies = _extract_cookies(
        {"set-cookie": "sid=abc123; Expires=Wed, 21 Oct 2026 07:28:00 GMT; Path=/, theme=dark; Path=/"}
    )
    assert [(c["name"], c["value"]) for c in cookies] == [("sid", "abc123"), ("theme", "dark")]

    db = _make_session()
    admin = User(username="m11a", email="m11a@example.com", hashed_password="x", is_superuser=True, is_active=True)
    p = Project(name="p1")
    db.add_all([admin, p])
    db.flush()
    case = TestCase(title="c1", method="GET", url="http://example.com", project_id=p.id)
    plan = TestPlan(name="pl1", project_id=p.id)
    db.add_all([case, plan])
    db.commit()

    with _client_as(db, admin) as c:
        r1 = c.post(f"/api/v1/test-plans/{plan.id}/items", json={"test_case_id": case.id, "order": 0})
        assert r1.status_code == 200
        r2 = c.post(f"/api/v1/test-plans/{plan.id}/items", json={"test_case_id": case.id, "order": 1})
        assert r2.status_code in (400, 422)

        # Simulate legacy duplicate row — delete must succeed without MultipleResultsFound
        db.add(TestPlanItem(plan_id=plan.id, test_case_id=case.id, order=2))
        db.commit()
        rdel = c.delete(f"/api/v1/test-plans/{plan.id}/items/{case.id}")
        assert rdel.status_code == 200
        assert db.query(TestPlanItem).filter_by(plan_id=plan.id).count() == 0
    db.close()


def test_m12_visual_list_omits_image_and_workflow_gate_delete_cleanup():
    db = _make_session()
    admin = User(username="m12a", email="m12a@example.com", hashed_password="x", is_superuser=True, is_active=True)
    p = Project(name="p1")
    db.add_all([admin, p])
    db.flush()
    uc = UiTestCase(title="u1", url="http://example.com", project_id=p.id, steps=[])
    wf = WorkflowDefinition(name="w1", project_id=p.id, nodes="[]", edges="[]")
    gate = QualityGate(name="g1", project_id=p.id, rules="[]", mode="log")
    db.add_all([uc, wf, gate])
    db.flush()
    bl = VisualBaseline(ui_test_case_id=uc.id, name="b1", baseline_image="A" * 100)
    db.add(bl)
    db.add(WorkflowRun(workflow_id=wf.id, status="succeeded"))
    db.add(QualityGateResult(gate_id=gate.id, passed=True))
    db.commit()

    with _client_as(db, admin) as c:
        res = c.get("/api/v1/visual-regression/baselines")
        assert res.status_code == 200
        row = res.json()["data"][0]
        assert "baseline_image" not in row
        assert row["has_image"] is True

        assert c.put(f"/api/v1/workflows/{wf.id}", json={"status": "bogus"}).status_code in (400, 422)
        assert c.delete(f"/api/v1/workflows/{wf.id}").status_code == 200
        assert db.query(WorkflowRun).filter_by(workflow_id=wf.id).count() == 0

        assert c.delete(f"/api/v1/quality-gates/{gate.id}").status_code == 200
        assert db.query(QualityGateResult).filter_by(gate_id=gate.id).count() == 0
    db.close()
