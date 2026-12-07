#!/usr/bin/env python3
"""Build a filterable Excel report from a swgd_param integration run."""

from __future__ import annotations

import argparse
import json
import sqlite3
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CASE_DB = ROOT / "airetest-lite.db"
DEFAULT_RUN_REPORT = Path(tempfile.gettempdir()) / "swgd-param-live-report-6.json"
DEFAULT_OUTPUT = ROOT / "SWGD-PARAM-接口测试明细.xlsx"

STATUS_LABELS = {
    "PASS": "通过",
    "FAIL": "失败",
    "SKIP": "跳过",
    "NOT_COVERED": "未覆盖",
}

STATUS_FILLS = {
    "通过": PatternFill("solid", fgColor="C6EFCE"),
    "失败": PatternFill("solid", fgColor="FFC7CE"),
    "跳过": PatternFill("solid", fgColor="FFEB9C"),
    "未覆盖": PatternFill("solid", fgColor="D9E1F2"),
}

ACTUAL_FIXTURES = {
    1: "实际使用当前版本；执行结果见校验列",
    2: "tableName=COMPLEX，versionName=当前发布版本，dataType=ALL",
    4: "使用隔离未版本控制表，未执行外部推送场景",
    5: "使用当前发布版本导出报表",
    6: "使用隔离测试表重置缓存",
    7: "tableName=COMPLEX，CODE_TS=9014209012",
    10: "当前版本=1.0.528",
    12: "分页查询当前版本记录",
    13: "删除本轮创建的未发布测试版本",
    14: "tableName=COMPLEX，field=[CONTROL_MA]，page=1，size=10",
    15: "HSCode=3907109010，countryCode=502，agreementId=94",
    17: "type=SWGD，tableName=COMPLEX，page=1，size=10",
    18: "tableName=T_FIELD，page=1，size=10",
    23: "page=1，size=10",
    24: "当前版本更新信息",
    25: "hsCode=3824992000，ciqName=除墨剂、蜡纸改正液及类似品(易燃液体)",
    26: "hsCode=3824992000",
    27: "codeTS=3907109010，countryCode=502，countryCodeStd=JPN",
    28: "codeTS=3907109010，countryCode=502，agreementId=94",
    29: "codeTS=3907109010，AGREEMENT_ID=94，COUNTRY_CODE=502",
    30: "hsCode=8517120000，ciqCode=0813409020101",
    31: "hsCode=2601120000，ciqCode=空",
    32: "hsCode=9018902000，ciqCode=空",
    33: "无请求体",
    34: "hsCode=8701919000，ciqCode=空",
    35: "删除本轮创建的 Mongo 测试用户",
    36: "按本轮 datasource 过滤",
    37: "datasource=AT1207142501，hs=AITEST-HS-001",
    38: "向进程内接收队列提交 JSON 报文",
    39: "读取进程内最近 20 条推送报文",
    40: "未执行：会连接硬编码外部 Kafka",
    41: "下载测试 SQL 文件",
    42: "无参数空操作",
    43: "未执行：扫描全量 COMPLEX 且写硬编码路径",
    44: "tableName=T_FIELD，page=1，size=10",
    45: "更新本轮唯一字段备注，随后由表删除清理",
    46: "删除本轮临时字段",
    47: "tableName=T_TABLE，page=1，size=10",
    48: "刷新表/字段缓存",
    49: "更新本轮临时表的备注、status、query",
    50: "删除本轮临时表元数据",
    51: "查询本轮临时表的映射",
    52: "创建 PULL 类型临时映射",
    53: "删除本轮临时映射",
    54: "读取本轮临时映射详情",
    55: "导出本轮临时表",
    56: "未执行：全量客户端 ZIP 曾导致共享服务超时",
    57: "未执行：缺少专用 Access 导入文件",
    58: "未执行：共享系统处于 IMPORT",
    59: "未执行：共享系统处于 IMPORT",
    60: "实际请求 /api/import/jsonBody，服务不存在该路由",
    61: "未执行：会拉取上游数据",
    62: "未执行：会访问上游拉取服务",
    63: "未执行：会全量拉取上游数据",
    64: "未执行：需要专用协定税率 Excel 文件",
    65: "查询导入文件记录",
    66: "未执行：本轮没有成功生成隔离导入记录",
    67: "空参数校验，未调用部署系统",
    68: "未执行：全量推送报表资源消耗过高",
    69: "bigVersion=1.0；业务返回无下一部署版本",
    70: "查询额外邮件接收人",
    71: "使用不存在的用户编码做安全校验",
    72: "未执行：会发送真实邮件",
    73: "未执行：会重建全量进口税率表",
    74: "未执行：会重建全量进口税率表",
    75: "未执行：会调用外部文件校验服务",
    76: "未执行：会调用外部 IMAP 同步服务",
    77: "page=1，size=10，tableName=T_PUSH_LOG",
    78: "创建 PULL 类型用户，userCode=AITEST_20261207_142501",
    79: "page=1，size=10",
    80: "删除本轮创建的 PULL 用户",
    81: "读取本轮创建的 PULL 用户",
    82: "corpName=AITEST COMPANY，cusCorpCode=AITEST001，sccCorpCode=AITEST003",
    83: "offset=1，limit=20，datasource=AT1207142501",
    84: "未执行：会全量同步企业参数到 Mongo",
    85: "复制本轮企业参数到同一 datasource",
    86: "删除本轮创建的企业参数",
    87: "导出本轮 datasource 的企业参数",
    88: "导入 1 条 AITEST imported company",
    89: "offset=1，limit=20，datasource=AT1207142501",
    90: "cusCorpCode=AITEST001，corpName=AITEST COMPANY，datasource=AT1207142501",
    91: "IS_DATA_COMPARISON 原值写回，不改变配置",
    92: "CACHE_TABLE 不存在；修正为 code=STATUS 后验证",
    93: "导出现有及本轮自定义查询",
    94: "读取真实自定义查询 ID",
    95: "导出 Access 后删除原记录，再导入同一配置",
    96: "分页查询自定义查询",
    97: "uri=aitest_20261207_142501，查询 COMPLEX",
    98: "删除本轮自定义查询",
    99: "page=1，size=10，tableName=T_LOG",
    100: "执行不影响数据的 no-op UPDATE",
    101: "缺失文件安全校验",
    102: "select 1 as OK from dual",
    103: "未执行：会重置全库主键序列",
    104: "读取系统状态",
    105: "未执行：会在远端留下常驻文件",
    106: "eq_hsCode=AITEST<run timestamp>",
    107: "插入 1 条 AITEST 商品库记录",
    108: "同 v1 查询，使用 AITEST<run timestamp>V3",
    109: "插入并批量删除本轮 v3 测试记录",
    110: "hsCode=9014209012",
    111: "countryCode=JPN，hsCode=9014209012",
    112: "hsCode=9014209012",
    113: "page=1，size=10",
    114: "page=1，size=10",
    115: "page=1，size=10",
    116: "hsPrefix=9014，goodsName=陀螺",
    117: "tableName=COMPLEX，field=[CONTROL_MA]",
    118: "uri=aitest_20261207_142501，key=9014209012",
    119: "CODESTD=3907109010，COUNTRY_CODE=502",
    120: "hsCode=9014209012",
    121: "CODESTD=4804210000",
    122: "未执行：会拉取上游数据",
    123: "tableName=COMPLEX，page=1，size=10",
    124: "tableName=COMPLEX，CODE_TS=9014209012",
    125: "tableName=COMPLEX，page=1，size=10",
}

HEADERS = [
    "序号",
    "分组",
    "用例标题",
    "方法",
    "接口路径",
    "请求头",
    "请求参数",
    "请求体",
    "实际测试数据 / 造数说明",
    "结果",
    "HTTP",
    "业务码",
    "耗时(ms)",
    "响应字节",
    "校验结果",
    "备注 / 错误详情",
]

WIDTHS = [7, 31, 47, 10, 44, 32, 38, 58, 58, 10, 9, 10, 11, 12, 65, 90]
THIN_GRAY = Side(style="thin", color="D9E1F2")
BORDER = Border(bottom=THIN_GRAY)


def load_run(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_cases(path: Path) -> dict[int, dict[str, Any]]:
    uri = "file:" + str(path).replace("\\", "/") + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    rows = connection.execute(
        """
        select title, description, group_path, method, url, headers, params, body
        from test_cases
        where group_path like 'swgd-param/%'
        order by group_path, sort_order, title
        """
    ).fetchall()
    connection.close()
    return {index: dict(row) for index, row in enumerate(rows, 1)}


def pretty_request_value(value: str | None) -> str:
    if not value:
        return ""
    try:
        parsed = json.loads(value)
    except Exception:
        return value
    return json.dumps(parsed, ensure_ascii=False, indent=2)


def safe_headers(value: str | None) -> str:
    if not value:
        return ""
    try:
        headers = json.loads(value)
    except Exception:
        return value
    headers.pop("epToken", None)
    return json.dumps(headers, ensure_ascii=False, indent=2)


def write_header(sheet, row: int, values: list[str]) -> None:
    fill = PatternFill("solid", fgColor="1F4E78")
    for col, value in enumerate(values, 1):
        cell = sheet.cell(row=row, column=col, value=value)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = BORDER
    sheet.row_dimensions[row].height = 28


def style_data_sheet(sheet, header_row: int = 1) -> None:
    sheet.freeze_panes = f"A{header_row + 1}"
    sheet.auto_filter.ref = sheet.dimensions
    for row in sheet.iter_rows(min_row=header_row + 1):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = BORDER
    for idx, width in enumerate(WIDTHS[: sheet.max_column], 1):
        sheet.column_dimensions[get_column_letter(idx)].width = width


def build_detail_row(
    index: int,
    case: dict[str, Any],
    result: dict[str, Any],
) -> list[Any]:
    status = STATUS_LABELS.get(result["status"], result["status"])
    checks = "\n".join(result.get("checks") or [])
    return [
        index,
        case["group_path"].removeprefix("swgd-param/"),
        case["title"],
        case["method"],
        case["url"].replace("{{baseUrlParam}}", ""),
        safe_headers(case["headers"]),
        pretty_request_value(case["params"]),
        pretty_request_value(case["body"]),
        ACTUAL_FIXTURES.get(index, "按原始用例参数执行"),
        status,
        result.get("http_status"),
        result.get("app_code"),
        result.get("elapsed_ms"),
        result.get("response_bytes"),
        checks,
        result.get("note", ""),
    ]


def add_status_style(sheet, row: int, status_column: int) -> None:
    cell = sheet.cell(row=row, column=status_column)
    fill = STATUS_FILLS.get(str(cell.value))
    if fill:
        cell.fill = fill
        cell.font = Font(bold=True)


def build_workbook(run_path: Path, case_db: Path, output: Path) -> Path:
    run = load_run(run_path)
    cases = load_cases(case_db)
    results = {item["index"]: item for item in run["cases"]}
    workbook = Workbook()

    overview = workbook.active
    overview.title = "概览"
    overview.sheet_view.showGridLines = False
    overview["A1"] = "SWGD-PARAM 接口测试结果"
    overview["A1"].font = Font(size=18, bold=True, color="1F4E78")
    overview.merge_cells("A1:F1")
    summary = run["summary"]
    overview_rows = [
        ("测试时间", run["generatedAt"]),
        ("用例总数", run["caseCount"]),
        ("通过", summary["PASS"]),
        ("失败", summary["FAIL"]),
        ("跳过", summary["SKIP"]),
        ("未覆盖", summary["NOT_COVERED"]),
        ("执行耗时", f"{run['elapsedSeconds']} 秒"),
        ("服务基址", run["baseUrl"]),
        ("源码基线", "origin/dev-latest @ 9639307"),
        ("达梦库", "SWGDPARA_NEW"),
        ("MongoDB", "xtw_swgd / admin"),
        ("清理结果", "无 AITEST 测试数据残留"),
    ]
    for row_idx, (name, value) in enumerate(overview_rows, 3):
        overview.cell(row=row_idx, column=1, value=name).font = Font(bold=True)
        overview.cell(row=row_idx, column=2, value=value)
        overview.cell(row=row_idx, column=2).alignment = Alignment(wrap_text=True)
    overview["A15"] = "关键结论"
    overview["A15"].font = Font(bold=True, size=13, color="1F4E78")
    findings = [
        "1. /api/import/jsonBody 不存在，当前实现为 /api/import/json + application/json。",
        "2. /api/pushLog/query 因历史 STATUS=0.0 无法转换为 Integer 而失败。",
        "3. /v2/public/query 的非 SWGD 达梦分支存在 BigInteger/BigDecimal 转换异常。",
        "4. 外部推送、邮件、全量发布、上游拉取和大资源操作按约定跳过。",
    ]
    for row_idx, text in enumerate(findings, 16):
        overview.cell(row=row_idx, column=1, value=text)
        overview.merge_cells(start_row=row_idx, start_column=1, end_row=row_idx, end_column=6)
        overview.cell(row=row_idx, column=1).alignment = Alignment(wrap_text=True)
    overview.column_dimensions["A"].width = 22
    overview.column_dimensions["B"].width = 82
    for col in "CDEF":
        overview.column_dimensions[col].width = 16

    all_sheet = workbook.create_sheet("全部用例")
    write_header(all_sheet, 1, HEADERS)
    for row_idx, index in enumerate(sorted(cases), 2):
        all_sheet.append(build_detail_row(index, cases[index], results[index]))
        add_status_style(all_sheet, row_idx, 10)
    style_data_sheet(all_sheet)

    passed = workbook.create_sheet("通过用例")
    write_header(passed, 1, HEADERS)
    passed_rows = [
        index for index in sorted(cases) if results[index]["status"] == "PASS"
    ]
    for row_idx, index in enumerate(passed_rows, 2):
        passed.append(build_detail_row(index, cases[index], results[index]))
        add_status_style(passed, row_idx, 10)
    style_data_sheet(passed)

    failures = workbook.create_sheet("失败详情")
    failure_headers = [
        "序号",
        "接口",
        "请求方法",
        "测试数据",
        "HTTP",
        "业务码",
        "失败信息",
        "处理建议",
    ]
    write_header(failures, 1, failure_headers)
    suggestions = {
        60: "将用例路径改为 /api/import/json，并设置 Content-Type: application/json；如必须兼容 jsonBody，则后端补路由。",
        77: "清理/迁移 T_PUSH_LOG.STATUS 的 0.0 历史值，或在 Java 映射层兼容浮点字符串。",
    }
    failure_row = 2
    for result in results.values():
        if result["status"] != "FAIL":
            continue
        index = result["index"]
        case = cases[index]
        failures.append([
            index,
            case["title"],
            case["method"],
            ACTUAL_FIXTURES.get(index, ""),
            result.get("http_status"),
            result.get("app_code"),
            result.get("note", ""),
            suggestions.get(index, ""),
        ])
        failure_row += 1
    for row in failures.iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment(vertical="top", wrap_text=True)
            cell.border = BORDER
    for col, width in enumerate([7, 48, 10, 48, 9, 10, 100, 70], 1):
        failures.column_dimensions[get_column_letter(col)].width = width
    failures.freeze_panes = "A2"
    failures.auto_filter.ref = failures.dimensions

    extras = workbook.create_sheet("额外发现")
    write_header(extras, 1, ["方法", "路径/场景", "状态", "详情"])
    for row_idx, item in enumerate(run.get("extraEvents", []), 2):
        extras.append([
            item.get("method"),
            item.get("route"),
            item.get("status"),
            item.get("note"),
        ])
    style_data_sheet(extras)
    extras.column_dimensions["A"].width = 12
    extras.column_dimensions["B"].width = 44
    extras.column_dimensions["C"].width = 12
    extras.column_dimensions["D"].width = 120

    skipped = workbook.create_sheet("跳过清单")
    skip_headers = ["序号", "分组", "接口", "方法", "路径", "跳过原因"]
    write_header(skipped, 1, skip_headers)
    for row_idx, index in enumerate(
        [index for index in sorted(cases) if results[index]["status"] == "SKIP"],
        2,
    ):
        case = cases[index]
        result = results[index]
        skipped.append([
            index,
            case["group_path"].removeprefix("swgd-param/"),
            case["title"],
            case["method"],
            case["url"].replace("{{baseUrlParam}}", ""),
            result.get("note", ""),
        ])
        add_status_style(skipped, row_idx, 6)
    style_data_sheet(skipped)
    for col, width in enumerate([7, 34, 52, 10, 52, 90], 1):
        skipped.column_dimensions[get_column_letter(col)].width = width

    stats = workbook.create_sheet("分组统计")
    write_header(stats, 1, ["分组", "通过", "失败", "跳过", "未覆盖", "合计"])
    grouped: dict[str, Counter] = defaultdict(Counter)
    for index, case in cases.items():
        status = STATUS_LABELS[results[index]["status"]]
        grouped[case["group_path"].removeprefix("swgd-param/")][status] += 1
    for row_idx, group in enumerate(sorted(grouped), 2):
        counter = grouped[group]
        stats.append([
            group,
            counter["通过"],
            counter["失败"],
            counter["跳过"],
            counter["未覆盖"],
            sum(counter.values()),
        ])
    style_data_sheet(stats)
    for col, width in enumerate([55, 12, 12, 12, 12, 12], 1):
        stats.column_dimensions[get_column_letter(col)].width = width

    fixtures = workbook.create_sheet("测试数据集")
    fixture_headers = ["类型", "本轮值", "用途"]
    write_header(fixtures, 1, fixture_headers)
    fixture_rows = [
        ("运行标识", run["currentRunId"], "本轮数据统一前缀"),
        ("临时达梦表", "AITEST_SWGD_20261207142501", "表、字段、导入导出、映射测试"),
        ("临时版本", "AITEST.20261207142501", "版本查询与删除测试"),
        ("Mongo datasource", "AT1207142501", "YLQX 与企业参数测试"),
        ("Mongo customQuery URI", "aitest_20261207_142501", "自定义查询 CRUD"),
        ("企业参数", "AITEST001 / AITEST COMPANY", "企业参数保存、复制、导出"),
        ("导入企业", "AITEST-IMP-001 / AITEST imported company", "企业参数 Excel 导入"),
        ("商品库", "AITEST<run timestamp> / AITEST<run timestamp>V3", "v1 与 v3 增查删"),
        ("推送用户", "AITEST_20261207_142501 / PULL", "推送用户 CRUD"),
        ("当前业务版本", "1.0.528", "版本、税率、码表查询"),
        ("公共查询 HS", "9014209012", "RCEP、商品详情、税率、自定义查询"),
        ("协定查询", "3907109010 / 502 / 94", "税率与优惠协定查询"),
        ("危化品查询", "3824992000", "老参数危化品接口"),
    ]
    for row in fixture_rows:
        fixtures.append(row)
    style_data_sheet(fixtures)
    for col, width in enumerate([24, 62, 58], 1):
        fixtures.column_dimensions[get_column_letter(col)].width = width

    workbook.properties.title = "SWGD-PARAM 接口测试明细"
    workbook.properties.subject = "125 条接口用例执行结果"
    workbook.properties.creator = "AIRETEST"
    output.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(output)
    return output


def verify_workbook(path: Path) -> None:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=False)
    required = {
        "概览",
        "全部用例",
        "通过用例",
        "失败详情",
        "额外发现",
        "跳过清单",
        "分组统计",
        "测试数据集",
    }
    missing = required.difference(workbook.sheetnames)
    if missing:
        raise RuntimeError(f"Missing sheets: {sorted(missing)}")
    if workbook["全部用例"].max_row != 126:
        raise RuntimeError(
            f"Expected 125 detail rows, got {workbook['全部用例'].max_row - 1}"
        )
    if workbook["通过用例"].max_row != 102:
        raise RuntimeError(
            f"Expected 101 passing rows, got {workbook['通过用例'].max_row - 1}"
        )
    if workbook["失败详情"].max_row != 3:
        raise RuntimeError(
            f"Expected 2 failure rows, got {workbook['失败详情'].max_row - 1}"
        )
    workbook.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-report", type=Path, default=DEFAULT_RUN_REPORT)
    parser.add_argument("--case-db", type=Path, default=DEFAULT_CASE_DB)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    output = build_workbook(args.run_report, args.case_db, args.output)
    verify_workbook(output)
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
