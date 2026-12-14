"""URL 解析规则测试：绝对地址不得重复拼接环境 base_url."""

from __future__ import annotations

import pytest

from app.services.url_resolver import (
    looks_like_absolute_url,
    render_placeholders,
    resolve_request_url,
    starts_with_placeholder,
)


def test_relative_path_is_joined_to_base_url():
    assert (
        resolve_request_url("/api/orders", "http://api.test:8080")
        == "http://api.test:8080/api/orders"
    )


def test_absolute_url_is_not_prefixed_again():
    url = "http://other.test:9000/custom/v1/add"
    assert resolve_request_url(url, "http://api.test:8080") == url


def test_template_variable_holding_absolute_url_is_not_prefixed():
    """{{baseUrl}} 自带完整地址时，不能再拼环境 base_url（会得到两个域名）。"""
    variables = {"baseUrl": "http://192.168.120.82:9002/swgdimapgateway/swgd-custom-phandbook"}
    resolved = resolve_request_url(
        "{{baseUrl}}/v1/noHead/add",
        "http://192.168.120.82:9002/swgdimapgateway/swgd-imap-component",
        variables,
    )
    assert resolved == (
        "http://192.168.120.82:9002/swgdimapgateway/swgd-custom-phandbook/v1/noHead/add"
    )
    assert resolved.count("http://") == 1


def test_template_variable_with_relative_value_uses_base_url():
    variables = {"baseUrl": "/gateway/direct/swgd-paradb"}
    resolved = resolve_request_url(
        "{{baseUrl}}/api/table/query",
        "http://api.test:8080",
        variables,
    )
    assert resolved == (
        "http://api.test:8080/gateway/direct/swgd-paradb/api/table/query"
    )
    assert resolved.count("http://") == 1


def test_unresolved_placeholder_is_not_prefixed_with_base_url():
    """变量没解析出来时不要拼接，否则会拼出 host/http://... 的双前缀。

    正确做法是让请求明显失败（占位符残留），而不是生成一个看似合法却
    无法路由的地址。
    """
    resolved = resolve_request_url(
        "{{unknownBase}}/api/x", "http://api.test:8080", {}
    )
    assert resolved == "{{unknownBase}}/api/x"
    assert "api.test" not in resolved


def test_placeholder_rendered_to_absolute_url_not_prefixed():
    """回归: {{baseUrlimg}} 为完整地址时不得再拼环境 base_url。"""
    variables = {"baseUrlimg": "http://192.168.125.43:8765/imgdoption"}
    resolved = resolve_request_url(
        "{{baseUrlimg}}/AutomobileParts/getDetailBypartNo",
        "http://192.168.120.82:9002/swgdimapgateway",
        variables,
    )
    assert resolved == (
        "http://192.168.125.43:8765/imgdoption/AutomobileParts/getDetailBypartNo"
    )
    assert "120.82" not in resolved


def test_no_base_url_keeps_relative_url():
    assert resolve_request_url("/api/x", None) == "/api/x"


@pytest.mark.parametrize(
    "value, expected",
    [
        ("http://a.test/x", True),
        ("HTTPS://a.test/x", True),
        ("  http://a.test/x", True),
        ("/api/x", False),
        ("{{baseUrl}}/x", False),
        ("", False),
        (None, False),
    ],
)
def test_looks_like_absolute_url(value, expected):
    assert looks_like_absolute_url(value) is expected


def test_starts_with_placeholder():
    assert starts_with_placeholder("{{baseUrl}}/x") is True
    assert starts_with_placeholder("  {{ baseUrl }}/x") is True
    assert starts_with_placeholder("/api/{{id}}") is False
    assert starts_with_placeholder("http://a.test/{{id}}") is False


def test_render_placeholders_only_replaces_known_names():
    rendered = render_placeholders(
        "{{host}}/api/{{missing}}",
        {"host": "http://a.test"},
    )
    assert rendered == "http://a.test/api/{{missing}}"
