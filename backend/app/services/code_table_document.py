"""码表文档解析：把上传的表格转成"字段→候选值"字典.

适用场景：被测系统的码表不在所选数据库里（例如业务库在本机、码表在另一个
系统），接口仍要求真实编码（申报单位编号、关区代码等）。此时由使用者上传
码表文档，造数阶段优先用文档里的真实值，而不是生成假数据。

支持格式：
- .xlsx / .xlsm：每个工作表视为一张码表
- .csv：整份文件视为一张码表
- .docx：读取表格（每张表第一行作为表头）
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_ROWS_PER_SHEET = 2000
MAX_VALUES_PER_COLUMN = 50
MAX_SHEETS = 30

CODE_HINTS = (
    "code",
    "no",
    "id",
    "cd",
    "编号",
    "代码",
    "编码",
    "关区",
    "单位",
    "企业",
)


@dataclass
class CodeTableSheet:
    """一张码表（一个 sheet / 一份 CSV）。"""

    name: str
    columns: list[str] = field(default_factory=list)
    rows: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "columns": self.columns,
            "row_count": len(self.rows),
            "sample": self.rows[:5],
        }


@dataclass
class CodeTableDocument:
    """解析后的码表文档。"""

    filename: str
    sheets: list[CodeTableSheet] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "filename": self.filename,
            "sheet_count": len(self.sheets),
            "sheets": [sheet.to_dict() for sheet in self.sheets],
            "warnings": self.warnings,
        }

    def column_values(self) -> dict[str, list[Any]]:
        """汇总所有码表列名到候选值（去重、限量）。"""
        result: dict[str, list[Any]] = {}
        for sheet in self.sheets:
            for column in sheet.columns:
                values: list[Any] = []
                for row in sheet.rows:
                    value = row.get(column)
                    if value in (None, ""):
                        continue
                    if value not in values:
                        values.append(value)
                    if len(values) >= MAX_VALUES_PER_COLUMN:
                        break
                if values:
                    existing = result.setdefault(column, [])
                    for value in values:
                        if value not in existing:
                            existing.append(value)
        return result


def _normalize_header(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip()


def _load_xlsx(path: Path, document: CodeTableDocument) -> None:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet_name in workbook.sheetnames[:MAX_SHEETS]:
            worksheet = workbook[sheet_name]
            rows_iterator = worksheet.iter_rows(values_only=True)
            try:
                header_row = next(rows_iterator)
            except StopIteration:
                continue
            headers = [_normalize_header(cell) for cell in header_row]
            if not any(headers):
                continue
            sheet = CodeTableSheet(name=sheet_name, columns=[h for h in headers if h])
            for index, values in enumerate(rows_iterator):
                if index >= MAX_ROWS_PER_SHEET:
                    break
                row = {}
                for header, value in zip(headers, values, strict=False):
                    if header:
                        row[header] = value
                if any(v not in (None, "") for v in row.values()):
                    sheet.rows.append(row)
            if sheet.rows:
                document.sheets.append(sheet)
    finally:
        workbook.close()


def _load_csv(path: Path, document: CodeTableDocument) -> None:
    raw = path.read_bytes()
    text: str | None = None
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        document.warnings.append("CSV 编码无法识别（尝试过 UTF-8 / GB18030）")
        return
    reader = csv.reader(io.StringIO(text))
    try:
        header_row = next(reader)
    except StopIteration:
        return
    headers = [_normalize_header(cell) for cell in header_row]
    sheet = CodeTableSheet(name=path.stem, columns=[h for h in headers if h])
    for index, values in enumerate(reader):
        if index >= MAX_ROWS_PER_SHEET:
            break
        row = {}
        for header, value in zip(headers, values, strict=False):
            if header:
                row[header] = value
        if any(v not in (None, "") for v in row.values()):
            sheet.rows.append(row)
    if sheet.rows:
        document.sheets.append(sheet)


def _load_docx(path: Path, document: CodeTableDocument) -> None:
    from docx import Document

    doc = Document(str(path))
    for index, table in enumerate(doc.tables[:MAX_SHEETS]):
        rows: Iterable = table.rows
        iterator = iter(rows)
        try:
            header_cells = next(iterator)
        except StopIteration:
            continue
        headers = [_normalize_header(cell.text) for cell in header_cells.cells]
        sheet = CodeTableSheet(
            name=f"table{index + 1}",
            columns=[h for h in headers if h],
        )
        for row_index, row in enumerate(iterator):
            if row_index >= MAX_ROWS_PER_SHEET:
                break
            values = [cell.text for cell in row.cells]
            record = {}
            for header, value in zip(headers, values, strict=False):
                if header:
                    record[header] = value
            if any(v not in (None, "") for v in record.values()):
                sheet.rows.append(record)
        if sheet.rows:
            document.sheets.append(sheet)


def parse_code_table_document(
    filename: str, content: bytes
) -> CodeTableDocument:
    """Parse an uploaded code-table document."""
    document = CodeTableDocument(filename=filename)
    suffix = Path(filename).suffix.lower()
    if not content:
        document.warnings.append("文件内容为空")
        return document
    if suffix not in {".xlsx", ".xlsm", ".csv", ".docx"}:
        document.warnings.append(
            f"不支持的码表格式 {suffix or '(无扩展名)'}，请使用 xlsx / csv / docx"
        )
        return document

    import tempfile

    from app.core.tempdir import ensure_usable_tempdir

    # 启动兜底后 TEMP 仍可能被清理（如宿主会话结束），用前再验一次。
    ensure_usable_tempdir()

    with tempfile.TemporaryDirectory(prefix="code-table-") as temp_dir:
        target = Path(temp_dir) / f"upload{suffix}"
        target.write_bytes(content)
        try:
            if suffix in {".xlsx", ".xlsm"}:
                _load_xlsx(target, document)
            elif suffix == ".csv":
                _load_csv(target, document)
            else:
                _load_docx(target, document)
        except Exception as exc:  # noqa: BLE001 - surfaced as a warning
            document.warnings.append(
                f"码表解析失败: {type(exc).__name__}: {exc}"
            )
    if not document.sheets:
        document.warnings.append("未解析到任何数据行，请检查表头和内容")
    return document


def match_value_for_field(
    field_name: str,
    column_values: dict[str, list[Any]],
) -> Any | None:
    """Pick a documented value for an API field.

    匹配顺序：
    1. 列名归一化后完全相同；
    2. 语义等价：``dclEtpsNm`` ↔ ``申报单位名称``（编号/名称/代码 等词根对齐）；
    3. 互为包含关系（``etpsno`` ↔ ``dclEtpsNo``）。

    只返回单个候选值，避免把无关列（如 A/B/C）混用。
    """
    normalized_field = _normalize_key(field_name)
    if not normalized_field:
        return None
    candidates = {
        _normalize_key(column): values
        for column, values in column_values.items()
        if values
    }
    if not candidates:
        return None
    if normalized_field in candidates:
        return candidates[normalized_field][0]

    # 语义等价：业务字段缩写 + 中文列名
    field_kind = _field_kind(normalized_field)
    if field_kind:
        for normalized_column, values in candidates.items():
            if (
                _field_kind(normalized_column) == field_kind
                and _shares_entity(normalized_column, normalized_field)
            ):
                return values[0]

    # 互为包含关系（业务字段常带前缀）
    best: tuple[int, str] | None = None
    for normalized_column in candidates:
        if len(normalized_column) < 3:
            continue
        if normalized_column in normalized_field or normalized_field in normalized_column:
            score = len(normalized_column)
            if best is None or score > best[0]:
                best = (score, normalized_column)
    if best is not None:
        return candidates[best[1]][0]
    return None


# 业务字段后缀 -> 语义类型
_FIELD_KIND_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("name", ("name", "nm", "名称", "名字", "全称")),
    ("code", ("code", "no", "cd", "id", "编号", "代码", "编码")),
)


def _field_kind(normalized: str) -> str | None:
    """推断字段语义：名称 / 编码."""
    for kind, suffixes in _FIELD_KIND_HINTS:
        for suffix in suffixes:
            if normalized.endswith(suffix) or normalized.startswith(suffix):
                return kind
    return None


# 业务字段常见前缀（dcl/bizop/eml）与对应中文词根
_ENTITY_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("etps", ("单位", "企业", "company", "enterprise", "etps")),
    ("cus", ("关区", "海关", "customs", "cus")),
    ("rep", ("报关", "申报", "declare", "decl", "rep")),
    ("port", ("口岸", "港口", "port")),
    ("curr", ("币制", "币种", "currency", "curr")),
    ("trade", ("贸易", "trade")),
    ("pack", ("包装", "pack")),
    ("unit", ("计量单位", "unit")),
)


def _shares_entity(left: str, right: str) -> bool:
    """两个归一化名称是否指向同一业务实体."""
    for _, hints in _ENTITY_HINTS:
        if any(hint in left for hint in hints) and any(
            hint in right for hint in hints
        ):
            return True
    return False


def _normalize_key(value: str) -> str:
    """统一大小写并去掉非字母数字字符（保留中文字符）."""
    text = re.sub(r"\s+", "", str(value or "").lower())
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]", "", text)


def is_code_like_field(field_name: str) -> bool:
    """字段是否像"编码/编号"，这类字段最适合从码表取值。"""
    lowered = str(field_name or "").lower()
    return any(hint in lowered for hint in CODE_HINTS)


# ---- 接口→表映射文档 ----
# 使用者可能上传「接口路径 + 达梦表」的对应表，这比依据命名猜测更权威。
PATH_COLUMN_HINTS = ("接口路径", "接口", "路径", "url", "path", "接口地址")
TABLE_COLUMN_HINTS = ("达梦表", "表名", "数据库表", "table", "表")
METHOD_COLUMN_HINTS = ("方法", "http", "method", "请求方式")


def _find_column(columns: list[str], hints: tuple[str, ...]) -> str | None:
    for column in columns:
        lowered = str(column).lower()
        if any(hint.lower() in lowered for hint in hints):
            return column
    return None


def parse_endpoint_table_mapping(
    document: CodeTableDocument,
) -> dict[str, list[str]]:
    """Extract ``接口路径 -> 表名列表`` from an uploaded mapping document.

    支持单元格里用逗号分隔多张表（``NPTS_NO_HEAD, NPTS_NO_LIST``）。
    """
    mapping: dict[str, list[str]] = {}
    for sheet in document.sheets:
        path_column = _find_column(sheet.columns, PATH_COLUMN_HINTS)
        table_column = _find_column(sheet.columns, TABLE_COLUMN_HINTS)
        if not path_column or not table_column or path_column == table_column:
            continue
        for row in sheet.rows:
            path = str(row.get(path_column) or "").strip()
            tables_raw = str(row.get(table_column) or "").strip()
            if not path or not tables_raw:
                continue
            tables = [
                item.strip().upper()
                for item in re.split(r"[,，;；\s]+", tables_raw)
                if item.strip()
            ]
            if not tables:
                continue
            normalized = _normalize_endpoint_path(path)
            if not normalized:
                continue
            existing = mapping.setdefault(normalized, [])
            for table in tables:
                if table not in existing:
                    existing.append(table)
    return mapping


def _normalize_endpoint_path(path: str) -> str:
    """Normalize an endpoint path for matching (drop query, placeholders)."""
    text = str(path or "").strip()
    text = text.split("?", 1)[0]
    text = re.sub(r"\{\{[^}]+\}\}", "", text)
    text = re.sub(r":[A-Za-z_][A-Za-z0-9_]*", "{id}", text)
    text = re.sub(r"\{[A-Za-z_][A-Za-z0-9_]*\}", "{id}", text)
    text = re.sub(r"^[a-zA-Z]+://[^/]+", "", text)
    text = re.sub(r"/{2,}", "/", text).rstrip("/")
    return text.lower()


def match_documented_tables(
    case_url: str, mapping: dict[str, list[str]]
) -> list[str]:
    """Find documented tables for a case URL (prefix-insensitive).

    用例里的路径参数已被真实值替换（``/delete/12``），文档写的是
    ``/delete/{id}``，因此两侧都要把 ID 段归一化成 ``{id}`` 再比较。
    """
    if not case_url or not mapping:
        return []
    normalized = _normalize_id_segments(_normalize_endpoint_path(case_url))
    if normalized in mapping:
        return list(mapping[normalized])
    best: tuple[int, list[str]] | None = None
    for documented_path, tables in mapping.items():
        candidate = _normalize_id_segments(documented_path)
        if not candidate:
            continue
        if normalized == candidate:
            score = 1000
        elif normalized.endswith(candidate) or candidate in normalized:
            score = len(candidate)
        else:
            continue
        if best is None or score > best[0]:
            best = (score, tables)
    return list(best[1]) if best else []


def _normalize_id_segments(path: str) -> str:
    """Replace literal IDs in a path with the ``{id}`` placeholder."""
    segments = [
        "{id}"
        if (seg.isdigit() and len(seg) >= 1)
        or (re.fullmatch(r"[0-9a-z]{6,}", seg) and any(ch.isdigit() for ch in seg))
        else seg
        for seg in path.split("/")
    ]
    return "/".join(segments)
