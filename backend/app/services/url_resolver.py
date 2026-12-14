"""URL 解析辅助：避免绝对地址被重复拼接环境 base_url.

用例 URL 有两种写法：

1. 相对路径：``/api/orders``，需要拼接环境 ``base_url``；
2. 模板变量：``{{baseUrl}}/api/orders``，变量本身可能已经是完整地址，
   渲染后再拼接 ``base_url`` 会得到
   ``http://hostA/gw/http://hostB/api/orders`` 这类无法路由的地址。

因此判断"是否需要拼接 base_url"必须发生在变量渲染之后，且要同时识别
模板占位符与渲染结果。
"""
from __future__ import annotations

import re

_ABSOLUTE_URL_RE = re.compile(r"^\s*https?://", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"\{\{\s*\w+\s*\}\}")


def looks_like_absolute_url(url: str | None) -> bool:
    """Return whether ``url`` is already an absolute HTTP(S) address."""
    return bool(url) and bool(_ABSOLUTE_URL_RE.match(str(url)))


def starts_with_placeholder(url: str | None) -> bool:
    """Return whether ``url`` starts with a ``{{variable}}`` placeholder."""
    if not url:
        return False
    return _PLACEHOLDER_RE.match(str(url).lstrip()) is not None


def render_placeholders(url: str, variables: dict) -> str:
    """Substitute ``{{name}}`` placeholders present in ``variables``."""
    if not url:
        return url

    def _replace(match: re.Match) -> str:
        name = match.group(0)[2:-2].strip()
        return str(variables[name]) if name in variables else match.group(0)

    return _PLACEHOLDER_RE.sub(_replace, url)


def resolve_request_url(
    url: str,
    base_url: str | None,
    variables: dict | None = None,
) -> str:
    """Resolve a case URL against an environment base URL.

    只有当渲染后的地址仍然是相对路径时才拼接 ``base_url``；
    以 ``{{...}}`` 开头的模板地址先渲染，渲染结果是绝对地址就直接使用。
    """
    if not url:
        return url
    resolved = url
    if starts_with_placeholder(url) and variables:
        resolved = render_placeholders(url, variables)
    if looks_like_absolute_url(resolved):
        return resolved
    if not base_url:
        return resolved
    # 变量没解析出来（调用方漏传变量池）时不要拼接：会产生
    # "http://gw/http://host/path" 这类无法路由的地址，且极难排查
    if starts_with_placeholder(resolved):
        return resolved
    return f"{base_url.rstrip('/')}/{resolved.lstrip('/')}"
