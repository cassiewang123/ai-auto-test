"""Rework P1-03 tests: fail UI assert step when expected value is empty."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.ui import execution_service
from tests.test_rework_p1_02_ui_initial_url import _install_fake_playwright


@pytest.mark.parametrize("empty_value", ["", None, "   "])
def test_empty_assert_value_fails(monkeypatch, empty_value):
    state = {"gotos": [], "loaded": False, "h1": "Hello AIRETEST"}
    _install_fake_playwright(monkeypatch, state)
    monkeypatch.setattr(
        execution_service,
        "build_url_policy",
        lambda *_args, **_kwargs: SimpleNamespace(validate=lambda _url: (True, "")),
    )

    result = execution_service._execute_steps_with_playwright(
        url="https://example.test/ui",
        browser_type="chrome",
        steps=[{"action": "assert", "selector": "h1", "value": empty_value}],
    )
    assert result["status"] == "failed"
    assert result["passed_steps"] == 0
    assert result["failed_steps"] == 1
    assert "非空的期望值" in (result["error"] or "")


def test_non_empty_assert_value_matches_and_mismatches(monkeypatch):
    state = {"gotos": [], "loaded": False, "h1": "Hello AIRETEST"}
    _install_fake_playwright(monkeypatch, state)
    monkeypatch.setattr(
        execution_service,
        "build_url_policy",
        lambda *_args, **_kwargs: SimpleNamespace(validate=lambda _url: (True, "")),
    )

    ok = execution_service._execute_steps_with_playwright(
        url="https://example.test/ui",
        browser_type="chrome",
        steps=[{"action": "assert", "selector": "h1", "value": "AIRETEST"}],
    )
    assert ok["status"] == "passed"

    bad = execution_service._execute_steps_with_playwright(
        url="https://example.test/ui",
        browser_type="chrome",
        steps=[{"action": "assert", "selector": "h1", "value": "NOPE"}],
    )
    assert bad["status"] == "failed"
    assert "断言失败" in (bad["error"] or "")
