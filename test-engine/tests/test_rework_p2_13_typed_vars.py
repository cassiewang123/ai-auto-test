"""P2-13: JSON Body 变量替换保留数值/布尔类型，未解析变量策略与 URL 一致。"""
from __future__ import annotations

import json

import httpx
import pytest

from app.core.exceptions import ValidationError
from app.schemas.execution import RequestDefinition
from test_engine.request_builder import RequestBuilder


def _make_builder(handler):
    return RequestBuilder(transport=httpx.MockTransport(handler))


def test_full_placeholder_preserves_int_float_bool_types():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True})

    _make_builder(handler).send(
        RequestDefinition(
            method="POST",
            url="https://api.test/echo",
            body={
                "qty": "{{qty}}",
                "price": "{{price}}",
                "enabled": "{{enabled}}",
                "qty_spaced": "  {{qty}}  ",
                "label": "id-{{qty}}",
                "nested": {"count": "{{qty}}", "mixed": "qty={{qty}}-x"},
                "items": ["{{qty}}", "item-{{qty}}"],
            },
        ),
        variables={"qty": 5, "price": 9.9, "enabled": True},
    )
    body = captured["body"]
    assert body["qty"] == 5 and isinstance(body["qty"], int)
    assert body["price"] == 9.9 and isinstance(body["price"], float)
    assert body["enabled"] is True
    assert body["qty_spaced"] == 5 and isinstance(body["qty_spaced"], int)
    assert body["label"] == "id-5"
    assert body["nested"]["count"] == 5 and isinstance(body["nested"]["count"], int)
    assert body["nested"]["mixed"] == "qty=5-x"
    assert body["items"] == [5, "item-5"]


def test_string_variable_still_renders_string_in_body():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"ok": True})

    _make_builder(handler).send(
        RequestDefinition(
            method="POST",
            url="https://api.test/echo",
            body={"qty": "{{qty}}", "label": "id-{{qty}}"},
        ),
        variables={"qty": "5"},
    )
    assert captured["body"] == {"qty": "5", "label": "id-5"}


def test_unresolved_body_variable_fails_with_missing_name():
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"ok": True})

    with pytest.raises(ValidationError, match=r"Body 中存在未解析变量: \{\{MISSING\}\}"):
        _make_builder(handler).send(
            RequestDefinition(
                method="POST",
                url="https://api.test/echo",
                body={"a": "{{MISSING}}", "nested": {"b": "prefix-{{ALSO_MISSING}}"}},
            )
        )
    assert called is False


def test_unresolved_params_variable_fails_with_missing_name():
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"ok": True})

    with pytest.raises(ValidationError, match=r"查询参数 中存在未解析变量: \{\{page\}\}"):
        _make_builder(handler).send(
            RequestDefinition(
                method="GET",
                url="https://api.test/echo",
                params={"p": "{{page}}"},
            )
        )
    assert called is False


def test_body_none_value_is_not_rendered_as_none_but_fails_unresolved():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    with pytest.raises(ValidationError, match=r"Body 中存在未解析变量: \{\{token\}\}"):
        _make_builder(handler).send(
            RequestDefinition(
                method="POST",
                url="https://api.test/echo",
                body={"token": "{{token}}"},
            ),
            variables={"token": None},
        )


def test_unresolved_form_body_variable_fails():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    with pytest.raises(ValidationError, match=r"Body 中存在未解析变量: \{\{code\}\}"):
        _make_builder(handler).send(
            RequestDefinition(
                method="POST",
                url="https://api.test/form",
                headers={"Content-Type": "application/x-www-form-urlencoded"},
                body={"field": "{{code}}"},
            )
        )
