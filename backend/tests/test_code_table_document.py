"""码表文档解析与取值测试。"""

from __future__ import annotations

import io
import tempfile

import pytest
from openpyxl import Workbook

from app.services.code_table_document import (
    is_code_like_field,
    match_documented_tables,
    match_value_for_field,
    parse_code_table_document,
    parse_endpoint_table_mapping,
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


# ---- 「接口路径 -> 达梦表」映射文档 ----

def test_parse_endpoint_table_mapping_from_xlsx():
    content = _xlsx_bytes(
        [
            ["方法", "接口路径", "达梦表", "读写"],
            ["POST", "/v1/noHead/page", "NPTS_NO_HEAD", "读"],
            ["POST", "/v1/noHead/add", "NPTS_NO_HEAD, NPTS_NO_LIST", "写"],
            ["POST", "/v1/dcrEdoc/upload", "NPTS_ACMP_R_L_TYPE", "写"],
        ]
    )
    document = parse_code_table_document("映射.xlsx", content)
    mapping = parse_endpoint_table_mapping(document)
    assert mapping["/v1/nohead/page"] == ["NPTS_NO_HEAD"]
    # 单元格内逗号分隔的多张表都要保留
    assert mapping["/v1/nohead/add"] == ["NPTS_NO_HEAD", "NPTS_NO_LIST"]
    assert mapping["/v1/dcredoc/upload"] == ["NPTS_ACMP_R_L_TYPE"]


def test_match_documented_tables_handles_base_url_and_parameters():
    mapping = {
        "/v1/dcredoc/upload": ["NPTS_ACMP_R_L_TYPE"],
        "/v1/nohead/delete/{id}": ["NPTS_NO_HEAD"],
    }
    # 用例 URL 带 base_url 前缀
    assert match_documented_tables(
        "{{baseUrl}}/swgd-custom-phandbook/v1/dcrEdoc/upload", mapping
    ) == ["NPTS_ACMP_R_L_TYPE"]
    # 路径参数被真实值替换后仍要命中
    assert match_documented_tables("/v1/noHead/delete/12", mapping) == ["NPTS_NO_HEAD"]


def test_match_documented_tables_returns_empty_when_unknown():
    assert match_documented_tables("/v1/unknown/x", {"/v1/a": ["T"]}) == []
    assert match_documented_tables("/v1/a", {}) == []


def test_document_without_mapping_columns_yields_no_mapping():
    content = _xlsx_bytes([["申报单位编号", "申报单位名称"], ["3122260001", "某公司"]])
    document = parse_code_table_document("码表.xlsx", content)
    assert parse_endpoint_table_mapping(document) == {}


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


def test_parse_code_table_document_recovers_from_stale_tempdir(monkeypatch, tmp_path):
    """TEMP 目录在服务运行中被清理后，上传码表解析不能再 FileNotFoundError 500."""
    content = _xlsx_bytes([["code"], ["A1"]])
    stale = tmp_path / "deleted-session-temp"
    monkeypatch.setattr(tempfile, "tempdir", str(stale))
    monkeypatch.setenv("TEMP", str(stale))
    monkeypatch.setenv("TMP", str(stale))
    fallback = tmp_path / "runtime-temp"
    monkeypatch.setattr("app.core.tempdir._fallback_dir", lambda: fallback)

    document = parse_code_table_document("码表.xlsx", content)

    assert document.sheets
    assert document.sheets[0].rows[0]["code"] == "A1"
    assert tempfile.tempdir == str(fallback)
