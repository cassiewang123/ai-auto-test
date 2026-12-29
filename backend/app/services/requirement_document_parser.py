"""需求/知识库文档解析：把多种格式统一解析为纯文本.

文档「一、需求管理」要求支持 PDF、Word、Markdown、纯文本，以及图片格式的
需求导入。本模块统一入口 :func:`parse_document`：

- ``.docx``  使用 python-docx（项目已有依赖），保留段落与表格文字；
- ``.pdf``   依次尝试 pypdf、pdfplumber；两者都未安装时给出明确告警，不静默产出空文本；
- ``.md`` / ``.markdown`` / ``.txt`` / ``.log`` / ``.json`` / ``.csv``
  按 UTF-8（含 BOM）解码，失败回退 GBK，避免中文文档乱码；
- ``.png`` / ``.jpg`` / ``.jpeg`` / ``.webp`` / ``.bmp``
  记录图片本身，但本地不做 OCR，返回告警提示需人工补充正文。

所有解析都带体积上限与告警收集，异常统一转换为 ``DocumentParseError``。
"""
from __future__ import annotations

import html as html_module
import io
import json
import re
import zipfile
from dataclasses import dataclass, field
from typing import Any

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 200 * 1024 * 1024
MAX_TEXT_CHARS = 2_000_000
MAX_WARNINGS = 50

TEXT_EXTENSIONS = {".md", ".markdown", ".txt", ".log", ".json", ".csv", ".yaml", ".yml"}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
# 表格类：openpyxl 可直接读取 .xlsx/.xlsm；.xls 需额外依赖，暂以告警提示
SPREADSHEET_EXTENSIONS = {".xlsx", ".xlsm"}
# OpenDocument / 其它压缩包格式：尝试按 XML 抽取文本
ARCHIVE_TEXT_EXTENSIONS = {".odt", ".ods", ".odp", ".rtf"}
OTHER_TEXT_EXTENSIONS = {".html", ".htm", ".xml", ".ini", ".conf", ".sql", ".properties"}

SUPPORTED_EXTENSIONS = {
    ".pdf",
    ".docx",
    ".doc",
    ".xls",
    *SPREADSHEET_EXTENSIONS,
    *ARCHIVE_TEXT_EXTENSIONS,
    *OTHER_TEXT_EXTENSIONS,
    *TEXT_EXTENSIONS,
    *IMAGE_EXTENSIONS,
}

# 供前端展示的「可上传」清单，与 SUPPORTED_EXTENSIONS 保持一致
SUPPORTED_EXTENSIONS_LABEL = ", ".join(sorted(SUPPORTED_EXTENSIONS))

_IMAGE_OCR_WARNING = "图片格式文档本地不做 OCR，请补充正文文本或改用文本格式文档"
_PDF_LIB_WARNING = (
    "未安装 PDF 解析库（pypdf / pdfplumber），无法解析 PDF 正文；"
    "请执行 pip install pypdf 后重新上传"
)
_LEGACY_DOC_WARNING = (
    "旧版 .doc 为二进制格式，无法直接解析正文；建议另存为 .docx 后重新上传"
)
_LEGACY_XLS_WARNING = (
    "旧版 .xls 需要额外依赖（xlrd），当前仅支持 .xlsx/.xlsm；"
    "建议另存为 .xlsx 后重新上传"
)


class DocumentParseError(ValueError):
    """文档无法解析（格式不支持、损坏或超出体积限制）."""


@dataclass
class ParsedDocument:
    """文档解析结果."""

    filename: str
    file_type: str
    file_size: int
    content: str
    warnings: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not self.content.strip()


def _extension(filename: str) -> str:
    name = (filename or "").strip()
    if "." not in name:
        return ""
    return "." + name.rsplit(".", 1)[-1].lower()


def _add_warning(warnings: list[str], message: str) -> None:
    if len(warnings) >= MAX_WARNINGS or message in warnings:
        return
    warnings.append(message)


def _truncate(text: str, warnings: list[str]) -> str:
    if len(text) <= MAX_TEXT_CHARS:
        return text
    _add_warning(
        warnings,
        f"正文超过 {MAX_TEXT_CHARS} 字符，已截断，请拆分文档后重新上传",
    )
    return text[:MAX_TEXT_CHARS]


def _decode_text(data: bytes) -> str:
    """按 UTF-8(BOM) → UTF-8 → GBK 顺序解码，覆盖中文文档常见编码."""
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


# ---------------------------------------------------------------------------
# 各格式解析
# ---------------------------------------------------------------------------
def _parse_text(data: bytes, warnings: list[str]) -> str:
    text = _decode_text(data)
    # JSON 文档格式化后更利于大模型理解结构
    stripped = text.lstrip()
    if stripped.startswith(("{", "[")):
        try:
            return json.dumps(json.loads(text), ensure_ascii=False, indent=2)
        except (json.JSONDecodeError, ValueError):
            return text
    return text


def _parse_docx(data: bytes, warnings: list[str]) -> str:
    """解析 Word：段落 + 表格，按文档顺序拼接."""
    if len(data) > MAX_FILE_BYTES:
        raise DocumentParseError("文档超过 20MB 上限")
    # 先做 zip 炸弹防护，再交给 python-docx 解析
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            total = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise DocumentParseError("Word 文档已损坏或不是有效的 .docx 文件") from exc
    if total > MAX_UNCOMPRESSED_BYTES:
        raise DocumentParseError("Word 文档解压后体积过大，已拒绝解析")

    try:
        from docx import Document

        document = Document(io.BytesIO(data))
    except ImportError as exc:  # pragma: no cover - 依赖已在 requirements 中
        raise DocumentParseError("未安装 python-docx，无法解析 Word 文档") from exc
    except Exception as exc:
        raise DocumentParseError(f"Word 文档解析失败: {exc}") from exc

    blocks: list[str] = []
    for paragraph in document.paragraphs:
        line = (paragraph.text or "").strip()
        if not line:
            continue
        style = (paragraph.style.name or "").lower() if paragraph.style else ""
        # 标题样式转成 Markdown 标题，便于后续按标题分块
        heading_match = re.match(r"heading (\d+)", style)
        if heading_match:
            level = min(6, max(1, int(heading_match.group(1))))
            blocks.append(f"{'#' * level} {line}")
        else:
            blocks.append(line)

    for table in document.tables:
        rows: list[str] = []
        for row in table.rows:
            cells = [(cell.text or "").strip().replace("\n", " ") for cell in row.cells]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            blocks.append("\n".join(rows))

    if not blocks:
        _add_warning(warnings, "Word 文档未解析出正文内容，请确认文档是否为空")
    return "\n\n".join(blocks)


def _parse_pdf(data: bytes, warnings: list[str]) -> str:
    if len(data) > MAX_FILE_BYTES:
        raise DocumentParseError("文档超过 20MB 上限")

    # 库缺失返回 None，库解析失败抛 DocumentParseError；两种都继续尝试下一个后端，
    # 只有全部后端都不可用时才抛出错误，避免一个后端的兼容性问题阻断整条链路。
    errors: list[str] = []
    pages: list[str] | None = None
    for backend in (_extract_pdf_with_pypdf, _extract_pdf_with_pdfplumber):
        try:
            pages = backend(data, warnings)
        except DocumentParseError as exc:
            errors.append(str(exc))
            warnings.clear()
            continue
        if pages is not None:
            break

    if pages is None:
        if errors:
            raise DocumentParseError(errors[0])
        _add_warning(warnings, _PDF_LIB_WARNING)
        return ""

    text_pages = [page.strip() for page in pages if page and page.strip()]
    if not text_pages:
        _add_warning(
            warnings,
            "PDF 未提取到文本，可能是扫描件或纯图片 PDF，请补充文本内容",
        )
        return ""
    return _clean_pdf_layout(text_pages)


# 页码纯数字行，如 "– 2"、"- 3 -"、"12"
_PAGE_NUMBER_RE = re.compile(r"^[\s–—\-·]*(?:\d{1,4}|[ivxlcdm]{1,6})[\s–—\-·]*$", re.I)
_EXPORT_MARKER_RE = re.compile(r"^(?:Exported on|导出时间|打印时间)\b", re.I)
_NAV_NOISE_RE = re.compile(
    r"^(?:Table of Contents|No headings included in this document|目录)$", re.I
)
# 以这些标点结尾表示句子已结束，不需要拼接下一行
_SENTENCE_END = tuple("。！？；：:;!?.")
# 以这些字符开头的行属于上一行的续行
_CONTINUATION_START = tuple("，,、）)】}」』”’")


def _clean_pdf_layout(pages: list[str]) -> str:
    """清理 PDF 版面噪声，并把被硬换行截断的句子拼回整句.

    PDF 按视觉行输出文本，一段话常被拆成多行；直接按句号切分会把「出境运输\\n
    方式代码」这类内容拆成两个半句，导致功能清单出现碎片。这里先去掉页码、
    导出标记、重复页眉等噪声，再合并应当连续的软换行。
    """
    # 1. 去掉页码/导出标记/目录提示等噪声行
    cleaned_lines: list[str] = []
    for page in pages:
        for raw_line in page.splitlines():
            line = raw_line.strip()
            if not line:
                cleaned_lines.append("")
                continue
            if _PAGE_NUMBER_RE.match(line) or _EXPORT_MARKER_RE.match(line):
                continue
            if _NAV_NOISE_RE.match(line):
                continue
            cleaned_lines.append(line)

    # 2. 去掉页眉页脚：仅当整行在多个页面的首/末行重复出现时才判定为版面装饰。
    #    不能按「任意重复」删除——需求文档里「轨迹序号1…」这类条目天然会在多个
    #    分支中重复出现，按重复删除会丢失真实内容。
    headers_footers = _detect_repeated_page_furniture(pages)

    # 3. 合并软换行：只有明确的「被硬换行截断」才拼接
    merged: list[str] = []
    for line in cleaned_lines:
        if not line:
            merged.append("")
            continue
        if line in headers_footers:
            continue
        if merged and merged[-1]:
            previous = merged[-1]
            previous_open = not previous.endswith(_SENTENCE_END)
            current_continues = (
                line[0] in _CONTINUATION_START
                or len(line) < 30
                or len(previous) < 20
            )
            looks_new_item = bool(re.match(r"^(?:\d+[.、]|轨迹序号|序号|页面|换装地)", line))
            if previous_open and current_continues and not looks_new_item:
                merged[-1] = previous + line
                continue
        merged.append(line)

    return "\n".join(merged).strip()


def _detect_repeated_page_furniture(pages: list[str]) -> set[str]:
    """识别真正的页眉/页脚：在多页首行或末行重复出现的短文本.

    只有版面装饰才会稳定出现在每页的固定位置；正文条目即便内容重复，
    也不会都落在首/末行，因此这种判定不会误删需求内容。
    """
    if len(pages) < 3:
        return set()

    edge_counts: dict[str, int] = {}
    for page in pages:
        lines = [line.strip() for line in page.splitlines() if line.strip()]
        if not lines:
            continue
        for candidate in {lines[0], lines[-1]}:
            if len(candidate) <= 60:
                edge_counts[candidate] = edge_counts.get(candidate, 0) + 1

    threshold = max(3, len(pages) // 2)
    return {
        line for line, count in edge_counts.items() if count >= threshold
    }


def _extract_pdf_with_pypdf(data: bytes, warnings: list[str]) -> list[str] | None:
    """首选 pypdf；未安装时返回 None 交给下一个实现。"""
    try:
        from pypdf import PdfReader
    except ImportError:
        return None

    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception as exc:
        raise DocumentParseError(f"PDF 文档解析失败: {exc}") from exc

    pages: list[str] = []
    for page_number, page in enumerate(reader.pages, start=1):
        try:
            pages.append(page.extract_text() or "")
        except Exception:
            _add_warning(warnings, f"第 {page_number} 页文本提取失败，已跳过")
            pages.append("")
    return pages


def _extract_pdf_with_pdfplumber(
    data: bytes, warnings: list[str]
) -> list[str] | None:
    """次选 pdfplumber；未安装时返回 None。"""
    try:
        import pdfplumber
    except ImportError:
        return None

    pages: list[str] = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            for page_number, page in enumerate(pdf.pages, start=1):
                try:
                    pages.append(page.extract_text() or "")
                except Exception:
                    _add_warning(warnings, f"第 {page_number} 页文本提取失败，已跳过")
                    pages.append("")
    except Exception as exc:
        raise DocumentParseError(f"PDF 文档解析失败: {exc}") from exc
    return pages


# 图片以 data URL 存入 content 的标记前缀：多模态模型据此识别原型图
IMAGE_CONTENT_PREFIX = "[原型图]"


def _parse_image(data: bytes, filename: str, warnings: list[str]) -> str:
    """把页面原型图编码为 data URL 存入 content.

    本地不做 OCR（没有可用的 OCR 依赖），但多模态模型可以直接读图，
    因此保留原图而不是丢弃：content 里存 ``[原型图]<data URL>``，
    生成测试点时由 llm_client 解码为图片附件一并发送。
    没有 OCR 时仍提示补充文字说明，避免纯靠图导致理解偏差。
    """
    _add_warning(warnings, _IMAGE_OCR_WARNING)
    url = image_data_url(filename, data)
    if not url:
        return ""
    return f"{IMAGE_CONTENT_PREFIX}{url}"


def _validate_zip_archive(
    data: bytes,
    *,
    max_entries: int = 500,
    max_uncompressed_bytes: int = 50 * 1024 * 1024,
    max_ratio: float = 100.0,
) -> None:
    """校验 ZIP 容器条目数、总解压体积与压缩比，防止 ZIP 炸弹 DoS。"""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            infos = archive.infolist()
            if len(infos) > max_entries:
                raise DocumentParseError("压缩文档超出安全解压限制")
            total_uncompressed = sum(max(0, info.file_size) for info in infos)
            if total_uncompressed > max_uncompressed_bytes:
                raise DocumentParseError("压缩文档超出安全解压限制")
            if (
                len(data) > 0
                and total_uncompressed > 1 * 1024 * 1024
                and total_uncompressed / len(data) > max_ratio
            ):
                raise DocumentParseError("压缩文档超出安全解压限制")
    except zipfile.BadZipFile:
        # 让调用方按无效压缩文件走原有错误处理/告警路径
        return


def _parse_spreadsheet(data: bytes, warnings: list[str]) -> str:
    """解析 Excel（.xlsx/.xlsm）为「工作表 + 行」的文本.

    需求里常有「必填项一览」「字段对照」这类表格，按行展开比丢给模型一堆
    逗号更易读；单元格为空时用空串占位，保持列对齐。

    不限制行数：业务表格动辄上万行，截断会悄悄丢掉后半张表，比慢一点更糟。
    真正的保护留在 `_truncate`（按字符总量）与文件大小上限，那是最后兜底。
    """
    _validate_zip_archive(data)
    try:
        from openpyxl import load_workbook
    except ImportError:
        _add_warning(warnings, "未安装 openpyxl，无法解析 Excel")
        return ""
    try:
        buffer = io.BytesIO(data)
        workbook = load_workbook(buffer, read_only=True, data_only=True)
    except Exception as exc:
        raise DocumentParseError(f"Excel 解析失败: {exc}") from exc

    blocks: list[str] = []
    for sheet in workbook.worksheets:
        lines: list[str] = [f"【工作表：{sheet.title}】"]
        row_count = 0
        for row in sheet.iter_rows(values_only=True):
            cells = ["" if cell is None else str(cell).strip() for cell in row]
            if not any(cells):
                continue
            lines.append(" | ".join(cells).rstrip(" |"))
            row_count += 1
        if row_count:
            blocks.append("\n".join(lines))
    workbook.close()
    return "\n\n".join(blocks)


def _parse_archive_text(data: bytes, warnings: list[str]) -> str:
    """从 .odt/.ods/.odp/.rtf 等容器里尽量抽取可读文本.

    这些格式本质是 zip（rtf 除外），正文在 XML 中。用最宽松的方式剥离标签，
    目标是「能读懂」，不是精确还原排版。
    """
    if data[:5] == b"{\\rtf":
        text = data.decode("latin-1", errors="ignore")
        text = re.sub(r"\\[a-zA-Z]+-?\d* ?", " ", text)
        text = text.replace("{", " ").replace("}", " ")
        return re.sub(r"\s+", " ", text).strip()

    _validate_zip_archive(data)
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        _add_warning(warnings, "文件不是有效的压缩文档，无法解析正文")
        return ""

    max_total_bytes = 50 * 1024 * 1024
    read_bytes = 0
    chunks: list[str] = []
    with archive:
        for info in archive.infolist():
            name = info.filename
            if not name.endswith(".xml"):
                continue
            remaining = max_total_bytes - read_bytes
            if remaining <= 0:
                raise DocumentParseError("压缩文档超出安全解压限制")
            try:
                with archive.open(info, "r") as member:
                    raw_bytes = member.read(remaining + 1)
                if len(raw_bytes) > remaining:
                    raise DocumentParseError("压缩文档超出安全解压限制")
                read_bytes += len(raw_bytes)
                raw = raw_bytes.decode("utf-8", errors="ignore")
            except DocumentParseError:
                raise
            except Exception:  # noqa: BLE001
                continue
            # 段落与表格单元格之间补换行，避免所有文字粘成一行
            raw = raw.replace("</text:p>", "\n").replace("</text:h>", "\n")
            raw = raw.replace("</table:table-cell>", " | ")
            chunks.append(re.sub(r"<[^>]+>", "", raw))
    if not chunks:
        _add_warning(warnings, "未在文档中找到可提取的文本")
    return "\n".join(chunks)


def _parse_html_like(data: bytes, warnings: list[str]) -> str:
    """HTML/XML 等标记文本：剥离标签后保留可读内容."""
    text = data.decode("utf-8", errors="ignore")
    if not text.strip():
        text = data.decode("gbk", errors="ignore")
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", text)
    text = text.replace("</p>", "\n").replace("</tr>", "\n").replace("</td>", " | ")
    text = re.sub(r"<[^>]+>", "", text)
    text = html_module.unescape(text)
    return re.sub(r"[ \t]+", " ", text).strip()


def parse_document(filename: str, data: bytes) -> ParsedDocument:
    """把上传文件解析为纯文本，返回内容与告警.

    支持范围见 ``SUPPORTED_EXTENSIONS``：PDF、Word、Excel、OpenDocument、
    纯文本、代码/配置、HTML 与常见图片。无法解析出正文的格式（旧版 .doc 等）
    不报错，而是返回空正文 + 明确告警，避免用户上传失败却不明白原因。
    """
    extension = _extension(filename)
    if not extension:
        raise DocumentParseError(
            f"无法识别文件类型，支持: {SUPPORTED_EXTENSIONS_LABEL}"
        )
    if extension not in SUPPORTED_EXTENSIONS:
        raise DocumentParseError(
            f"不支持的文件类型 {extension}，支持: {SUPPORTED_EXTENSIONS_LABEL}"
        )
    if not data:
        raise DocumentParseError("文件内容为空")
    if len(data) > MAX_FILE_BYTES:
        raise DocumentParseError("文档超过 20MB 上限")

    warnings: list[str] = []
    if extension == ".docx":
        content = _parse_docx(data, warnings)
    elif extension == ".doc":
        _add_warning(warnings, _LEGACY_DOC_WARNING)
        content = ""
    elif extension == ".pdf":
        content = _parse_pdf(data, warnings)
    elif extension in SPREADSHEET_EXTENSIONS:
        content = _parse_spreadsheet(data, warnings)
    elif extension == ".xls":
        _add_warning(warnings, _LEGACY_XLS_WARNING)
        content = ""
    elif extension in ARCHIVE_TEXT_EXTENSIONS:
        content = _parse_archive_text(data, warnings)
    elif extension in OTHER_TEXT_EXTENSIONS:
        content = _parse_html_like(data, warnings)
    elif extension in IMAGE_EXTENSIONS:
        content = _parse_image(data, filename, warnings)
    else:
        content = _parse_text(data, warnings)

    return ParsedDocument(
        filename=filename or f"未命名{extension}",
        file_type=extension.lstrip("."),
        file_size=len(data),
        content=_truncate(content, warnings),
        warnings=warnings,
    )


def image_data_url(filename: str, data: bytes) -> str | None:
    """图片转 data URL，供前端预览（后端不落盘原始图片）."""
    extension = _extension(filename).lstrip(".")
    if extension not in {e.lstrip(".") for e in IMAGE_EXTENSIONS}:
        return None
    import base64

    mime = "jpeg" if extension in {"jpg", "jpeg"} else extension
    encoded = base64.b64encode(data).decode("ascii")
    return f"data:image/{mime};base64,{encoded}"


def extract_image_data_urls(text: str) -> list[str]:
    """从文档正文中提取原型图 data URL（多模态生成时使用）."""
    urls: list[str] = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if stripped.startswith(IMAGE_CONTENT_PREFIX):
            url = stripped[len(IMAGE_CONTENT_PREFIX):].strip()
            if url.startswith("data:image/"):
                urls.append(url)
    return urls


def strip_image_markers(text: str) -> str:
    """去掉正文里的原型图标记，只保留可读文本.

    提示词里不宜塞入超长 base64，图片通过多模态通道单独发送。
    """
    lines = [
        line
        for line in (text or "").splitlines()
        if not line.strip().startswith(IMAGE_CONTENT_PREFIX)
    ]
    return "\n".join(lines).strip()


def summarize_document(parsed: ParsedDocument) -> dict[str, Any]:
    """解析结果摘要，供 API 返回前端展示."""
    return {
        "filename": parsed.filename,
        "file_type": parsed.file_type,
        "file_size": parsed.file_size,
        "char_count": len(parsed.content),
        "preview": parsed.content[:500],
        "warnings": parsed.warnings,
        "is_empty": parsed.is_empty,
    }
