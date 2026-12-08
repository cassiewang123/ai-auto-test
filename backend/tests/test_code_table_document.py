"""码表文档解析与取值测试。"""

from __future__ import annotations

import io

import pytest
from openpyxl import Workbook

from app.services.code_table_document import (
    is_code_like_field,
    match_value_for_field,
    parse_code_table_document,
)


def _xlsx_bytes(rows: list[list[object]], sheet: str = "码表") -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = sheet
    for row in rows:
        worksheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_parse_xlsx_extracts_columns_and_values():
    content = _xlsx_bytes(
        [
            ["申报单位编号", "申报单位名称", "关区代码"],
            ["3122260001", "上海测试报关有限公司", "2201"],
            ["3122260002", "上海测试物流有限公司", "2202"],
        ]
    )
    document = parse_code_table_document("码表.xlsx", content)
    assert document.sheets
    assert document.sheets[0].columns == ["申报单位编号", "申报单位名称", "关区代码"]
    values = document.column_values()
    assert values["申报单位编号"] == ["3122260001", "3122260002"]
    assert values["关区代码"] == ["2201", "2202"]


def test_parse_csv_with_gbk_encoding():
    text = "code,name\n3122260001,测试企业\n"
    document = parse_code_table_document("码表.csv", text.encode("gb18030"))
    assert document.sheets
    assert document.sheets[0].rows[0]["code"] == "3122260001"


def test_unsupported_format_reports_warning():
    document = parse_code_table_document("码表.txt", b"hello")
    assert not document.sheets
    assert document.warnings


def test_empty_document_reports_warning():
    content = _xlsx_bytes([["code"], [None]])
    document = parse_code_table_document("empty.xlsx", content)
    assert not document.sheets
    assert document.warnings


def test_match_value_for_field_exact_and_partial():
    values = {
        "申报单位编号": ["3122260001"],
        "decl_code": ["D0101"],
    }
    assert match_value_for_field("申报单位编号", values) == "3122260001"
    # 业务字段带前缀时按包含关系匹配
    assert match_value_for_field("dclEtpsNo", {"etpsno": ["3122260009"]}) == "3122260009"


def test_match_value_returns_none_without_candidates():
    assert match_value_for_field("未知字段", {}) is None
    assert match_value_for_field("未知字段", {"other": []}) is None


@pytest.mark.parametrize(
    "field, expected",
    [
        ("dclEtpsNo", "3122260001"),
        ("dclEtpsNm", "上海测试报关有限公司"),
        ("bizopEtpsNo", "3122260001"),
        ("masterCuscd", "2201"),
        ("tradeCurrCode", "USD"),
    ],
)
def test_business_abbreviation_maps_to_chinese_column(field, expected):
    """业务缩写字段要能对上中文码表列（编号/名称/关区/币制）。"""
    values = {
        "申报单位编号": ["3122260001"],
        "申报单位名称": ["上海测试报关有限公司"],
        "关区代码": ["2201"],
        "币制代码": ["USD"],
    }
    assert match_value_for_field(field, values) == expected


@pytest.mark.parametrize("field", ["remark", "reportYear", "note"])
def test_unrelated_fields_are_not_filled_from_code_table(field):
    values = {"申报单位编号": ["3122260001"]}
    assert match_value_for_field(field, values) is None


@pytest.mark.parametrize(
    "field, expected",
    [
        ("dclEtpsNo", True),
        ("masterCuscd", True),
        ("id", True),
        ("reportYear", False),
        ("emlNo", True),
        ("remark", False),
    ],
)
def test_is_code_like_field(field, expected):
    assert is_code_like_field(field) is expected
