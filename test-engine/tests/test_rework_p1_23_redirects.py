"""Rework P1-23 tests: preserve method and body on 307/308 redirects."""
from __future__ import annotations

import json

import httpx
import pytest

from app.schemas.execution import RequestDefinition
from test_engine.request_builder import RequestBuilder


@pytest.mark.parametrize("code", [307, 308])
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH"])
def test_307_308_preserve_method_and_json_body(code: int, method: str) -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(code, headers={"Location": "/target?from=redir"})
        raw = request.content.decode("utf-8") if request.content else ""
        seen.append({
            "method": request.method,
            "query": dict(request.url.params),
            "body": json.loads(raw) if raw else None,
            "content_type": request.headers.get("content-type", ""),
        })
        return httpx.Response(200, json=seen[-1])

    rb = RequestBuilder(transport=httpx.MockTransport(handler))
    resp = rb.send(
        RequestDefinition(
            method=method,
            url="https://api.test/start",
            headers={"Content-Type": "application/json"},
            body={"amount": 500, "note": "keep-me"},
        )
    )
    assert resp.status_code == 200
    assert seen == [
        {
            "method": method,
            "query": {"from": "redir"},
            "body": {"amount": 500, "note": "keep-me"},
            "content_type": "application/json",
        }
    ]


@pytest.mark.parametrize("code", [307, 308])
def test_307_308_preserve_form_data(code: int) -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/form":
            return httpx.Response(code, headers={"Location": "/echo"})
        seen.append({
            "method": request.method,
            "body": request.content.decode("utf-8"),
            "content_type": request.headers.get("content-type", ""),
        })
        return httpx.Response(200, json={"ok": True})

    rb = RequestBuilder(transport=httpx.MockTransport(handler))
    resp = rb.send(
        RequestDefinition(
            method="POST",
            url="https://api.test/form",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            body={"a": "1", "b": "2"},
        )
    )
    assert resp.status_code == 200
    assert seen[0]["method"] == "POST"
    assert "a=1" in seen[0]["body"] and "b=2" in seen[0]["body"]
    assert "application/x-www-form-urlencoded" in seen[0]["content_type"]


@pytest.mark.parametrize("code", [302, 303])
def test_post_302_303_rewrite_to_get_and_strip_body(code: int) -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/start":
            return httpx.Response(code, headers={"Location": "/target"})
        seen.append({
            "method": request.method,
            "content": request.content,
            "content_type": request.headers.get("content-type"),
        })
        return httpx.Response(200, json={"ok": True})

    rb = RequestBuilder(transport=httpx.MockTransport(handler))
    resp = rb.send(
        RequestDefinition(
            method="POST",
            url="https://api.test/start",
            headers={"Content-Type": "application/json"},
            body={"amount": 500},
        )
    )
    assert resp.status_code == 200
    assert seen == [{"method": "GET", "content": b"", "content_type": None}]


def test_cross_origin_307_preserves_body_but_strips_sensitive_headers() -> None:
    seen: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "a.example.com":
            return httpx.Response(307, headers={"Location": "https://b.example.com/echo"})
        seen.append({
            "method": request.method,
            "body": json.loads(request.content.decode("utf-8")),
            "auth": request.headers.get("authorization"),
            "cookie": request.headers.get("cookie"),
        })
        return httpx.Response(200, json={"ok": True})

    rb = RequestBuilder(transport=httpx.MockTransport(handler))
    resp = rb.send(
        RequestDefinition(
            method="POST",
            url="https://a.example.com/start",
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer secret",
                "Cookie": "sid=xyz",
            },
            body={"amount": 500},
        )
    )
    assert resp.status_code == 200
    assert seen == [
        {"method": "POST", "body": {"amount": 500}, "auth": None, "cookie": None}
    ]
