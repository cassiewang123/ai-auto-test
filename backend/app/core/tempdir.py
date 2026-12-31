"""临时目录兜底：保证 tempfile 用的目录真实存在且可写。

踩过的坑：后端若从会话型宿主（如 DSH 会话）启动，会继承会话的 TEMP/TMP，
会话结束后该目录被清理。``tempfile.gettempdir()`` 已经缓存了那个已删除的
路径，随后 openpyxl 导出 xlsx 时 ``NamedTemporaryFile`` 会抛
``FileNotFoundError``（``...\\Temp\\dsh-xxx\\openpyxl.xxx``），接口 500。

``scripts/start-detached.ps1`` 已经把子进程 TEMP 固定到 ``.runtime/temp``，
但是别的启动方式（直接 ``python backend/run_server.py``）还是可能踩到。
这里在应用启动时再做一层兜底：当前临时目录不可用时，回退到项目内
``.runtime/temp`` 并同时更新 ``tempfile.tempdir`` 与 TEMP/TMP 环境变量。
"""
from __future__ import annotations

import os
import tempfile
import time
from pathlib import Path

_PROBE_PREFIX = "airetest-tempdir-probe-"
_PROBE_CACHE_TTL_SECONDS = 60.0
_last_verified_dir: str | None = None
_last_verified_at: float = 0.0


def _is_usable(path: str | None) -> bool:
    """Return True when *path* exists and a temp file can be created in it."""
    if not path:
        return False
    try:
        if not os.path.isdir(path):
            return False
        fd, probe = tempfile.mkstemp(prefix=_PROBE_PREFIX, dir=path)
        try:
            os.close(fd)
        finally:
            try:
                os.unlink(probe)
            except OSError:
                pass
        return True
    except OSError:
        return False


def _fallback_dir() -> Path:
    """Project-local fallback: ``<repo>/.runtime/temp``.

    ``app/core/tempdir.py`` -> repo root is three levels up from this file.
    """
    repo_root = Path(__file__).resolve().parents[3]
    return repo_root / ".runtime" / "temp"


def ensure_usable_tempdir() -> str | None:
    """Make sure tempfile has a usable directory; return the directory used.

    Caches a successful probe for ``_PROBE_CACHE_TTL_SECONDS`` so hot HTTP
    requests avoid calling ``mkstemp``/``unlink`` synchronously on every call.
    Still checks ``os.path.isdir`` and re-probes immediately if the directory
    vanishes or the TTL expires.
    """
    global _last_verified_dir, _last_verified_at

    current = tempfile.gettempdir()
    now = time.monotonic()
    if (
        _last_verified_dir == current
        and (now - _last_verified_at) < _PROBE_CACHE_TTL_SECONDS
        and os.path.isdir(current)
    ):
        return current

    if _is_usable(current):
        _last_verified_dir = current
        _last_verified_at = now
        return current

    fallback = _fallback_dir()
    try:
        fallback.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    if not _is_usable(str(fallback)):
        return None

    tempfile.tempdir = str(fallback)
    os.environ["TEMP"] = str(fallback)
    os.environ["TMP"] = str(fallback)
    _last_verified_dir = str(fallback)
    _last_verified_at = now
    return str(fallback)
