"""Rework P1-02 tests: navigate to case initial URL before non-navigate first step."""
from __future__ import annotations

import sys
import types
from types import SimpleNamespace

from app.services.ui import execution_service


def _install_fake_playwright(monkeypatch, page_state: dict):
    class _FakeTracing:
        def start(self, **kwargs):
            pass

        def stop(self, **kwargs):
            pass

    class _FakePage:
        url = "about:blank"

        def set_default_timeout(self, _ms):
            pass

        def on(self, _event, _cb):
            pass

        def goto(self, target_url, wait_until=None):
            page_state["gotos"].append(target_url)
            self.url = target_url
            page_state["loaded"] = True

        def wait_for_selector(self, _sel, timeout=None):
            if not page_state["loaded"]:
                raise RuntimeError("still on about:blank")

        def inner_text(self, _sel):
            return page_state["h1"]

        def click(self, selector, **kwargs):
            if selector == "#missing":
                raise RuntimeError("selector not found")

        def screenshot(self):
            return b"fake"

        def content(self):
            return f"<html><body><h1>{page_state['h1']}</h1></body></html>" if page_state["loaded"] else "<html><body></body></html>"

    class _FakeContext:
        tracing = _FakeTracing()

        def new_page(self):
            return _FakePage()

    class _FakeBrowser:
        def new_context(self, **kwargs):
            return _FakeContext()

        def close(self):
            pass

    class _FakeLauncher:
        def launch(self, **kwargs):
            return _FakeBrowser()

    class _FakeCM:
        def __enter__(self):
            return SimpleNamespace(chromium=_FakeLauncher(), firefox=_FakeLauncher())

        def __exit__(self, *args):
            return False

    fake_mod = types.ModuleType("playwright.sync_api")
    fake_mod.sync_playwright = lambda: _FakeCM()
    fake_mod.TimeoutError = TimeoutError
    pkg = types.ModuleType("playwright")
    pkg.sync_api = fake_mod
    monkeypatch.setitem(sys.modules, "playwright", pkg)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)


def _allow_all_policy(*_args, **_kwargs):
    return SimpleNamespace(validate=lambda _url: (True, ""))


def test_non_navigate_first_step_loads_initial_url(monkeypatch):
    state = {"gotos": [], "loaded": False, "h1": "Hello AIRETEST"}
    _install_fake_playwright(monkeypatch, state)
    monkeypatch.setattr(execution_service, "build_url_policy", _allow_all_policy)

    result = execution_service._execute_steps_with_playwright(
        url="https://example.test/ui",
        browser_type="chrome",
        steps=[{"action": "assert", "selector": "h1", "value": "Hello AIRETEST"}],
    )
    assert result["status"] == "passed"
    assert state["gotos"] == ["https://example.test/ui"]


def test_navigate_first_step_does_not_double_goto(monkeypatch):
    state = {"gotos": [], "loaded": False, "h1": "Hello AIRETEST"}
    _install_fake_playwright(monkeypatch, state)
    monkeypatch.setattr(execution_service, "build_url_policy", _allow_all_policy)

    result = execution_service._execute_steps_with_playwright(
        url="https://example.test/ui",
        browser_type="chrome",
        steps=[
            {"action": "navigate", "value": "https://example.test/other"},
            {"action": "assert", "selector": "h1", "value": "Hello AIRETEST"},
        ],
    )
    assert result["status"] == "passed"
    assert state["gotos"] == ["https://example.test/other"]


def test_blocked_initial_url_fails_before_steps(monkeypatch):
    state = {"gotos": [], "loaded": False, "h1": ""}
    _install_fake_playwright(monkeypatch, state)
    monkeypatch.setattr(
        execution_service,
        "build_url_policy",
        lambda *_args, **_kwargs: SimpleNamespace(validate=lambda _url: (False, "blocked private")),
    )

    result = execution_service._execute_steps_with_playwright(
        url="http://127.0.0.1:18081/ui",
        browser_type="chrome",
        steps=[{"action": "click", "selector": "#go"}],
    )
    assert result["status"] in {"failed", "error"}
    assert "URL 策略拒绝" in (result["error"] or "")
    assert state["gotos"] == []
