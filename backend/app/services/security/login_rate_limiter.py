"""Thread-safe in-memory login failure rate limiter and temporary lockout."""
from __future__ import annotations

import math
import threading
import time
from collections import deque
from collections.abc import Callable

from fastapi import Request

from app.config import get_settings
from app.core.exceptions import TooManyRequestsError

_MAX_TRACKED_KEYS = 10_000


class LoginRateLimiter:
    """Rate-limit failed login attempts by (client_ip, username) and client_ip."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._account_failures: dict[tuple[str, str], deque[float]] = {}
        self._account_locks: dict[tuple[str, str], float] = {}
        self._ip_failures: dict[str, deque[float]] = {}
        self._ip_locks: dict[str, float] = {}

    @staticmethod
    def _normalize_username(username: str) -> str:
        return (username or "").strip().lower()

    @staticmethod
    def _prune_window(events: deque[float], cutoff: float) -> None:
        while events and events[0] <= cutoff:
            events.popleft()

    def _prune_stale_entries(
        self, now: float, account_window: float, ip_window: float
    ) -> None:
        if (
            len(self._account_failures) <= _MAX_TRACKED_KEYS
            and len(self._ip_failures) <= _MAX_TRACKED_KEYS
            and len(self._account_locks) <= _MAX_TRACKED_KEYS
            and len(self._ip_locks) <= _MAX_TRACKED_KEYS
        ):
            return
        account_cutoff = now - account_window
        for key in list(self._account_failures):
            q = self._account_failures[key]
            self._prune_window(q, account_cutoff)
            if not q:
                del self._account_failures[key]
        for key in list(self._account_locks):
            if self._account_locks[key] <= now:
                del self._account_locks[key]
        ip_cutoff = now - ip_window
        for ip in list(self._ip_failures):
            q = self._ip_failures[ip]
            self._prune_window(q, ip_cutoff)
            if not q:
                del self._ip_failures[ip]
        for ip in list(self._ip_locks):
            if self._ip_locks[ip] <= now:
                del self._ip_locks[ip]

    def check_allowed(self, client_ip: str, username: str) -> None:
        settings = get_settings()
        if not settings.LOGIN_RATE_LIMIT_ENABLED:
            return
        ip = client_ip or "unknown"
        key = (ip, self._normalize_username(username))
        now = self._clock()
        with self._lock:
            self._prune_stale_entries(
                now,
                float(settings.LOGIN_FAILURE_WINDOW_SECONDS),
                float(settings.LOGIN_IP_WINDOW_SECONDS),
            )
            ip_until = self._ip_locks.get(ip)
            if ip_until is not None:
                if ip_until > now:
                    retry_after = max(1, math.ceil(ip_until - now))
                    raise TooManyRequestsError(
                        f"登录失败次数过多，请 {retry_after} 秒后再试",
                        retry_after=retry_after,
                    )
                del self._ip_locks[ip]

            account_until = self._account_locks.get(key)
            if account_until is not None:
                if account_until > now:
                    retry_after = max(1, math.ceil(account_until - now))
                    raise TooManyRequestsError(
                        f"登录失败次数过多，请 {retry_after} 秒后再试",
                        retry_after=retry_after,
                    )
                del self._account_locks[key]

    def record_failure(self, client_ip: str, username: str) -> None:
        settings = get_settings()
        if not settings.LOGIN_RATE_LIMIT_ENABLED:
            return
        ip = client_ip or "unknown"
        key = (ip, self._normalize_username(username))
        now = self._clock()
        account_window = float(settings.LOGIN_FAILURE_WINDOW_SECONDS)
        ip_window = float(settings.LOGIN_IP_WINDOW_SECONDS)
        lockout = float(settings.LOGIN_LOCKOUT_SECONDS)

        with self._lock:
            self._prune_stale_entries(now, account_window, ip_window)

            acc_q = self._account_failures.setdefault(key, deque())
            self._prune_window(acc_q, now - account_window)
            acc_q.append(now)
            if len(acc_q) >= settings.LOGIN_MAX_FAILED_ATTEMPTS:
                self._account_locks[key] = now + lockout
                self._account_failures.pop(key, None)

            ip_q = self._ip_failures.setdefault(ip, deque())
            self._prune_window(ip_q, now - ip_window)
            ip_q.append(now)
            if len(ip_q) >= settings.LOGIN_IP_MAX_FAILED_ATTEMPTS:
                self._ip_locks[ip] = now + lockout
                self._ip_failures.pop(ip, None)

    def record_success(self, client_ip: str, username: str) -> None:
        ip = client_ip or "unknown"
        key = (ip, self._normalize_username(username))
        with self._lock:
            self._account_failures.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._account_failures.clear()
            self._account_locks.clear()
            self._ip_failures.clear()
            self._ip_locks.clear()


login_rate_limiter = LoginRateLimiter()


def reset_login_rate_limiter() -> None:
    """Clear all in-memory login failure and lockout state."""
    login_rate_limiter.reset()


def extract_client_ip(request: Request) -> str:
    """Return the direct client socket IP without trusting spoofable X-Forwarded-For."""
    return (request.client.host if request.client else "") or "unknown"
