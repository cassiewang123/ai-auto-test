"""URL 出站策略：防止 SSRF 攻击.

对用户提供的 URL 执行出站安全校验：
    1. 仅允许 http/https 协议（拒绝 file://、ftp:// 等）
    2. 域名白名单 / 黑名单过滤
    3. DNS 解析后检查目标 IP，默认拒绝私有 / 环回 / 链路本地 / 组播地址
    4. 始终拒绝云元数据地址 169.254.169.254

开发环境可通过 ``allow_private=True`` 放行私有地址（如 127.0.0.1）。
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse, urlsplit

import httpx

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_METADATA_HOSTS = frozenset({"metadata.google.internal", "metadata.goog"})
_METADATA_IPS = frozenset({"169.254.169.254", "fd00:ec2::254"})
_SENSITIVE_REDIRECT_HEADERS = frozenset(
    {"authorization", "cookie", "proxy-authorization"}
)


def resolve_allow_private(
    environment_allow_private: bool | None,
    default: bool = False,
) -> bool:
    """合并全局开关与环境级开关.

    环境勾选“允许内网”即可放行该环境的私有地址；全局
    ``URL_ALLOW_PRIVATE`` 仍可作为临时总开关（用于没有选择环境的临时调试）。
    """
    return bool(default or environment_allow_private)


def _normalize_domain(value: str) -> str:
    return value.strip().lower().rstrip(".")


def _origin(url: str) -> tuple[str, str, int]:
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower().rstrip(".")
    port = parts.port or (443 if scheme == "https" else 80)
    return (scheme, host, port)


def _strip_sensitive_headers(headers: dict[str, str]) -> dict[str, str]:
    return {
        k: v
        for k, v in headers.items()
        if k.lower() not in _SENSITIVE_REDIRECT_HEADERS
    }


class URLPolicy:
    """URL 出站安全策略校验器."""

    # 云元数据地址（始终拒绝，即使 allow_private=True）
    _CLOUD_METADATA_IP = "169.254.169.254"

    def __init__(
        self,
        allow_private: bool = False,
        allowed_domains: list[str] | None = None,
        blocked_domains: list[str] | None = None,
    ):
        self.allow_private = allow_private
        self.allowed_domains = [
            _normalize_domain(d) for d in (allowed_domains or []) if d.strip()
        ]
        self.blocked_domains = [
            _normalize_domain(d) for d in (blocked_domains or []) if d.strip()
        ]

    def validate(self, url: str) -> tuple[bool, str]:
        """校验 URL 是否允许访问.

        Returns:
            (是否允许, 原因)。允许时原因为 "OK"。
        """
        # 1. 解析 URL
        parsed = urlparse(url)
        # 2. 仅允许 http/https
        if parsed.scheme.lower() not in ("http", "https"):
            return False, f"不允许的协议: {parsed.scheme}"
        # 3. 获取并规范化主机名
        raw_hostname = parsed.hostname
        if not raw_hostname:
            return False, "无效的 URL"
        hostname = _normalize_domain(raw_hostname)
        if hostname in _METADATA_HOSTS:
            return False, "不允许访问云元数据地址"
        # 4. 检查域名白/黑名单
        if self.allowed_domains and hostname not in self.allowed_domains:
            return False, f"域名不在白名单中: {hostname}"
        if hostname in self.blocked_domains:
            return False, f"域名在黑名单中: {hostname}"
        # 5. DNS 解析后检查 IP
        try:
            ips = socket.getaddrinfo(hostname, None)
            for _family, _, _, _, sockaddr in ips:
                raw_ip = str(sockaddr[0]).split("%", 1)[0]
                ip = ipaddress.ip_address(raw_ip)
                if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
                    ip = ip.ipv4_mapped
                # 6. 始终拒绝云元数据地址（即使 allow_private=True）
                if str(ip) in _METADATA_IPS:
                    return False, "不允许访问云元数据地址"
                # 7. 默认拒绝 loopback/link-local/multicast/私有/保留/未指定/CGNAT 地址
                if not self.allow_private and (
                    ip.is_loopback
                    or ip.is_link_local
                    or ip.is_multicast
                    or ip.is_private
                    or ip.is_reserved
                    or ip.is_unspecified
                    or (isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT_NETWORK)
                ):
                    return (
                        False,
                        f"不允许的目标地址: {ip} "
                        f"(私有/环回/链路本地/组播/保留)。"
                        f"请在「环境管理」中开启该环境的「允许访问内网地址」，"
                        f"并在执行时选中该环境；临时全局放行可在 .env 设置 "
                        f"URL_ALLOW_PRIVATE=true 后重启后端",
                    )
        except socket.gaierror:
            return False, f"DNS 解析失败: {hostname}"
        return True, "OK"


def build_url_policy(environment_allow_private: bool | None = None) -> URLPolicy:
    """Build URLPolicy from global settings plus optional environment override."""
    from app.config import get_settings

    settings = get_settings()
    allowed = [d.strip() for d in settings.URL_ALLOWED_DOMAINS.split(",") if d.strip()]
    blocked = [d.strip() for d in settings.URL_BLOCKED_DOMAINS.split(",") if d.strip()]
    return URLPolicy(
        allow_private=resolve_allow_private(
            environment_allow_private, settings.URL_ALLOW_PRIVATE
        ),
        allowed_domains=allowed,
        blocked_domains=blocked,
    )


def fetch_url_bytes(
    url: str,
    *,
    timeout: float = 15.0,
    max_bytes: int | None = None,
    headers: dict[str, str] | None = None,
    max_redirects: int = 5,
    url_policy: URLPolicy | None = None,
) -> tuple[bytes, str]:
    """Fetch HTTP(S) content safely with URLPolicy, TLS verify, redirects & size cap."""
    from app.config import get_settings

    policy = url_policy or build_url_policy()
    limit = max_bytes if max_bytes is not None else get_settings().URL_MAX_RESPONSE_SIZE
    current_url = url
    req_headers = dict(headers or {})

    with httpx.Client(timeout=timeout, follow_redirects=False, verify=True) as client:
        for hop in range(max_redirects + 1):
            ok, reason = policy.validate(current_url)
            if not ok:
                raise ValueError(f"URL 策略拒绝: {reason}")
            with client.stream("GET", current_url, headers=req_headers) as resp:
                if resp.is_redirect:
                    if hop >= max_redirects:
                        raise ValueError("重定向次数超过上限")
                    location = resp.headers.get("location")
                    if not location:
                        raise ValueError("重定向响应缺少 Location 头")
                    next_url = str(httpx.URL(current_url).join(location))
                    if _origin(next_url) != _origin(current_url):
                        req_headers = _strip_sensitive_headers(req_headers)
                    current_url = next_url
                    continue
                resp.raise_for_status()
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_bytes():
                    total += len(chunk)
                    if total > limit:
                        raise ValueError(f"响应体过大: 超过上限 {limit} bytes")
                    chunks.append(chunk)
                return b"".join(chunks), current_url
    raise ValueError("重定向次数超过上限")
