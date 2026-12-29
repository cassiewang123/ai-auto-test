"""Batch 3-B P0 security regression tests (C-03, C-04, C-06, C-08, H-04, H-12)."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient
from test_engine.request_builder import RequestBuilder

from app.api.v1 import server_console
from app.core.exceptions import ValidationError
from app.database import get_db
from app.main import create_app
from app.models.environment import Environment
from app.models.user import User
from app.models.webhook_config import WebhookConfig
from app.runners.script_process import run_script_in_subprocess
from app.services import ci_cd_service, notification_service
from app.services.auth_service import get_current_user
from app.services.locust_runner import LocustRunner, StressTestConfig
from app.services.security.url_policy import URLPolicy


def _make_user(user_id: str, *, superuser: bool = False) -> User:
    return User(
        id=user_id,
        username=user_id,
        email=f"{user_id}@test.local",
        hashed_password="not-used",
        is_active=True,
        is_superuser=superuser,
    )


def _client_for(db_session, current: dict[str, User]) -> TestClient:
    app = create_app()

    def override_db():
        yield db_session

    def override_user():
        return current["user"]

    app.dependency_overrides[get_db] = override_db
    app.dependency_overrides[get_current_user] = override_user
    return TestClient(app)


# ---------------------------------------------------------------------------
# [C-03] Script sandbox escape & pure-JSON IPC
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "script",
    [
        "x = ((i for i in ()).gi_frame.f_back.f_builtins)",
        "import os\nx = os.listdir('.')",
        "class Evil:\n    pass",
        "x = getattr(variables, '__class__')",
        "x = ().__class__.__mro__",
    ],
)
def test_c03_script_sandbox_blocks_escapes(script: str):
    result = run_script_in_subprocess(
        script, {"variables": {}}, timeout_seconds=5
    )
    assert result["success"] is False
    assert "security check failed" in result["error"].lower()


def test_c03_script_type_cannot_define_classes_and_ipc_is_json_safe():
    res_class = run_script_in_subprocess(
        "Evil = type('Evil', (), {})", {"variables": {}}, timeout_seconds=5
    )
    assert res_class["success"] is False
    assert "TypeError" in res_class["error"]

    res_ok = run_script_in_subprocess(
        "variables['items'] = [1, 2, {'ok': True}]",
        {"variables": {}},
        timeout_seconds=5,
    )
    assert res_ok["success"] is True
    assert res_ok["variables"]["items"] == [1, 2, {"ok": True}]
    # Pure JSON round-trip stringifies non-JSON objects instead of pickling them
    res_non_json = run_script_in_subprocess(
        "variables['s'] = {1, 2}", {"variables": {}}, timeout_seconds=5
    )
    assert res_non_json["success"] is True
    assert isinstance(res_non_json["variables"]["s"], str)


# ---------------------------------------------------------------------------
# [C-04] Locust script generation code injection
# ---------------------------------------------------------------------------
def test_c04_locust_rejects_method_and_newline_url_injection():
    runner = LocustRunner()
    config = StressTestConfig(users=5, spawn_rate=1, duration=10)

    with pytest.raises(ValueError):
        runner.generate_locust_file(
            [{"name": "bad", "method": "GET; import os", "url": "/ok"}],
            config,
        )

    with pytest.raises(ValueError):
        runner.generate_locust_file(
            [{"name": "bad", "method": "GET", "url": "/ok\nimport os"}],
            config,
        )

    script = runner.generate_locust_file(
        [
            {"name": "class", "method": "GET", "url": "/a"},
            {"name": "class", "method": "POST", "url": "/b", "body": {"k": "v"}},
        ],
        config,
    )
    assert "# GET" not in script
    assert "self.client.request(" in script
    assert "def task_class(" in script
    assert "def task_class_2(" in script
    compile(script, "<locustfile>", "exec")


# ---------------------------------------------------------------------------
# [C-06] import_api / capture SSRF, CERT_NONE removal & import authz
# ---------------------------------------------------------------------------
def test_c06_import_and_capture_block_file_and_metadata(db_session):
    capture_src = (
        Path(__file__).resolve().parents[1] / "app" / "api" / "v1" / "capture.py"
    ).read_text(encoding="utf-8")
    assert "CERT_NONE" not in capture_src
    assert "urllib.request" not in capture_src

    outsider = _make_user("c06-outsider")
    db_session.add(outsider)
    db_session.commit()
    current = {"user": outsider}

    with _client_for(db_session, current) as client:
        for bad_url in (
            "file:///etc/passwd",
            "http://169.254.169.254/latest/meta-data/",
        ):
            r_prev = client.post("/api/v1/import/preview", json={"url": bad_url})
            assert r_prev.status_code == 200
            assert "error" in r_prev.json()["data"]
            assert "URL 策略拒绝" in r_prev.json()["data"]["error"]

            r_scan = client.post("/api/v1/capture/scan", json={"url": bad_url})
            assert r_scan.status_code == 200
            assert "error" in r_scan.json()["data"]
            assert "URL 策略拒绝" in r_scan.json()["data"]["error"]

        # Non-member cannot import captured endpoints into arbitrary project
        r_imp = client.post(
            "/api/v1/capture/import",
            json={
                "project_id": "someone-elses-project",
                "endpoints": [{"method": "GET", "url": "https://example.com/a"}],
            },
        )
        assert r_imp.status_code == 403


# ---------------------------------------------------------------------------
# [C-08] + [H-04] + [H-12] URLPolicy, RequestBuilder fail-closed & redirect strip
# ---------------------------------------------------------------------------
def test_h04_url_policy_normalizes_domains_and_blocks_mapped_ipv6_cgnat():
    strict = URLPolicy(
        allow_private=False,
        blocked_domains=["Example.COM."],
    )
    assert strict.validate("https://example.com/api")[0] is False
    assert strict.validate("http://[::ffff:127.0.0.1]/")[0] is False
    assert strict.validate("http://100.64.0.1/")[0] is False
    assert strict.validate("http://[::ffff:169.254.169.254]/")[0] is False

    permissive = URLPolicy(allow_private=True)
    assert permissive.validate("http://[::ffff:169.254.169.254]/")[0] is False
    assert permissive.validate("http://metadata.google.internal/")[0] is False


def test_c08_request_builder_fail_closed_and_h12_redirect_header_strip():
    builder = RequestBuilder()
    assert builder._url_policy is not None

    seen_headers: list[dict[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(request.headers))
        if str(request.url).startswith("https://origin-a.test/start"):
            return httpx.Response(
                302,
                headers={"Location": "https://origin-b.test/final"},
            )
        return httpx.Response(200, json={"ok": True})

    from app.schemas.execution import RequestDefinition

    mock_builder = RequestBuilder(transport=httpx.MockTransport(handler))
    resp = mock_builder.send(
        RequestDefinition(
            method="GET",
            url="https://origin-a.test/start",
            headers={
                "Authorization": "Bearer super-secret",
                "Cookie": "sid=xyz",
                "X-Custom": "keep",
            },
        )
    )
    assert resp.status_code == 200
    assert len(seen_headers) == 2
    assert "authorization" not in seen_headers[1]
    assert "cookie" not in seen_headers[1]
    assert seen_headers[1].get("x-custom") == "keep"


def test_h12_request_builder_streaming_size_limit():
    from app.schemas.execution import RequestDefinition

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"a" * 500)

    builder = RequestBuilder(
        transport=httpx.MockTransport(handler),
        max_response_size=128,
    )
    with pytest.raises(ValidationError, match="响应体过大"):
        builder.send(
            RequestDefinition(method="GET", url="https://example.test/big")
        )


def test_c08_webhooks_block_metadata_url(db_session):
    with pytest.raises(ValueError, match="URL 策略拒绝"):
        asyncio.run(
            notification_service.send_feishu(
                "http://169.254.169.254/latest/meta-data/",
                None,
                "t",
                "c",
            )
        )

    wh = WebhookConfig(
        name="ssrf-hook",
        url="http://169.254.169.254/hook",
        events=["test_run.completed"],
        is_active=True,
    )
    db_session.add(wh)
    db_session.commit()
    results = ci_cd_service.send_webhook(
        db_session, "test_run.completed", {"run_id": "1"}
    )
    assert len(results) == 1
    assert results[0]["success"] is False
    assert "URL 策略拒绝" in results[0]["error"]


def test_c08_server_console_superuser_and_no_private_override(
    db_session, monkeypatch
):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "SSH_CONSOLE_ENABLED", True)
    monkeypatch.setattr(get_settings(), "URL_ALLOW_PRIVATE", False)

    # Client requesting allow_private=True cannot override global URL_ALLOW_PRIVATE=False
    policy = server_console._build_url_policy(allow_private=True)
    assert policy.allow_private is False

    normal = _make_user("c08-normal")
    db_session.add(normal)
    db_session.commit()
    current = {"user": normal}

    with _client_for(db_session, current) as client:
        assert (
            client.post(
                "/api/v1/tools/ssh/test",
                json={
                    "host": "example.com",
                    "port": 22,
                    "username": "u",
                    "password": "p",
                },
            ).status_code
            == 403
        )
        assert client.get("/api/v1/tools/saved-requests").status_code == 403


def test_c08_environments_restrict_allow_private_to_superuser(db_session):
    normal = _make_user("c08-env-normal")
    env = Environment(
        id="c08-env-public",
        name="public-env",
        base_url="https://api.example.com",
        variables={},
        allow_private=False,
    )
    db_session.add_all([normal, env])
    db_session.commit()
    current = {"user": normal}

    with _client_for(db_session, current) as client:
        assert (
            client.post(
                "/api/v1/environments",
                json={
                    "name": "priv",
                    "base_url": "https://api.example.com",
                    "allow_private": True,
                },
            ).status_code
            == 403
        )
        assert (
            client.put(
                f"/api/v1/environments/{env.id}",
                json={"allow_private": True},
            ).status_code
            == 403
        )
