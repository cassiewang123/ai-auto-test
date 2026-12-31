"""Rework P1-20 tests: escape Excel formula injection in api-cases export."""
from __future__ import annotations

import io

from openpyxl import load_workbook

from app.models.api_case_record import ApiCaseRecord


def test_api_cases_export_escapes_formula_injection(db_session, client):
    rec = ApiCaseRecord(
        group_path="+SUM(A1:A2)",
        interface_name="@cmd",
        title="=1+1",
        case_type="normal",
        method="GET",
        url=' =HYPERLINK("http://evil")',
        priority="P1",
        status="draft",
        headers={"X-Test": "ok"},
        params={},
        body=None,
        assertions=[],
        description="-2+3",
        is_active=True,
    )
    db_session.add(rec)
    db_session.commit()

    resp = client.get("/api/v1/api-cases/export")
    assert resp.status_code == 200, resp.text
    assert resp.content.startswith(b"PK")

    wb = load_workbook(io.BytesIO(resp.content))
    ws = wb.active
    headers = [c.value for c in ws[1]]
    row = list(ws[2])

    checks = {
        "分组": "'+SUM(A1:A2)",
        "关联接口": "'@cmd",
        "用例标题": "'=1+1",
        "URL": "' =HYPERLINK(\"http://evil\")",
        "说明": "'-2+3",
    }
    for col_name, expected in checks.items():
        cell = row[headers.index(col_name)]
        assert cell.value == expected, (col_name, cell.value, expected)
        assert cell.data_type == "s", (col_name, cell.data_type)
    wb.close()
