"""Regression tests for Batch 7 Medium & Low defects (M-16..M-20, L-01..L-06, L-11)."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.v1.scheduled_tasks import run_task_now
from app.api.v1.ui_junit import _build_suite_xml
from app.api.v1.ui_locators import _build_suggestions, get_ui_locator
from app.core import tempdir
from app.database import Base
from app.models.scheduled_task import ScheduledTask
from app.models.ui_locator import UILocator
from app.models.user import User
from app.services.auth_service import authenticate_user

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_l01_tempdir_probe_is_cached_within_ttl():
    tempdir._last_verified_dir = None
    tempdir._last_verified_at = 0.0
    calls = {"count": 0}
    orig_is_usable = tempdir._is_usable

    def _counting_probe(path):
        calls["count"] += 1
        return orig_is_usable(path)

    with patch.object(tempdir, "_is_usable", side_effect=_counting_probe):
        p1 = tempdir.ensure_usable_tempdir()
        p2 = tempdir.ensure_usable_tempdir()
    assert p1 == p2
    assert calls["count"] == 1


def test_l02_authenticate_user_runs_dummy_verify_on_missing_user():
    db = _make_session()
    with patch("app.services.auth_service.verify_password", return_value=False) as mock_verify:
        try:
            authenticate_user(db, "nobody", "pw")
        except Exception:
            pass
    assert mock_verify.call_count == 1
    db.close()


def test_l05_junit_errors_matches_error_nodes_and_locator_get_is_readonly():
    xml = _build_suite_xml(
        "s",
        [
            {"name": "ok", "status": "passed", "time": 0.1},
            {"name": "bad", "status": "failed", "time": 0.1, "error": "f"},
            {"name": "err", "status": "error", "time": 0.1, "error": "e"},
            {"name": "unk", "status": "weird", "time": 0.1},
        ],
        0.4,
    )
    assert 'errors="2"' in xml
    assert xml.count("<error ") == 2

    loc_xpath = SimpleNamespace(
        selector_type="xpath",
        selector_value="//button[@id='x']",
        alternative_selectors=None,
        name="btn",
    )
    suggestions = _build_suggestions(loc_xpath)
    assert any(s["selector_type"] == "xpath" and s["selector_value"] == "//button[@id='x']" for s in suggestions)

    db = _make_session()
    admin = User(username="l05a", email="l05a@example.com", hashed_password="x", is_superuser=True, is_active=True)
    loc = UILocator(name="b", selector_type="css", selector_value="#b", usage_count=3)
    db.add_all([admin, loc])
    db.commit()
    res = get_ui_locator(loc.id, db=db, current_user=admin)
    assert res.data["usage_count"] == 3
    db.refresh(loc)
    assert loc.usage_count == 3
    db.close()


def test_l06_scheduled_task_empty_cases_marked_skipped():
    db = _make_session()
    admin = User(username="l06a", email="l06a@example.com", hashed_password="x", is_superuser=True, is_active=True)
    task = ScheduledTask(name="empty", mode="cron", schedule_config="0 0 * * *", case_ids=[], is_enabled=True)
    db.add_all([admin, task])
    db.commit()
    run_task_now(task.id, db=db, current_user=admin)
    db.refresh(task)
    assert task.last_run_status == "skipped"
    db.close()


def test_m16_m18_m19_m20_l11_repo_hygiene():
    assert not (REPO_ROOT / "backend" / "_verify_apis.py").exists()
    gitignore = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "oracle_data/" in gitignore
    assert "*.pem" in gitignore
    assert "*.key" in gitignore
    lint_ps1 = (REPO_ROOT / "backend" / "lint.ps1").read_text(encoding="utf-8")
    assert "../test-engine/" in lint_ps1
    assert "E:\\wxlsoft" not in (REPO_ROOT / "start_frontend.py").read_text(encoding="utf-8")
    assert "E:\\wxlsoft" not in (REPO_ROOT / "scripts" / "local-runtime.ps1").read_text(encoding="utf-8")
    assert "E:\\wxlsoft" not in (REPO_ROOT / "backend" / "tests" / "test_postman_import_api.py").read_text(encoding="utf-8")
    autostart = (REPO_ROOT / "scripts" / "register-autostart.ps1").read_text(encoding="utf-8")
    assert '-LogPrefix "frontend"' in autostart
    assert "AIRETEST_BACKEND_PORT" in autostart
