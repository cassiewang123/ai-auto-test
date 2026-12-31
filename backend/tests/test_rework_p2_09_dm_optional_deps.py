"""P2-09: macOS 上 dmPython 可选依赖与缺失时明确报错。"""
from __future__ import annotations

import sys

from app.services.db_probe import probe_database_connection
from app.services.db_tester import DatabaseConfig, DatabaseTester


def _dm_config() -> DatabaseConfig:
    return DatabaseConfig(
        db_type="dm",
        host="127.0.0.1",
        port=5236,
        username="SYSDBA",
        password="secret",
        database="",
    )


def test_dm_driver_missing_has_actionable_error(monkeypatch):
    # 模拟 macOS / 未安装达梦驱动
    monkeypatch.setitem(sys.modules, "dmPython", None)
    monkeypatch.setitem(sys.modules, "sqlalchemy_dm", None)
    tester = DatabaseTester()
    try:
        tester.create_connection(_dm_config())
        raise AssertionError("expected RuntimeError")
    except RuntimeError as exc:
        msg = str(exc)
        assert "缺少达梦数据库驱动" in msg
        assert "dmPython" in msg
        assert "Windows/Linux" in msg
        assert sys.platform in msg

    result = probe_database_connection(_dm_config())
    assert result.ok is False
    assert result.error_code == "driver_missing"
    assert "达梦" in (result.error_message or "")
    assert any("Windows/Linux" in h for h in result.hints)
    assert result.elapsed_ms >= 0


def test_requirements_marker_only_installs_dm_on_win_or_linux():
    from pathlib import Path

    req = Path(__file__).resolve().parents[1] / "requirements.txt"
    lines = [ln.strip() for ln in req.read_text(encoding="utf-8").splitlines()]
    dm_lines = [ln for ln in lines if ln and not ln.startswith("#") and ("dmPython" in ln or "sqlalchemy-dm-dialect" in ln)]
    assert len(dm_lines) == 2, dm_lines
    for line in dm_lines:
        assert 'sys_platform == "win32" or sys_platform == "linux"' in line, line


def test_import_without_dm_driver_does_not_crash():
    # db_tester / db_probe 顶层导入不得依赖 dmPython
    import app.services.db_tester as db_tester_mod
    import app.services.db_probe as db_probe_mod

    assert db_tester_mod.DatabaseTester is not None
    assert db_probe_mod.probe_database_connection is not None
