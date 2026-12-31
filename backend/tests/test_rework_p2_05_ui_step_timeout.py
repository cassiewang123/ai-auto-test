"""P2-05: UI 单步失败必须在有限预算内收敛（不再 8s+3s+5s+5s+... 叠加到 24s）。"""
from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from app.services.ui import execution_service


def _allow_all_policy(*_args, **_kwargs):
    return SimpleNamespace(validate=lambda _url: (True, ""))


def test_step_timeout_resolution(monkeypatch):
    # 默认值来自配置（3000ms）
    assert execution_service._resolve_step_timeout_ms() == 3000
    # 步骤级覆盖生效，且被夹在合理上下限
    assert execution_service._resolve_step_timeout_ms({"timeout_ms": 1500}) == 1500
    assert execution_service._resolve_step_timeout_ms({"timeout_ms": 5}) == 200
    assert execution_service._resolve_step_timeout_ms({"timeout_ms": 999999}) == 60000
    assert execution_service._resolve_step_timeout_ms({"timeout_ms": "abc"}) == 3000

    class _Cfg:
        UI_STEP_TIMEOUT_MS = 1200

    import app.config as config_mod

    monkeypatch.setattr(config_mod, "get_settings", lambda: _Cfg())
    assert execution_service._resolve_step_timeout_ms() == 1200


def test_robust_click_budget_is_bounded_and_raises_clear_error():
    class _FakeTimeout(Exception):
        pass

    class _Page:
        def __init__(self):
            self.calls = []

        def click(self, selector, **kwargs):
            self.calls.append(("click", kwargs.get("timeout"), kwargs.get("force")))
            raise _FakeTimeout("timeout")

        def locator(self, selector):
            page = self

            class _Loc:
                @property
                def first(self):
                    return self

                def scroll_into_view_if_needed(self, timeout=None):
                    page.calls.append(("scroll", timeout, None))
                    return None

                def click(self, **kwargs):
                    page.calls.append(("loc_click", kwargs.get("timeout"), kwargs.get("force")))
                    raise _FakeTimeout("timeout")

            return _Loc()

        def get_by_text(self, *_args, **_kwargs):
            page = self

            class _Loc:
                @property
                def first(self):
                    return self

                def click(self, **kwargs):
                    page.calls.append(("text_click", kwargs.get("timeout"), kwargs.get("force")))
                    raise _FakeTimeout("timeout")

            return _Loc()

        def evaluate(self, *_args, **_kwargs):
            return False

    import sys
    import types

    pw_pkg = types.ModuleType("playwright")
    pw_sync = types.ModuleType("playwright.sync_api")
    pw_sync.TimeoutError = _FakeTimeout
    monkeypatch_modules = {"playwright": pw_pkg, "playwright.sync_api": pw_sync}
    import sys as _sys

    old = {k: _sys.modules.get(k) for k in monkeypatch_modules}
    try:
        _sys.modules.update(monkeypatch_modules)
        page = _Page()
        start = time.monotonic()
        with pytest.raises(RuntimeError) as exc_info:
            execution_service._robust_click(page, "#nonexistent", "点击 不存在", timeout_ms=400)
        elapsed = time.monotonic() - start
    finally:
        for k, v in old.items():
            if v is None:
                _sys.modules.pop(k, None)
            else:
                _sys.modules[k] = v

    # 所有策略共享 400ms 预算：每个子调用都不会超过总预算，且尝试次数有界
    assert elapsed < 1.0
    timeouts = [c[1] or 0 for c in page.calls]
    assert max(timeouts) <= 400, page.calls
    assert len(page.calls) <= 12, page.calls
    err = str(exc_info.value)
    assert "点击失败" in err
    assert "#nonexistent" in err
    assert "400ms" in err


def test_execute_steps_fails_fast_within_budget_and_reports_clear_error(monkeypatch):
    """真实调用 _execute_steps_with_playwright 时，不存在选择器的 click 在 ~1s 内失败。"""

    class _FakeTracing:
        def start(self, **kwargs):
            pass

        def stop(self, **kwargs):
            pass

    class _FakePage:
        url = "http://example.test"

        def set_default_timeout(self, ms):
            self.default_timeout = ms

        def on(self, _event, _cb):
            pass

        def goto(self, target_url, wait_until=None):
            self.url = target_url

        def click(self, selector, **kwargs):
            raise TimeoutError("not found")

        def locator(self, selector):
            class _Loc:
                @property
                def first(self):
                    return self

                def scroll_into_view_if_needed(self, timeout=None):
                    raise TimeoutError("not visible")

                def click(self, **kwargs):
                    raise TimeoutError("not found")

            return _Loc()

        def get_by_text(self, *_args, **_kwargs):
            class _Loc:
                @property
                def first(self):
                    return self

                def click(self, **kwargs):
                    raise TimeoutError("no text")

            return _Loc()

        def evaluate(self, *_args, **_kwargs):
            return False

        def screenshot(self):
            return b"fake"

        def content(self):
            return "<html></html>"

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

    import sys
    import types

    fake_mod = types.ModuleType("playwright.sync_api")
    fake_mod.sync_playwright = lambda: _FakeCM()
    fake_mod.TimeoutError = TimeoutError
    pkg = types.ModuleType("playwright")
    pkg.sync_api = fake_mod
    monkeypatch.setitem(sys.modules, "playwright", pkg)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake_mod)
    monkeypatch.setattr(execution_service, "build_url_policy", _allow_all_policy)

    start = time.monotonic()
    result = execution_service._execute_steps_with_playwright(
        url="http://example.test/page",
        browser_type="chrome",
        steps=[{"action": "click", "selector": "#nonexistent", "description": "点击 不存在"}],
    )
    elapsed = time.monotonic() - start

    assert result["status"] == "failed"
    assert result["failed_steps"] == 1
    step = result["steps"][0]
    assert step["status"] == "failed"
    assert "点击失败" in step["error"]
    assert "#nonexistent" in step["error"]
    assert step["duration"] < 1.0
    assert elapsed < 3.0


def test_retry_attempts_respect_budget(monkeypatch):
    """外层重试不再无限制叠加：每次尝试受单步预算约束，attempt 摘要完整记录。"""
    calls = {"n": 0}

    def fake_execute(**kwargs):
        calls["n"] += 1
        return {
            "status": "failed",
            "total_steps": 1,
            "passed_steps": 0,
            "failed_steps": 1,
            "error": "步骤 1 (click) 失败: 点击失败",
            "steps": [{"step": 1, "action": "click", "status": "failed", "duration": 0.3, "error": "点击失败"}],
            "screenshots": [],
            "final_url": kwargs["url"],
            "errors": [],
            "trace_path": None,
        }

    monkeypatch.setattr(execution_service, "_execute_steps_with_playwright", fake_execute)
    result, attempts, final_attempt = execution_service._execute_with_retry(
        url="http://example.test/page",
        browser_type="chrome",
        steps=[{"action": "click", "selector": "#nonexistent"}],
        retry_count=1,
        retry_interval=0,
    )
    assert result["status"] == "failed"
    assert calls["n"] == 2
    assert len(attempts) == 2
    assert final_attempt == 2
    assert all(a["status"] == "failed" for a in attempts)
