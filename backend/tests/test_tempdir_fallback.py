"""Tempfile fallback tests: 会话 TEMP 被清理时导出 xlsx 不能 500."""
from __future__ import annotations

import os
import tempfile

from app.core.tempdir import ensure_usable_tempdir, _is_usable


def test_is_usable_true_for_existing_dir(tmp_path):
    assert _is_usable(str(tmp_path)) is True


def test_is_usable_false_for_missing_dir(tmp_path):
    assert _is_usable(str(tmp_path / "does-not-exist")) is False


def test_ensure_usable_tempdir_switches_to_fallback(monkeypatch, tmp_path):
    """Simulate a stale TEMP (deleted session dir) and check the fallback."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "deleted-session-temp"))
    monkeypatch.setenv("TEMP", str(tmp_path / "deleted-session-temp"))
    monkeypatch.setenv("TMP", str(tmp_path / "deleted-session-temp"))
    fallback = tmp_path / "runtime-temp"
    monkeypatch.setattr(
        "app.core.tempdir._fallback_dir", lambda: fallback
    )

    result = ensure_usable_tempdir()

    assert result == str(fallback)
    assert tempfile.tempdir == str(fallback)
    assert os.environ["TEMP"] == str(fallback)
    assert os.environ["TMP"] == str(fallback)
    # The fallback directory is usable afterwards (openpyxl style NamedTemporaryFile)
    from tempfile import NamedTemporaryFile

    with NamedTemporaryFile(delete=False) as handle:
        handle.write(b"ok")
        written = handle.name
    assert os.path.exists(written)
    os.unlink(written)


def test_ensure_usable_tempdir_keeps_working_dir(monkeypatch, tmp_path):
    """A healthy temp dir is left alone."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setenv("TEMP", str(tmp_path))
    called = {"fallback": False}

    def _boom():
        called["fallback"] = True
        raise AssertionError("fallback should not be used")

    monkeypatch.setattr("app.core.tempdir._fallback_dir", _boom)

    assert ensure_usable_tempdir() == str(tmp_path)
    assert called["fallback"] is False
