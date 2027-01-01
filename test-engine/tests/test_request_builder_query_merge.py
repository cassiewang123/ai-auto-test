"""回归测试：URL 自带 query 不得被 params={} 或 params={...} 吞掉。

根因：httpx.Client 只要收到 params（哪怕是空 dict {}）就会整体替换 URL 的 query string。
修复：在 RequestBuilder.send 内把渲染后的 params 合并进 URL query，
不再向 httpx 传 params=；params 覆盖 URL 同名键、保留重复键/多值、
未解析变量（URL query + params）统一按「查询参数」报错。
"""
from __future__ import annotations

from urllib.parse import parse_qsl, urlsplit

import httpx
import pytest

from app.core.exceptions import ValidationError
from app.schemas.execution import RequestDefinition
from test_engine.request_builder import RequestBuilder


def make_builder(handler, url_policy=None) -> RequestBuilder:
    return RequestBuilder(
        transport=httpx.MockTransport(handler),
        url_policy=url_policy,
    )


def query_pairs(url: str) -> list[tuple[str, str]]:
    return parse_qsl(urlsplit(url).query, keep_blank_values=True)


def query_dict(url: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for k, v in query_pairs(url):
        out.setdefault(k, []).append(v)
    return out


class TestUrlQueryPreserved:
    def test_default_empty_params_does_not_strip_url_query(self):
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            return httpx.Response(200, json={"ok": True})

        request_def = RequestDefinition(
            method="GET",
            url="http://127.0.0.1:18081/echo-target?ms=100&token=abc",
            params={},
        )
        resp = make_builder(handler).send(request_def)

        assert resp.status_code == 200
        assert query_dict(captured["url"]) == {"ms": ["100"], "token": ["abc"]}
        # 写回的 request_def.url 就是实际发出的 URL，params 不再重复追加
        assert request_def.url == captured["url"]
        assert request_def.params == {}

    def test_default_none_params_also_preserves_url_query(self):
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            return httpx.Response(200, json={"ok": True})

        request_def = RequestDefinition(
            method="GET",
            url="http://127.0.0.1:18081/echo-target?ms=100&token=abc",
        )
        make_builder(handler).send(request_def)
        assert query_dict(captured["url"]) == {"ms": ["100"], "token": ["abc"]}

    def test_params_merge_with_non_conflicting_url_query(self):
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            return httpx.Response(200, json={"ok": True})

        request_def = RequestDefinition(
            method="GET",
            url="http://127.0.0.1:18081/echo-target?ms=100&keep=1",
            params={"foo": "bar"},
        )
        make_builder(handler).send(request_def)

        assert query_dict(captured["url"]) == {
            "ms": ["100"],
            "keep": ["1"],
            "foo": ["bar"],
        }
        assert request_def.url == captured["url"]

    def test_same_key_overridden_once_and_repeated_values_kept(self):
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            return httpx.Response(200, json={"ok": True})

        # URL 同名重复键被 params 覆盖；params 列表展开多值；URL 未冲突的重复键保留
        request_def = RequestDefinition(
            method="GET",
            url="http://h.test/echo?a=1&a=2&tag=u1&tag=u2&keep=x&keep=y",
            params={"a": "3", "tag": ["p1", "p2"]},
        )
        make_builder(handler).send(request_def)

        pairs = query_pairs(captured["url"])
        assert ("a", "3") in pairs
        assert ("a", "1") not in pairs and ("a", "2") not in pairs
        assert sum(1 for k, _ in pairs if k == "a") == 1
        assert query_dict(captured["url"])["tag"] == ["p1", "p2"]
        assert query_dict(captured["url"])["keep"] == ["x", "y"]

    def test_url_repeated_key_without_override_stays_repeated(self):
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            return httpx.Response(200, json={"ok": True})

        make_builder(handler).send(
            RequestDefinition(
                method="GET",
                url="http://h.test/echo?tag=a&tag=b",
                params={"foo": "bar"},
            )
        )
        assert query_dict(captured["url"])["tag"] == ["a", "b"]


class TestUnresolvedVariables:
    def test_url_query_variable_rendered_and_params_missing_reported(self):
        called = False

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal called
            called = True
            return httpx.Response(200, json={"ok": True})

        request_def = RequestDefinition(
            method="GET",
            url="http://h.test/echo?a={{qty}}",
            params={"b": "{{MISSING}}"},
        )
        with pytest.raises(ValidationError) as exc_info:
            make_builder(handler).send(request_def, {"qty": 5})

        msg = str(exc_info.value)
        assert "查询参数" in msg
        assert "{{MISSING}}" in msg
        assert "{{qty}}" not in msg
        assert not called

    def test_unresolved_variable_in_url_query_reported_as_query_param(self):
        def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
            raise AssertionError("request must not be sent")

        with pytest.raises(ValidationError, match=r"查询参数 中存在未解析变量: \{\{token\}\}"):
            make_builder(handler).send(
                RequestDefinition(
                    method="GET",
                    url="http://h.test/echo-target?a={{token}}",
                    params={},
                )
            )

    def test_url_path_variable_still_reported_as_url(self):
        def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
            raise AssertionError("request must not be sent")

        with pytest.raises(ValidationError, match=r"URL 中存在未解析变量: \{\{baseUrl\}\}"):
            make_builder(handler).send(
                RequestDefinition(method="GET", url="{{baseUrl}}/echo?a=1")
            )

    def test_unresolved_placeholder_value_not_corrupted_by_encoding(self):
        # 含空白的占位符也不能因为 percent-encoding 而漏检
        with pytest.raises(ValidationError, match=r"\{\{my_var\}\}"):
            make_builder(lambda r: httpx.Response(200)).send(
                RequestDefinition(
                    method="GET",
                    url="http://h.test/echo",
                    params={"q": "{{ my_var }}"},
                )
            )


class _RecordingPolicy:
    """记录每次 validate 调用的 URL，并可选择拒绝。"""

    def __init__(self, allow: bool = True) -> None:
        self.allow = allow
        self.urls: list[str] = []

    def validate(self, url: str) -> tuple[bool, str]:
        self.urls.append(url)
        if self.allow:
            return True, "OK"
        return False, "mock policy block"


class TestUrlPolicyAndRedirects:
    def test_url_policy_receives_merged_url(self):
        policy = _RecordingPolicy(allow=True)
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            return httpx.Response(200, json={"ok": True})

        make_builder(handler, url_policy=policy).send(
            RequestDefinition(
                method="GET",
                url="http://h.test/echo?ms=100",
                params={"foo": "bar"},
            )
        )
        assert policy.urls == ["http://h.test/echo?ms=100&foo=bar"]
        assert captured["url"] == policy.urls[0]

    def test_url_policy_rejects_merged_url_before_sending(self):
        policy = _RecordingPolicy(allow=False)
        called = False

        def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover
            nonlocal called
            called = True
            return httpx.Response(200)

        with pytest.raises(ValidationError, match="URL 策略拒绝"):
            make_builder(handler, url_policy=policy).send(
                RequestDefinition(
                    method="POST",
                    url="http://h.test/echo?ms=100",
                    params={"foo": "bar"},
                )
            )
        assert not called

    @pytest.mark.parametrize("status_code", [307, 308])
    def test_307_308_redirect_preserves_merged_query_and_body(self, status_code: int):
        """起始 query + params 合并后：Location 带 query 时以跳转目标为准；
        即便 307/308 保留 body，也不会把原 params 重复拼到 Location 上。"""
        seen: list[tuple[str, str, bytes]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = request.read()
            seen.append((request.method, str(request.url), body))
            if urlsplit(str(request.url)).path == "/start":
                return httpx.Response(
                    status_code,
                    headers={"Location": "/target?from=redir"},
                    content=b"",
                )
            return httpx.Response(200, json={"ok": True})

        request_def = RequestDefinition(
            method="POST",
            url="http://h.test/start?ms=100",
            params={"foo": "bar"},
            body={"hello": "world"},
            headers={"Content-Type": "application/json"},
        )
        resp = make_builder(handler).send(request_def)
        assert resp.status_code == 200

        assert len(seen) == 2
        first_q = query_dict(seen[0][1])
        assert first_q == {"ms": ["100"], "foo": ["bar"]}

        # 跳转到 /target?from=redir：query 来自 Location（且不被重复拼接 foo）
        second_q = query_dict(seen[1][1])
        assert second_q == {"from": ["redir"]}
        assert seen[1][0] == "POST"
        assert b"world" in seen[2 - 1][2]

    @pytest.mark.parametrize("status_code", [307, 308])
    def test_307_308_redirect_relative_path_keeps_expected_query(self, status_code: int):
        seen_urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_urls.append(str(request.url))
            if urlsplit(str(request.url)).path == "/start":
                return httpx.Response(
                    status_code,
                    headers={"Location": "/redirect307"},
                    content=b"",
                )
            return httpx.Response(200, json={"ok": True})

        resp = make_builder(handler).send(
            RequestDefinition(
                method="GET",
                url="http://h.test/start?ms=200&from=urlquery",
                params={},
            )
        )
        assert resp.status_code == 200
        assert query_dict(seen_urls[0]) == {"ms": ["200"], "from": ["urlquery"]}
        # 跳转到无 query 的新路径时，query 为新 Location 的 query（不重复叠加）
        assert query_dict(seen_urls[1]) == {}


class TestChainCallers:
    def test_reusing_rendered_url_with_same_params_does_not_double_query(self):
        """调用方若把 result.request.url 再次作为 RequestDefinition.url 传入：
        同名键由 params 覆盖，不会拼出 a=1&a=1 式的重复串。"""
        seen_urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_urls.append(str(request.url))
            return httpx.Response(200, json={"ok": True})

        builder = make_builder(handler)
        builder.send(
            RequestDefinition(
                method="GET",
                url="http://h.test/echo?a=1&keep=1",
                params={"a": "2", "b": "3"},
            )
        )
        first_url = seen_urls[0]
        builder.send(
            RequestDefinition(method="GET", url=first_url, params={"a": "2", "b": "3"})
        )
        assert seen_urls[1] == first_url
        assert query_dict(seen_urls[1]) == {"a": ["2"], "keep": ["1"], "b": ["3"]}
