"""P2-01: 失败任务导出 Excel 摘要页包含失败原因."""
from __future__ import annotations

import io

from openpyxl import load_workbook

import app.models  # noqa: F401
from app.models.auto_test import AutoTestRun
from app.services import auto_test_service


def _summary(run: AutoTestRun) -> dict[str, str]:
    wb = load_workbook(io.BytesIO(auto_test_service.run_report_workbook(run)))
    sheet = wb["测试报告"]
    rows = {str(r[0].value): r[1].value for r in sheet.iter_rows() if r[0].value}
    wb.close()
    return rows


def _run(**kw) -> AutoTestRun:  # noqa: ANN003
    base = dict(name="r", group_path="g", source_path="/s", status="failed", report={}, summary={})
    base.update(kw)
    return AutoTestRun(**base)


def test_failed_run_summary_contains_error_message() -> None:
    rows = _summary(_run(error_message="达梦库连接失败: 192.168.0.1 timeout"))
    assert rows["失败原因"] == "达梦库连接失败: 192.168.0.1 timeout"


def test_successful_run_summary_failure_reason_is_dash() -> None:
    rows = _summary(_run(status="completed", error_message=None))
    assert rows["失败原因"] == "-"


def test_failure_reason_is_formula_injection_safe() -> None:
    rows = _summary(_run(error_message="=HYPERLINK(\"http://evil\")"))
    assert rows["失败原因"].startswith("'=")
