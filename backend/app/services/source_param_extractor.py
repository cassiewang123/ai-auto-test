"""从被测项目源码中提取接口传参契约（Java/Spring Boot 与 Python/FastAPI）.

只读扫描源码目录，不执行或修改任何文件。提取内容包括：
- HTTP 方法与归一化路由路径
- Path / Query / Header / Body 参数位置与字段名称（尊重序列化别名）
- 类型、必填性、长度/数值约束、默认值与字段描述
- 开放对象（Map / JSONObject / Object / 未找到定义的外部 DTO）标记，
  避免审计阶段对动态对象误报“未知字段”
"""

from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_SCAN_FILES = 3000
MAX_FILE_BYTES = 1_500_000
MAX_INHERIT_DEPTH = 5
MAX_NEST_DEPTH = 3

SKIP_DIRS = {
    ".git",
    ".gradle",
    ".idea",
    ".mvn",
    "build",
    "dist",
    "node_modules",
    "target",
    "__pycache__",
    ".venv",
    "venv",
}

JAVA_IGNORED_PARAM_TYPES = {
    "HttpServletRequest",
    "HttpServletResponse",
    "HttpSession",
    "ServletRequest",
    "ServletResponse",
    "BindingResult",
    "Errors",
    "Model",
    "ModelMap",
    "RedirectAttributes",
    "Principal",
    "Authentication",
    "Pageable",
    "Sort",
    "UriComponentsBuilder",
    "WebRequest",
    "NativeWebRequest",
    "OutputStream",
    "InputStream",
    "Writer",
    "Reader",
    "Locale",
    "TimeZone",
    "CurrentUser",
    "User",
    "UserDetails",
    "LoginUser",
    "SessionUser",
}

JAVA_SCALAR_TYPE_MAP = {
    "string": "string",
    "charsequence": "string",
    "character": "string",
    "char": "string",
    "uuid": "string",
    "int": "integer",
    "integer": "integer",
    "long": "integer",
    "short": "integer",
    "byte": "integer",
    "biginteger": "integer",
    "double": "number",
    "float": "number",
    "bigdecimal": "number",
    "number": "number",
    "boolean": "boolean",
    "localdate": "date",
    "sqldate": "date",
    "localdatetime": "datetime",
    "date": "datetime",
    "timestamp": "datetime",
    "offsetdatetime": "datetime",
    "zoneddatetime": "datetime",
    "instant": "datetime",
}

JAVA_OPEN_OBJECT_TYPES = {
    "Map",
    "HashMap",
    "LinkedHashMap",
    "TreeMap",
    "ConcurrentHashMap",
    "JSONObject",
    "ObjectNode",
    "JsonNode",
    "Object",
}

JAVA_ARRAY_TYPES = {
    "List",
    "ArrayList",
    "LinkedList",
    "Set",
    "HashSet",
    "LinkedHashSet",
    "Collection",
    "Iterable",
    "JSONArray",
    "ArrayNode",
}

JAVA_MULTIPART_TYPES = {
    "MultipartFile",
    "MultipartHttpServletRequest",
}

JAVA_INJECT_ANNOTATIONS = re.compile(r"@(?:Autowired|Resource|Inject|Value)\b")
JAVA_CLASS_HEADER_RE = re.compile(
    r"\b(?:public\s+|abstract\s+|final\s+)*(class|record)\s+([A-Za-z_][A-Za-z0-9_]*)"
    r"(?:\s*<\s*([A-Za-z0-9_,\s]+?)\s*>)?"
    r"(?:\s*\(([^)]*)\))?"
    r"(?:\s+extends\s+([A-Za-z_][A-Za-z0-9_.]*(?:<[^>]+>)?))?"
)
JAVA_CONTROLLER_RE = re.compile(r"@(?:RestController|Controller)\b")
JAVA_REQUEST_MAPPING_RE = re.compile(r"@RequestMapping\b")
JAVA_HTTP_MAPPING_RE = re.compile(
    r"@(Get|Post|Put|Patch|Delete|Request)Mapping\b"
)
JAVA_PATH_PARAM_RE = re.compile(r"\{([A-Za-z_][A-Za-z0-9_]*)(?::[^}]*)?\}")
JAVA_MAP_GET_RE = re.compile(
    r"\b([a-zA-Z_][A-Za-z0-9_]*)\.(?:get|getString|getInteger|getLong|getBoolean|"
    r"getBigDecimal|getJSONObject|getJSONArray|getOrDefault|containsKey)\s*\(\s*[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']"
)

PY_IGNORED_TYPES = {
    "Request",
    "Response",
    "BackgroundTasks",
    "Session",
    "AsyncSession",
    "User",
    "WebSocket",
}

PY_SCALAR_TYPE_MAP = {
    "str": "string",
    "int": "integer",
    "float": "number",
    "decimal": "number",
    "bool": "boolean",
    "date": "date",
    "datetime": "datetime",
    "uuid": "string",
    "any": "any",
    "object": "any",
}


@dataclass
class FieldConstraint:
    """字段级传参契约与校验约束."""

    name: str
    java_name: str
    type_name: str
    raw_type: str
    required: bool = False
    default_value: Any = None
    max_length: int | None = None
    min_length: int | None = None
    minimum: float | None = None
    maximum: float | None = None
    exclusive_minimum: float | None = None
    exclusive_maximum: float | None = None
    description: str | None = None
    item_type: str | None = None
    enum_values: list[Any] = field(default_factory=list)
    item_enum_values: list[Any] = field(default_factory=list)
    # 联合类型（Union[A, B] / A | B）：按源码顺序保留的合法类型分支
    allowed_types: list[str] = field(default_factory=list)
    # 联合类型中受 enum_values 约束的分支类型（如 Literal 分支）
    enum_types: list[str] = field(default_factory=list)
    # dict[str, T] / Map<String, T> 的值类型约束
    value_type: str | None = None
    value_enum_values: list[Any] = field(default_factory=list)
    nested_fields: list[FieldConstraint] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "java_name": self.java_name,
            "type_name": self.type_name,
            "raw_type": self.raw_type,
            "required": self.required,
            "default_value": self.default_value,
            "max_length": self.max_length,
            "min_length": self.min_length,
            "minimum": self.minimum,
            "maximum": self.maximum,
            "exclusive_minimum": self.exclusive_minimum,
            "exclusive_maximum": self.exclusive_maximum,
            "description": self.description,
            "item_type": self.item_type,
            "enum_values": list(self.enum_values),
            "item_enum_values": list(self.item_enum_values),
            "allowed_types": list(self.allowed_types),
            "enum_types": list(self.enum_types),
            "value_type": self.value_type,
            "value_enum_values": list(self.value_enum_values),
            "nested_fields": [item.to_dict() for item in self.nested_fields],
        }


@dataclass
class EndpointParamContract:
    """单个控制器接口的完整传参契约."""

    http_method: str
    path: str
    controller: str
    method_name: str
    file: str
    line: int | None = None
    path_params: list[FieldConstraint] = field(default_factory=list)
    query_params: list[FieldConstraint] = field(default_factory=list)
    form_params: list[FieldConstraint] = field(default_factory=list)
    header_params: list[FieldConstraint] = field(default_factory=list)
    body_type_name: str | None = None
    body_is_array: bool = False
    body_is_open: bool = False
    body_required: bool = False
    body_fields: list[FieldConstraint] = field(default_factory=list)
    has_multipart_file: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "http_method": self.http_method,
            "path": self.path,
            "controller": self.controller,
            "method_name": self.method_name,
            "file": self.file,
            "line": self.line,
            "path_params": [item.to_dict() for item in self.path_params],
            "query_params": [item.to_dict() for item in self.query_params],
            "form_params": [item.to_dict() for item in self.form_params],
            "header_params": [item.to_dict() for item in self.header_params],
            "body_type_name": self.body_type_name,
            "body_is_array": self.body_is_array,
            "body_is_open": self.body_is_open,
            "body_required": self.body_required,
            "body_fields": [item.to_dict() for item in self.body_fields],
            "has_multipart_file": self.has_multipart_file,
        }


@dataclass
class SourceContractIndex:
    """源码扫描得到的契约索引."""

    contracts: list[EndpointParamContract] = field(default_factory=list)
    dto_count: int = 0


@dataclass
class _JavaClassInfo:
    name: str
    kind: str  # "class" | "record"
    file: str
    type_params: list[str]
    super_raw: str | None
    raw_fields: list[tuple[str, str, str, str | None]]  # (annotations, raw_type, name, default_expr)
    content: str
    is_controller: bool = False


def _strip_java_comments(source: str) -> str:
    """保留字符串字面量与换行符，去掉 // 与 /* ... */ 注释."""
    out: list[str] = []
    i = 0
    n = len(source)
    in_str: str | None = None
    while i < n:
        ch = source[i]
        nxt = source[i + 1] if i + 1 < n else ""
        if in_str:
            out.append(ch)
            if ch == "\\" and i + 1 < n:
                out.append(nxt)
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            out.append(ch)
            i += 1
            continue
        if ch == "/" and nxt == "/":
            while i < n and source[i] != "\n":
                i += 1
            continue
        if ch == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (source[i] == "*" and source[i + 1] == "/"):
                if source[i] == "\n":
                    out.append("\n")
                i += 1
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _find_matching(text: str, start: int, open_ch: str, close_ch: str) -> int:
    """从 open_ch 位置查找匹配的 close_ch 位置，跳过字符串字面量."""
    if start < 0 or start >= len(text) or text[start] != open_ch:
        return -1
    depth = 0
    in_str: str | None = None
    i = start
    n = len(text)
    while i < n:
        ch = text[i]
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            i += 1
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return i
        i += 1
    return -1


def _split_top_level(text: str, sep: str = ",") -> list[str]:
    """按顶层分隔符拆分，忽略 (), <>, {}, [], 以及字符串内部."""
    parts: list[str] = []
    buf: list[str] = []
    paren = angle = brace = bracket = 0
    in_str: str | None = None
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_str:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(text[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "(":
            paren += 1
        elif ch == ")":
            paren = max(0, paren - 1)
        elif ch == "<":
            angle += 1
        elif ch == ">":
            angle = max(0, angle - 1)
        elif ch == "{":
            brace += 1
        elif ch == "}":
            brace = max(0, brace - 1)
        elif ch == "[":
            bracket += 1
        elif ch == "]":
            bracket = max(0, bracket - 1)
        elif ch == sep and paren == angle == brace == bracket == 0:
            item = "".join(buf).strip()
            if item:
                parts.append(item)
            buf = []
            i += 1
            continue
        buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _split_type_and_generic(raw_type: str) -> tuple[str, list[str]]:
    cleaned = re.sub(r"\s+", " ", raw_type.strip())
    if cleaned.endswith("..."):
        cleaned = cleaned[:-3].strip() + "[]"
    angle_idx = cleaned.find("<")
    if angle_idx < 0:
        base = cleaned.split(".")[-1].strip()
        return base, []
    base = cleaned[:angle_idx].split(".")[-1].strip()
    close_idx = _find_matching(cleaned, angle_idx, "<", ">")
    inner = cleaned[angle_idx + 1 : close_idx] if close_idx > angle_idx else ""
    args = [arg.strip() for arg in _split_top_level(inner) if arg.strip()]
    return base, args


def _normalize_java_type(raw_type: str) -> tuple[str, str | None, str | None]:
    """返回 (normalized_type, element_or_dto_type, generic_arg_type)."""
    stripped = raw_type.strip()
    if stripped.endswith("[]"):
        inner = stripped[:-2].strip()
        inner_base, _ = _split_type_and_generic(inner)
        elem = JAVA_SCALAR_TYPE_MAP.get(inner_base.lower(), inner_base)
        return "array", elem, None
    base, args = _split_type_and_generic(stripped)
    lower = base.lower()
    if lower in JAVA_SCALAR_TYPE_MAP:
        return JAVA_SCALAR_TYPE_MAP[lower], None, None
    if base in JAVA_ARRAY_TYPES:
        item_raw = args[0] if args else "any"
        item_base, _ = _split_type_and_generic(item_raw)
        item_norm = JAVA_SCALAR_TYPE_MAP.get(item_base.lower(), item_base)
        return "array", item_norm, item_raw
    if base in JAVA_OPEN_OBJECT_TYPES:
        return "object", base, None
    return "object", base, args[0] if args else None


def _extract_java_map_value_type(raw_type: str) -> str | None:
    """提取 Java Map<String, V> 的值类型 V 的规范化类型."""
    base, args = _split_type_and_generic(raw_type)
    if base not in JAVA_OPEN_OBJECT_TYPES or len(args) < 2:
        return None
    value_raw = args[-1]
    v_base, _ = _split_type_and_generic(value_raw)
    lower = v_base.lower()
    if lower in JAVA_SCALAR_TYPE_MAP:
        return JAVA_SCALAR_TYPE_MAP[lower]
    if v_base in JAVA_ARRAY_TYPES:
        return "array"
    if v_base in JAVA_OPEN_OBJECT_TYPES:
        return "object"
    return "object"


def _parse_literal(expr: str | None) -> Any:
    if expr is None:
        return None
    raw = expr.strip()
    if not raw or raw in {"null", "this"}:
        return None
    if raw in {"true", "True"}:
        return True
    if raw in {"false", "False"}:
        return False
    m_str = re.fullmatch(r'"((?:\\.|[^"\\])*)"', raw)
    if m_str:
        return m_str.group(1)
    m_int = re.fullmatch(r"-?\d+[lL]?", raw)
    if m_int:
        try:
            return int(raw.rstrip("lL"))
        except ValueError:
            return None
    m_float = re.fullmatch(r"-?\d+\.\d+[fFdD]?", raw)
    if m_float:
        try:
            return float(raw.rstrip("fFdD"))
        except ValueError:
            return None
    return None


def _extract_annotation_args(text: str, name: str) -> str | None:
    match = re.search(rf"@{name}\b", text)
    if not match:
        return None
    pos = match.end()
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos < len(text) and text[pos] == "(":
        end = _find_matching(text, pos, "(", ")")
        if end > pos:
            return text[pos + 1 : end]
    return ""


def _extract_all_annotations(text: str) -> list[tuple[str, str]]:
    """提取文本中所有注解及括号内容 [(name, args), ...]."""
    results: list[tuple[str, str]] = []
    i = 0
    n = len(text)
    in_str: str | None = None
    while i < n:
        ch = text[i]
        if in_str:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            i += 1
            continue
        if ch == "@":
            m = re.match(r"@([A-Za-z_][A-Za-z0-9_]*)", text[i:])
            if m:
                ann_name = m.group(1)
                pos = i + m.end()
                while pos < n and text[pos].isspace():
                    pos += 1
                if pos < n and text[pos] == "(":
                    end = _find_matching(text, pos, "(", ")")
                    if end > pos:
                        results.append((ann_name, text[pos + 1 : end]))
                        i = end + 1
                        continue
                results.append((ann_name, ""))
                i = pos
                continue
        i += 1
    return results


def _ann_str_attr(args: str, *keys: str, allow_positional: bool = True) -> str | None:
    if not args:
        return None
    for key in keys:
        m = re.search(rf"\b{key}\s*=\s*\"([^\"]*)\"", args)
        if m:
            return m.group(1)
    if allow_positional:
        stripped = args.strip()
        m_pos = re.match(r'^"([^"]*)"', stripped)
        if m_pos:
            return m_pos.group(1)
        m_arr = re.match(r'^\{\s*"([^"]*)"', stripped)
        if m_arr:
            return m_arr.group(1)
    return None


def _ann_int_attr(args: str, *keys: str) -> int | None:
    if not args:
        return None
    for key in keys:
        m = re.search(rf"\b{key}\s*=\s*(-?\d+)[lL]?", args)
        if m:
            try:
                return int(m.group(1))
            except ValueError:
                pass
    m_pos = re.fullmatch(r"\s*(-?\d+)[lL]?\s*", args)
    if m_pos:
        try:
            return int(m_pos.group(1))
        except ValueError:
            pass
    return None


def _ann_float_attr(args: str, *keys: str) -> float | None:
    if not args:
        return None
    for key in keys:
        m = re.search(rf"\b{key}\s*=\s*\"?(-?\d+(?:\.\d+)?)\"?", args)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                pass
    m_pos = re.fullmatch(r"\s*\"?(-?\d+(?:\.\d+)?)\"?\s*", args)
    if m_pos:
        try:
            return float(m_pos.group(1))
        except ValueError:
            pass
    return None


def _ann_bool_attr(args: str, key: str) -> bool | None:
    if not args:
        return None
    m = re.search(rf"\b{key}\s*=\s*(true|false)\b", args, re.I)
    if m:
        return m.group(1).lower() == "true"
    return None


def _extract_class_body_statements(class_body: str) -> list[str]:
    """按花括号深度 0 提取类体中的顶级字段声明语句（跳过方法/内部类）."""
    stmts: list[str] = []
    buf: list[str] = []
    brace = paren = angle = 0
    in_str: str | None = None
    i = 0
    n = len(class_body)
    while i < n:
        ch = class_body[i]
        if in_str:
            buf.append(ch)
            if ch == "\\" and i + 1 < n:
                buf.append(class_body[i + 1])
                i += 2
                continue
            if ch == in_str:
                in_str = None
            i += 1
            continue
        if ch in ('"', "'"):
            in_str = ch
            buf.append(ch)
            i += 1
            continue
        if ch == "(":
            paren += 1
            buf.append(ch)
        elif ch == ")":
            paren = max(0, paren - 1)
            buf.append(ch)
        elif ch == "<":
            angle += 1
            buf.append(ch)
        elif ch == ">":
            angle = max(0, angle - 1)
            buf.append(ch)
        elif ch == "{":
            brace += 1
            buf.append(ch)
        elif ch == "}":
            brace = max(0, brace - 1)
            buf.append(ch)
            if brace == 0 and paren == 0:
                # 方法或内部类体结束，丢弃缓冲
                buf = []
        elif ch == ";" and brace == 0 and paren == 0:
            stmt = "".join(buf).strip()
            if stmt:
                stmts.append(stmt)
            buf = []
        else:
            buf.append(ch)
        i += 1
    return stmts


def _split_annotations_and_decl(text: str) -> tuple[str, str]:
    """把一段字段/参数文本拆分为 (注解前缀, 声明主体)."""
    i = 0
    n = len(text)
    while i < n:
        while i < n and text[i].isspace():
            i += 1
        if i < n and text[i] == "@":
            m = re.match(r"@[A-Za-z_][A-Za-z0-9_.]*", text[i:])
            if not m:
                break
            i += m.end()
            while i < n and text[i].isspace():
                i += 1
            if i < n and text[i] == "(":
                end = _find_matching(text, i, "(", ")")
                if end > i:
                    i = end + 1
            continue
        break
    return text[:i].strip(), text[i:].strip()


def _parse_java_field_stmt(stmt: str) -> tuple[str, str, str, str | None] | None:
    """解析单个类字段声明语句，返回 (annotations, raw_type, name, default_expr)."""
    if not stmt or stmt.startswith(("package ", "import ")):
        return None
    ann_part, decl = _split_annotations_and_decl(stmt)
    if JAVA_INJECT_ANNOTATIONS.search(ann_part):
        return None
    # 处理注解夹在修饰符之间的情况：private @NotNull String foo;
    if re.search(r"\b(?:static|final)\b", decl) and "serialVersionUID" in decl:
        return None
    if re.search(r"\bstatic\b", decl):
        return None
    if re.search(r"\b(?:class|interface|enum|record)\b", decl):
        return None

    # 剥离可能出现在修饰符后的行内注解
    inline_anns = [
        f"@{n}({a})" if a else f"@{n}"
        for n, a in _extract_all_annotations(decl)
    ]
    if any(JAVA_INJECT_ANNOTATIONS.search(item) for item in inline_anns):
        return None
    all_anns = f"{ann_part} {' '.join(inline_anns)}".strip()

    # 去除行内注解以便解析类型和变量名
    cleaned_decl = re.sub(r"@[A-Za-z_][A-Za-z0-9_.]*(?:\([^)]*\))?", " ", decl)
    cleaned_decl = re.sub(
        r"\b(?:private|protected|public|final|transient|volatile)\b",
        " ",
        cleaned_decl,
    )
    cleaned_decl = re.sub(r"\s+", " ", cleaned_decl).strip()
    if not cleaned_decl:
        return None

    default_expr: str | None = None
    eq_idx = -1
    paren = angle = 0
    in_str: str | None = None
    for idx, ch in enumerate(cleaned_decl):
        if in_str:
            if ch == "\\" and idx + 1 < len(cleaned_decl):
                continue
            if ch == in_str:
                in_str = None
            continue
        if ch in ('"', "'"):
            in_str = ch
        elif ch == "(":
            paren += 1
        elif ch == ")":
            paren = max(0, paren - 1)
        elif ch == "<":
            angle += 1
        elif ch == ">":
            angle = max(0, angle - 1)
        elif ch == "=" and paren == angle == 0:
            eq_idx = idx
            break
    if eq_idx >= 0:
        default_expr = cleaned_decl[eq_idx + 1 :].strip()
        cleaned_decl = cleaned_decl[:eq_idx].strip()

    if "(" in cleaned_decl or ")" in cleaned_decl:
        return None
    m_field = re.fullmatch(
        r"([A-Za-z_][A-Za-z0-9_.,<>\[\]\s?]+?)\s+([A-Za-z_][A-Za-z0-9_]*)",
        cleaned_decl,
    )
    if not m_field:
        return None
    raw_type = re.sub(r"\s+", " ", m_field.group(1)).strip()
    field_name = m_field.group(2).strip()
    if field_name in {"serialVersionUID", "log", "logger", "LOG", "LOGGER"}:
        return None
    if raw_type in {"Logger", "Log"}:
        return None
    return all_anns, raw_type, field_name, default_expr


def _parse_java_class_info(path: Path, root: Path) -> _JavaClassInfo | None:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return None
        raw_content = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    content = _strip_java_comments(raw_content)
    header_match = JAVA_CLASS_HEADER_RE.search(content)
    if not header_match:
        return None
    kind = header_match.group(1)
    class_name = header_match.group(2)
    type_params_raw = header_match.group(3) or ""
    record_components = header_match.group(4) or ""
    super_raw = header_match.group(5)
    type_params = [
        item.strip().split()[0]
        for item in _split_top_level(type_params_raw)
        if item.strip()
    ]
    raw_fields: list[tuple[str, str, str, str | None]] = []
    if kind == "record" and record_components:
        for comp in _split_top_level(record_components):
            parsed = _parse_java_field_stmt(comp)
            if parsed:
                raw_fields.append(parsed)
    else:
        brace_idx = content.find("{", header_match.end())
        if brace_idx >= 0:
            end_idx = _find_matching(content, brace_idx, "{", "}")
            if end_idx > brace_idx:
                body = content[brace_idx + 1 : end_idx]
                for stmt in _extract_class_body_statements(body):
                    parsed = _parse_java_field_stmt(stmt)
                    if parsed:
                        raw_fields.append(parsed)
    is_controller = bool(JAVA_CONTROLLER_RE.search(content))
    return _JavaClassInfo(
        name=class_name,
        kind=kind,
        file=str(path.relative_to(root)),
        type_params=type_params,
        super_raw=super_raw,
        raw_fields=raw_fields,
        content=content,
        is_controller=is_controller,
    )


def _apply_type_bindings(raw_type: str, bindings: dict[str, str]) -> str:
    if not bindings:
        return raw_type
    base, args = _split_type_and_generic(raw_type)
    if not args and base in bindings:
        return bindings[base]
    if args:
        replaced = [_apply_type_bindings(arg, bindings) for arg in args]
        return f"{base}<{', '.join(replaced)}>"
    return raw_type


def _build_field_constraint(
    annotations: str,
    raw_type: str,
    java_name: str,
    default_expr: str | None,
    classes: dict[str, _JavaClassInfo],
    *,
    bindings: dict[str, str] | None = None,
    depth: int = 0,
    visited: set[str] | None = None,
) -> FieldConstraint:
    resolved_type = _apply_type_bindings(raw_type, bindings or {})
    type_name, elem_type, generic_arg = _normalize_java_type(resolved_type)
    anns = _extract_all_annotations(annotations)
    wire_name = java_name
    required = False
    min_length: int | None = None
    max_length: int | None = None
    minimum: float | None = None
    maximum: float | None = None
    description: str | None = None
    default_value = _parse_literal(default_expr)

    for ann_name, ann_args in anns:
        if ann_name in {"NotNull", "NotBlank", "NotEmpty"}:
            required = True
        elif ann_name == "JsonProperty":
            val = _ann_str_attr(ann_args, "value", "name")
            if val:
                wire_name = val
            req = _ann_bool_attr(ann_args, "required")
            if req is True:
                required = True
        elif ann_name == "JSONField":
            val = _ann_str_attr(ann_args, "name", "value")
            if val:
                wire_name = val
        elif ann_name in {"Size", "Length"}:
            min_v = _ann_int_attr(ann_args, "min")
            max_v = _ann_int_attr(ann_args, "max")
            if min_v is not None:
                min_length = min_v
            if max_v is not None:
                max_length = max_v
        elif ann_name == "Min":
            val = _ann_float_attr(ann_args, "value")
            if val is not None:
                minimum = val
        elif ann_name == "Max":
            val = _ann_float_attr(ann_args, "value")
            if val is not None:
                maximum = val
        elif ann_name == "DecimalMin":
            val = _ann_float_attr(ann_args, "value")
            if val is not None:
                minimum = val
        elif ann_name == "DecimalMax":
            val = _ann_float_attr(ann_args, "value")
            if val is not None:
                maximum = val
        elif ann_name == "Column":
            length_v = _ann_int_attr(ann_args, "length")
            if length_v is not None and max_length is None:
                max_length = length_v
            nullable_v = _ann_bool_attr(ann_args, "nullable")
            if nullable_v is False:
                required = True
        elif ann_name == "ApiModelProperty":
            desc = _ann_str_attr(ann_args, "value", "notes")
            if desc and not description:
                description = desc
            req = _ann_bool_attr(ann_args, "required")
            if req is True:
                required = True
        elif ann_name == "Schema":
            desc = _ann_str_attr(ann_args, "description", "title")
            if desc and not description:
                description = desc
            req = _ann_bool_attr(ann_args, "required")
            if req is True or "RequiredMode.REQUIRED" in ann_args:
                required = True

    nested_fields: list[FieldConstraint] = []
    seen = visited if visited is not None else set()
    if depth < MAX_NEST_DEPTH:
        target_raw = generic_arg if type_name == "array" else resolved_type
        if target_raw:
            target_base, target_args = _split_type_and_generic(target_raw)
            if (
                target_base in classes
                and target_base not in seen
                and target_base not in JAVA_OPEN_OBJECT_TYPES
                and target_base not in JAVA_ARRAY_TYPES
                and target_base.lower() not in JAVA_SCALAR_TYPE_MAP
            ):
                nested_fields = _resolve_java_class_fields(
                    target_base,
                    target_args,
                    classes,
                    depth=depth + 1,
                    visited=seen | {target_base},
                )

    map_value_type = (
        _extract_java_map_value_type(resolved_type) if type_name == "object" else None
    )
    return FieldConstraint(
        name=wire_name,
        java_name=java_name,
        type_name=type_name,
        raw_type=resolved_type,
        required=required,
        default_value=default_value,
        max_length=max_length,
        min_length=min_length,
        minimum=minimum,
        maximum=maximum,
        description=description,
        item_type=elem_type if type_name == "array" else None,
        value_type=map_value_type,
        nested_fields=nested_fields,
    )


def _resolve_java_class_fields(
    class_name: str,
    type_args: list[str],
    classes: dict[str, _JavaClassInfo],
    *,
    inherit_depth: int = 0,
    depth: int = 0,
    visited: set[str] | None = None,
) -> list[FieldConstraint]:
    info = classes.get(class_name)
    if info is None or inherit_depth > MAX_INHERIT_DEPTH:
        return []
    seen = visited if visited is not None else {class_name}
    bindings: dict[str, str] = {}
    for idx, param in enumerate(info.type_params):
        if idx < len(type_args):
            bindings[param] = type_args[idx]

    fields: list[FieldConstraint] = []
    seen_names: set[str] = set()
    if info.super_raw:
        super_base, super_args = _split_type_and_generic(info.super_raw)
        bound_super_args = [_apply_type_bindings(arg, bindings) for arg in super_args]
        if super_base in classes and super_base not in seen:
            for item in _resolve_java_class_fields(
                super_base,
                bound_super_args,
                classes,
                inherit_depth=inherit_depth + 1,
                depth=depth,
                visited=seen | {super_base},
            ):
                if item.name not in seen_names:
                    fields.append(item)
                    seen_names.add(item.name)

    for ann_str, raw_type, java_name, default_expr in info.raw_fields:
        fc = _build_field_constraint(
            ann_str,
            raw_type,
            java_name,
            default_expr,
            classes,
            bindings=bindings,
            depth=depth,
            visited=seen,
        )
        if fc.name in seen_names:
            # 子类覆盖父类同名字段
            fields = [existing for existing in fields if existing.name != fc.name]
        fields.append(fc)
        seen_names.add(fc.name)
    return fields


def _extract_mapping_paths(args: str) -> list[str]:
    if not args:
        return [""]
    paths: list[str] = []
    for key in ("value", "path"):
        m_arr = re.search(rf"\b{key}\s*=\s*\{{([^}}]*)\}}", args)
        if m_arr:
            paths.extend(re.findall(r'"([^"]*)"', m_arr.group(1)))
        m_str = re.search(rf'\b{key}\s*=\s*"([^"]*)"', args)
        if m_str:
            paths.append(m_str.group(1))
    if not paths:
        stripped = args.strip()
        m_arr = re.match(r"^\{([^}]*)\}", stripped)
        if m_arr:
            paths.extend(re.findall(r'"([^"]*)"', m_arr.group(1)))
        else:
            m_pos = re.match(r'^"([^"]*)"', stripped)
            if m_pos:
                paths.append(m_pos.group(1))
    return paths or [""]


def _extract_request_methods(ann_name: str, args: str) -> list[str]:
    if ann_name != "Request":
        return [ann_name.upper()]
    methods = re.findall(r"RequestMethod\.(GET|POST|PUT|PATCH|DELETE)", args)
    if methods:
        return list(dict.fromkeys(methods))
    return ["ANY"]


def _combine_paths(base: str, sub: str) -> str:
    parts = [p.strip("/") for p in (base, sub) if p and p.strip("/")]
    return "/" + "/".join(parts) if parts else "/"


def _parse_java_method_params(
    params_raw: str,
    method_body: str,
    classes: dict[str, _JavaClassInfo],
    path: str,
) -> tuple[
    list[FieldConstraint],
    list[FieldConstraint],
    list[FieldConstraint],
    str | None,
    bool,
    bool,
    bool,
    list[FieldConstraint],
    bool,
]:
    path_params: list[FieldConstraint] = []
    query_params: list[FieldConstraint] = []
    header_params: list[FieldConstraint] = []
    body_type_name: str | None = None
    body_is_array = False
    body_is_open = False
    body_required = False
    body_fields: list[FieldConstraint] = []
    has_multipart = False

    for param_chunk in _split_top_level(params_raw):
        ann_str, decl = _split_annotations_and_decl(param_chunk)
        # 跳过方法参数中穿插在修饰符后的注解（如 final @RequestBody Foo foo）
        inline_anns = _extract_all_annotations(decl)
        anns = _extract_all_annotations(ann_str) + inline_anns
        cleaned_decl = re.sub(r"@[A-Za-z_][A-Za-z0-9_.]*(?:\([^)]*\))?", " ", decl)
        cleaned_decl = re.sub(r"\bfinal\b", " ", cleaned_decl)
        cleaned_decl = re.sub(r"\s+", " ", cleaned_decl).strip()
        m_param = re.fullmatch(
            r"([A-Za-z_][A-Za-z0-9_.,<>\[\]\s?]+?)\s+([A-Za-z_][A-Za-z0-9_]*)",
            cleaned_decl,
        )
        if not m_param:
            continue
        raw_type = re.sub(r"\s+", " ", m_param.group(1)).strip()
        param_name = m_param.group(2).strip()
        base_type, type_args = _split_type_and_generic(raw_type)

        if base_type in JAVA_MULTIPART_TYPES or (
            base_type in JAVA_ARRAY_TYPES
            and type_args
            and _split_type_and_generic(type_args[0])[0] in JAVA_MULTIPART_TYPES
        ):
            has_multipart = True
            continue
        if base_type in JAVA_IGNORED_PARAM_TYPES:
            continue

        ann_map = {name: args for name, args in anns}
        norm_type, elem_type, _ = _normalize_java_type(raw_type)

        if "PathVariable" in ann_map:
            pv_args = ann_map["PathVariable"]
            wire_name = _ann_str_attr(pv_args, "value", "name") or param_name
            req = _ann_bool_attr(pv_args, "required")
            path_params.append(
                FieldConstraint(
                    name=wire_name,
                    java_name=param_name,
                    type_name=norm_type,
                    raw_type=raw_type,
                    required=True if req is None else req,
                    item_type=elem_type if norm_type == "array" else None,
                )
            )
            continue

        if "RequestHeader" in ann_map:
            rh_args = ann_map["RequestHeader"]
            wire_name = _ann_str_attr(rh_args, "value", "name") or param_name
            req = _ann_bool_attr(rh_args, "required")
            default_raw = _ann_str_attr(rh_args, "defaultValue", allow_positional=False)
            header_params.append(
                FieldConstraint(
                    name=wire_name,
                    java_name=param_name,
                    type_name=norm_type,
                    raw_type=raw_type,
                    required=(True if req is None else req) and default_raw is None,
                    default_value=default_raw,
                )
            )
            continue

        if "RequestBody" in ann_map:
            rb_args = ann_map["RequestBody"]
            req = _ann_bool_attr(rb_args, "required")
            body_required = True if req is None else req
            body_type_name = raw_type
            if norm_type == "array":
                body_is_array = True
                if type_args:
                    item_base, item_args = _split_type_and_generic(type_args[0])
                    if item_base in classes:
                        body_fields = _resolve_java_class_fields(item_base, item_args, classes)
                    elif item_base in JAVA_OPEN_OBJECT_TYPES:
                        body_is_open = True
                    else:
                        body_is_open = item_base.lower() not in JAVA_SCALAR_TYPE_MAP
                else:
                    body_is_open = True
            elif base_type in JAVA_OPEN_OBJECT_TYPES:
                body_is_open = True
                # 从方法体里扫描 param.get("key") 提示字段
                seen_hint: set[str] = set()
                for var, key in JAVA_MAP_GET_RE.findall(method_body):
                    if var == param_name and key not in seen_hint:
                        seen_hint.add(key)
                        body_fields.append(
                            FieldConstraint(
                                name=key,
                                java_name=key,
                                type_name="any",
                                raw_type="Object",
                                required=False,
                            )
                        )
            elif base_type in classes:
                body_fields = _resolve_java_class_fields(base_type, type_args, classes)
            elif norm_type == "object":
                # 源码内未找到定义的外部 DTO，按开放对象处理避免误报
                body_is_open = True
            continue

        if "RequestParam" in ann_map:
            rp_args = ann_map["RequestParam"]
            wire_name = _ann_str_attr(rp_args, "value", "name") or param_name
            req = _ann_bool_attr(rp_args, "required")
            default_raw = _ann_str_attr(rp_args, "defaultValue", allow_positional=False)
            if base_type in JAVA_OPEN_OBJECT_TYPES:
                continue
            query_params.append(
                FieldConstraint(
                    name=wire_name,
                    java_name=param_name,
                    type_name=norm_type,
                    raw_type=raw_type,
                    required=(True if req is None else req) and default_raw is None,
                    default_value=_parse_literal(default_raw) if default_raw is not None else None,
                    item_type=elem_type if norm_type == "array" else None,
                )
            )
            continue

        # @ModelAttribute 或无注解参数
        if base_type in classes:
            query_params.extend(_resolve_java_class_fields(base_type, type_args, classes))
        elif norm_type != "object" and base_type not in JAVA_OPEN_OBJECT_TYPES:
            query_params.append(
                FieldConstraint(
                    name=param_name,
                    java_name=param_name,
                    type_name=norm_type,
                    raw_type=raw_type,
                    required=False,
                    item_type=elem_type if norm_type == "array" else None,
                )
            )

    # 补全路由路径中的 {param}
    existing_path_names = {item.name for item in path_params}
    for path_var in JAVA_PATH_PARAM_RE.findall(path):
        if path_var not in existing_path_names:
            path_params.append(
                FieldConstraint(
                    name=path_var,
                    java_name=path_var,
                    type_name="string",
                    raw_type="String",
                    required=True,
                )
            )
            existing_path_names.add(path_var)

    return (
        path_params,
        query_params,
        header_params,
        body_type_name,
        body_is_array,
        body_is_open,
        body_required,
        body_fields,
        has_multipart,
    )


def _extract_java_controller_contracts(
    info: _JavaClassInfo,
    classes: dict[str, _JavaClassInfo],
) -> list[EndpointParamContract]:
    content = info.content
    header_match = JAVA_CLASS_HEADER_RE.search(content)
    if not header_match:
        return []
    class_prefix = content[: header_match.start()]
    base_paths = [""]
    for ann_name, ann_args in _extract_all_annotations(class_prefix):
        if ann_name == "RequestMapping":
            base_paths = _extract_mapping_paths(ann_args)

    brace_idx = content.find("{", header_match.end())
    if brace_idx < 0:
        return []
    end_idx = _find_matching(content, brace_idx, "{", "}")
    if end_idx <= brace_idx:
        return []

    class_body = content[brace_idx + 1 : end_idx]
    body_offset = brace_idx + 1
    contracts: list[EndpointParamContract] = []

    for match in JAVA_HTTP_MAPPING_RE.finditer(class_body):
        ann_name = match.group(1)
        pos = match.end()
        while pos < len(class_body) and class_body[pos].isspace():
            pos += 1
        ann_args = ""
        if pos < len(class_body) and class_body[pos] == "(":
            close = _find_matching(class_body, pos, "(", ")")
            if close > pos:
                ann_args = class_body[pos + 1 : close]
                pos = close + 1
        # 查找该映射注解之后的第一个方法签名
        lookahead = class_body[pos : pos + 1200]
        # 跳过中间其它注解（如 @ApiOperation / @Operation / @Transactional）
        scan = 0
        while scan < len(lookahead):
            while scan < len(lookahead) and lookahead[scan].isspace():
                scan += 1
            if scan < len(lookahead) and lookahead[scan] == "@":
                m_ann = re.match(r"@[A-Za-z_][A-Za-z0-9_.]*", lookahead[scan:])
                if not m_ann:
                    break
                scan += m_ann.end()
                while scan < len(lookahead) and lookahead[scan].isspace():
                    scan += 1
                if scan < len(lookahead) and lookahead[scan] == "(":
                    close = _find_matching(lookahead, scan, "(", ")")
                    if close > scan:
                        scan = close + 1
                continue
            break
        sig_slice = lookahead[scan:]
        m_method = re.match(
            r"(?:public|protected|private)?\s*(?:<[^>]+>\s*)?[\w<>\[\],.?@\s]+?\s+([A-Za-z_][A-Za-z0-9_]*)\s*\(",
            sig_slice,
        )
        if not m_method:
            continue
        method_name = m_method.group(1)
        if method_name in {"if", "for", "while", "switch", "catch", "return"}:
            continue
        open_paren = scan + m_method.end() - 1
        close_paren = _find_matching(lookahead, open_paren, "(", ")")
        if close_paren < open_paren:
            continue
        params_raw = lookahead[open_paren + 1 : close_paren]
        body_open = class_body.find("{", pos + close_paren)
        method_body = ""
        if body_open >= 0 and body_open - (pos + close_paren) < 200:
            body_close = _find_matching(class_body, body_open, "{", "}")
            if body_close > body_open:
                method_body = class_body[body_open + 1 : body_close]

        line = content[: body_offset + match.start()].count("\n") + 1
        methods = _extract_request_methods(ann_name, ann_args)
        sub_paths = _extract_mapping_paths(ann_args)

        for bp in base_paths:
            for sp in sub_paths:
                full_path = _combine_paths(bp, sp)
                (
                    path_params,
                    query_params,
                    header_params,
                    body_type_name,
                    body_is_array,
                    body_is_open,
                    body_required,
                    body_fields,
                    has_multipart,
                ) = _parse_java_method_params(params_raw, method_body, classes, full_path)
                for http_method in methods:
                    contracts.append(
                        EndpointParamContract(
                            http_method=http_method,
                            path=full_path,
                            controller=info.name,
                            method_name=method_name,
                            file=info.file,
                            line=line,
                            path_params=path_params,
                            query_params=query_params,
                            header_params=header_params,
                            body_type_name=body_type_name,
                            body_is_array=body_is_array,
                            body_is_open=body_is_open,
                            body_required=body_required,
                            body_fields=body_fields,
                            has_multipart_file=has_multipart,
                        )
                    )
    return contracts


# ---------------------------------------------------------------------------
# Python / FastAPI 解析
# ---------------------------------------------------------------------------


def _infer_literal_type(values: list[Any]) -> str:
    if not values:
        return "any"
    if all(isinstance(v, bool) for v in values):
        return "boolean"
    if all(isinstance(v, int) and not isinstance(v, bool) for v in values):
        return "integer"
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
        return "number"
    if all(isinstance(v, str) for v in values):
        return "string"
    return "any"


def _py_extract_literal_values(node: ast.expr) -> list[Any]:
    elts = list(node.elts) if isinstance(node, ast.Tuple) else [node]
    values: list[Any] = []
    for el in elts:
        if isinstance(el, ast.Constant) and el.value is not Ellipsis:
            values.append(el.value)
        elif (
            isinstance(el, ast.UnaryOp)
            and isinstance(el.op, ast.USub)
            and isinstance(el.operand, ast.Constant)
            and isinstance(el.operand.value, (int, float))
        ):
            values.append(-el.operand.value)
    return values


@dataclass
class _PyAnnotationSpec:
    type_name: str = "any"
    is_optional: bool = False
    inner: str | None = None
    raw: str = "Any"
    enum_values: list[Any] = field(default_factory=list)
    allowed_types: list[str] = field(default_factory=list)
    enum_types: list[str] = field(default_factory=list)
    value_type: str | None = None
    value_enum_values: list[Any] = field(default_factory=list)
    item_enum_values: list[Any] = field(default_factory=list)

    def with_optional(self) -> "_PyAnnotationSpec":
        return _PyAnnotationSpec(
            type_name=self.type_name,
            is_optional=True,
            inner=self.inner,
            raw=self.raw,
            enum_values=list(self.enum_values),
            allowed_types=list(self.allowed_types),
            enum_types=list(self.enum_types),
            value_type=self.value_type,
            value_enum_values=list(self.value_enum_values),
            item_enum_values=list(self.item_enum_values),
        )


def _py_is_none_annotation(node: ast.expr | None) -> bool:
    if node is None:
        return False
    if isinstance(node, ast.Constant) and node.value is None:
        return True
    return ast.unparse(node) in {"None", "NoneType"}


def _py_flatten_union_nodes(node: ast.expr) -> list[ast.expr]:
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return _py_flatten_union_nodes(node.left) + _py_flatten_union_nodes(node.right)
    if isinstance(node, ast.Subscript):
        base = ast.unparse(node.value).split(".")[-1]
        if base == "Union" and isinstance(node.slice, ast.Tuple):
            result: list[ast.expr] = []
            for elt in node.slice.elts:
                result.extend(_py_flatten_union_nodes(elt))
            return result
    return [node]


def _py_annotation_spec(node: ast.expr | None) -> _PyAnnotationSpec:
    """解析 Python 类型注解，保留 Union/Optional/Literal/dict 值类型等约束."""
    if node is None:
        return _PyAnnotationSpec()
    raw = ast.unparse(node)

    # Annotated[X, ...] 解包（支持多层嵌套）
    while (
        isinstance(node, ast.Subscript)
        and ast.unparse(node.value).split(".")[-1] == "Annotated"
        and isinstance(node.slice, ast.Tuple)
        and node.slice.elts
    ):
        node = node.slice.elts[0]

    # Optional[X] / Union[...] / X | Y
    if isinstance(node, ast.Subscript) and ast.unparse(node.value).split(".")[-1] == "Optional":
        inner = _py_annotation_spec(node.slice)
        return inner.with_optional()
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        branches = _py_flatten_union_nodes(node)
        return _py_build_union_spec(branches, raw)
    if isinstance(node, ast.Subscript) and ast.unparse(node.value).split(".")[-1] == "Union":
        branches = _py_flatten_union_nodes(node)
        return _py_build_union_spec(branches, raw)

    if isinstance(node, ast.Subscript):
        base = ast.unparse(node.value).split(".")[-1]
        if base == "Literal":
            lits = _py_extract_literal_values(node.slice)
            types: list[str] = []
            for lit in lits:
                t = _infer_literal_type([lit])
                if t not in types and t != "any":
                    types.append(t)
            if not types:
                types = [_infer_literal_type(lits)]
            return _PyAnnotationSpec(
                type_name=types[0],
                raw=raw,
                enum_values=lits,
                allowed_types=types if len(types) > 1 else [],
                enum_types=types,
            )
        if base in {"list", "List", "Sequence", "set", "Set", "tuple", "Tuple"}:
            slice_node = node.slice
            if base in {"tuple", "Tuple"} and isinstance(slice_node, ast.Tuple) and slice_node.elts:
                slice_node = slice_node.elts[0]
            inner_spec = _py_annotation_spec(slice_node)
            inner_val = inner_spec.inner or inner_spec.type_name
            return _PyAnnotationSpec(
                type_name="array",
                inner=inner_val,
                raw=raw,
                item_enum_values=list(inner_spec.enum_values),
            )
        if base in {"dict", "Dict", "Mapping", "MutableMapping"}:
            value_type: str | None = None
            value_enums: list[Any] = []
            if isinstance(node.slice, ast.Tuple) and len(node.slice.elts) >= 2:
                value_spec = _py_annotation_spec(node.slice.elts[1])
                value_type = value_spec.type_name
                value_enums = list(value_spec.enum_values)
            return _PyAnnotationSpec(
                type_name="object",
                inner="dict",
                raw=raw,
                value_type=value_type,
                value_enum_values=value_enums,
            )

    if isinstance(node, ast.Name):
        lower = node.id.lower()
        if lower in PY_SCALAR_TYPE_MAP:
            return _PyAnnotationSpec(
                type_name=PY_SCALAR_TYPE_MAP[lower], raw=raw
            )
        return _PyAnnotationSpec(type_name="object", inner=node.id, raw=raw)
    if isinstance(node, ast.Attribute):
        attr = node.attr
        lower = attr.lower()
        if lower in PY_SCALAR_TYPE_MAP:
            return _PyAnnotationSpec(
                type_name=PY_SCALAR_TYPE_MAP[lower], raw=raw
            )
        return _PyAnnotationSpec(type_name="object", inner=attr, raw=raw)
    if isinstance(node, ast.Constant) and node.value is None:
        return _PyAnnotationSpec()
    return _PyAnnotationSpec(raw=raw)


def _py_build_union_spec(branches: list[ast.expr], raw: str) -> _PyAnnotationSpec:
    has_none = any(_py_is_none_annotation(b) for b in branches)
    non_none = [b for b in branches if not _py_is_none_annotation(b)]
    if not non_none:
        return _PyAnnotationSpec(raw=raw)
    specs = [_py_annotation_spec(b) for b in non_none]
    if len(specs) == 1:
        spec = specs[0]
        spec.raw = raw
        return spec.with_optional() if has_none else spec

    allowed: list[str] = []
    enums: list[Any] = []
    enum_types: list[str] = []
    for spec in specs:
        branch_types = list(spec.allowed_types) or [spec.type_name]
        for t in branch_types:
            if t not in allowed:
                allowed.append(t)
        if spec.enum_values:
            for value in spec.enum_values:
                if value not in enums:
                    enums.append(value)
            for et in spec.enum_types or [spec.type_name]:
                if et not in enum_types:
                    enum_types.append(et)
    primary = specs[0]
    return _PyAnnotationSpec(
        type_name=primary.type_name,
        is_optional=has_none or any(s.is_optional for s in specs),
        inner=primary.inner,
        raw=raw,
        enum_values=enums,
        allowed_types=allowed,
        enum_types=enum_types,
        value_type=primary.value_type,
        value_enum_values=list(primary.value_enum_values),
    )


def _py_annotation_to_type(
    node: ast.expr | None,
) -> tuple[str, bool, str | None, str]:
    """返回 (normalized_type, is_optional, inner_name_or_item, raw_repr)."""
    spec = _py_annotation_spec(node)
    return spec.type_name, spec.is_optional, spec.inner, spec.raw


def _py_annotation_to_type_full(
    node: ast.expr | None,
) -> tuple[str, bool, str | None, str, list[Any]]:
    """返回 (normalized_type, is_optional, inner_name_or_item, raw_repr, enum_values)."""
    spec = _py_annotation_spec(node)
    return spec.type_name, spec.is_optional, spec.inner, spec.raw, spec.enum_values


def _py_const_value(
    node: ast.expr | None,
    py_enums: dict[str, tuple[str, list[Any], dict[str, Any]]] | None = None,
) -> tuple[bool, Any]:
    if node is None:
        return False, None
    if isinstance(node, ast.Constant):
        if node.value is Ellipsis:
            return False, None
        return True, node.value
    if (
        py_enums
        and isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id in py_enums
    ):
        member_map = py_enums[node.value.id][2]
        if node.attr in member_map:
            return True, member_map[node.attr]
    return False, None


def _py_extract_field_call(
    call: ast.Call,
    py_enums: dict[str, tuple[str, list[Any], dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    info: dict[str, Any] = {"has_default": False}
    if call.args:
        ok, val = _py_const_value(call.args[0], py_enums)
        if ok:
            info["has_default"] = True
            info["default"] = val
    for kw in call.keywords:
        if kw.arg == "default":
            ok, val = _py_const_value(kw.value, py_enums)
            if ok:
                info["has_default"] = True
                info["default"] = val
        elif kw.arg == "default_factory":
            info["has_default"] = True
        elif kw.arg == "alias" and isinstance(kw.value, ast.Constant):
            info["alias"] = kw.value.value
        elif kw.arg == "description" and isinstance(kw.value, ast.Constant):
            info["description"] = kw.value.value
        elif kw.arg in {"max_length", "min_length", "ge", "le", "gt", "lt"}:
            ok, val = _py_const_value(kw.value)
            if ok:
                info[kw.arg] = val
    return info


@dataclass
class _PyModuleInfo:
    rel_path: str
    dotted: str
    pkg_parts: list[str]
    routers: dict[str, str] = field(default_factory=dict)  # var_name -> local prefix
    imports: dict[str, tuple[str, str | None]] = field(default_factory=dict)  # alias -> (dotted_mod, attr)
    includes: list[tuple[str, str, str | None, str]] = field(default_factory=list)  # (parent_var, target_name, target_attr, prefix)
    raw_routes: list[tuple[str, str, str, str, int, ast.FunctionDef | ast.AsyncFunctionDef, str]] = field(default_factory=list)


def _py_rel_to_dotted(path: Path, root: Path) -> tuple[str, list[str]]:
    rel = path.relative_to(root)
    parts = list(rel.with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        pkg_parts = parts[:-1]
        return ".".join(pkg_parts), pkg_parts
    return ".".join(parts), parts[:-1]


def _resolve_py_import_module(pkg_parts: list[str], level: int, module: str | None) -> str:
    if level > 0:
        trim = max(0, level - 1)
        base_parts = pkg_parts[: len(pkg_parts) - trim] if trim <= len(pkg_parts) else []
        if module:
            return ".".join(base_parts + module.split("."))
        return ".".join(base_parts)
    return module or ""


def _resolve_include_target(
    mod: _PyModuleInfo,
    target_name: str,
    target_attr: str | None,
    dotted_to_mod: dict[str, _PyModuleInfo],
) -> tuple[str, str] | None:
    if target_attr is None and target_name in mod.routers:
        return (mod.rel_path, target_name)
    imp = mod.imports.get(target_name)
    if imp is None:
        return None
    imp_mod, imp_attr = imp
    if target_attr is None:
        # e.g. from routers.orders import router as orders_router
        if imp_attr and imp_mod in dotted_to_mod:
            return (dotted_to_mod[imp_mod].rel_path, imp_attr)
        # e.g. from routers import orders -> try mod routers.orders attr router
        if imp_mod in dotted_to_mod and "router" in dotted_to_mod[imp_mod].routers:
            return (dotted_to_mod[imp_mod].rel_path, "router")
        return None
    # e.g. orders.router where from routers import orders -> imp_mod="routers", imp_attr="orders"
    combined = f"{imp_mod}.{imp_attr}" if imp_attr else imp_mod
    if combined in dotted_to_mod:
        return (dotted_to_mod[combined].rel_path, target_attr)
    if imp_mod in dotted_to_mod:
        return (dotted_to_mod[imp_mod].rel_path, target_attr)
    return None


def _parse_python_enum_def(
    node: ast.ClassDef,
) -> tuple[str, list[Any], dict[str, Any]] | None:
    bases = [ast.unparse(b).split(".")[-1] for b in node.bases]
    if not any(b in {"Enum", "StrEnum", "IntEnum"} for b in bases):
        return None
    members: dict[str, Any] = {}
    values: list[Any] = []
    for stmt in node.body:
        if not isinstance(stmt, ast.Assign) or len(stmt.targets) != 1:
            continue
        target = stmt.targets[0]
        if not isinstance(target, ast.Name) or target.id.startswith("_"):
            continue
        ok, val = _py_const_value(stmt.value)
        if ok:
            members[target.id] = val
            values.append(val)
        elif (
            isinstance(stmt.value, ast.Call)
            and ast.unparse(stmt.value.func).split(".")[-1] == "auto"
        ):
            auto_val = target.id.lower() if "StrEnum" in bases else len(values) + 1
            members[target.id] = auto_val
            values.append(auto_val)
    if not values:
        return None
    if "IntEnum" in bases or "int" in bases:
        base_t = "integer"
    elif "StrEnum" in bases or "str" in bases:
        base_t = "string"
    else:
        base_t = _infer_literal_type(values)
    return base_t, values, members


def _parse_python_module(
    path: Path,
    root: Path,
    models: dict[str, tuple[list[str], list[FieldConstraint]]],
    routes: list[tuple[str, str, str, str, int, ast.FunctionDef | ast.AsyncFunctionDef, str]],
    modules: list[_PyModuleInfo] | None = None,
    py_enums: dict[str, tuple[str, list[Any], dict[str, Any]]] | None = None,
) -> None:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return
        source = path.read_text(encoding="utf-8", errors="ignore")
        tree = ast.parse(source)
    except (OSError, SyntaxError):
        return
    rel = str(path.relative_to(root))
    dotted, pkg_parts = _py_rel_to_dotted(path, root)
    mod_info = _PyModuleInfo(rel_path=rel, dotted=dotted, pkg_parts=pkg_parts)
    local_enums = py_enums if py_enums is not None else {}

    # Collect imports for cross-file include_router resolution
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            base_mod = _resolve_py_import_module(pkg_parts, node.level or 0, node.module)
            for alias in node.names:
                local = alias.asname or alias.name
                mod_info.imports[local] = (base_mod, alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    mod_info.imports[alias.asname] = (alias.name, None)
                else:
                    top = alias.name.split(".")[0]
                    mod_info.imports[top] = (top, None)
                    mod_info.imports[alias.name] = (alias.name, None)
        elif isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            func_name = ast.unparse(node.value.func).split(".")[-1]
            if func_name in {"APIRouter", "FastAPI"}:
                prefix = ""
                if func_name == "APIRouter":
                    for kw in node.value.keywords:
                        if kw.arg == "prefix" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                            prefix = kw.value.value
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        mod_info.routers[target.id] = prefix
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "include_router" and node.args:
                parent_var = ast.unparse(node.func.value).split(".")[-1]
                prefix = ""
                for kw in node.keywords:
                    if kw.arg == "prefix" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                        prefix = kw.value.value
                arg0 = node.args[0]
                if isinstance(arg0, ast.Name):
                    mod_info.includes.append((parent_var, arg0.id, None, prefix))
                elif isinstance(arg0, ast.Attribute) and isinstance(arg0.value, ast.Name):
                    mod_info.includes.append((parent_var, arg0.value.id, arg0.attr, prefix))

    # First collect Enum definitions in this module so models below can resolve Enum defaults
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            enum_info = _parse_python_enum_def(node)
            if enum_info is not None:
                local_enums[node.name] = enum_info

    router_prefixes = mod_info.routers
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            bases = [ast.unparse(b).split(".")[-1] for b in node.bases]
            if any(b in {"BaseModel", "Schema"} or b in models for b in bases):
                cls_fields: list[FieldConstraint] = []
                for stmt in node.body:
                    if not isinstance(stmt, ast.AnnAssign) or not isinstance(stmt.target, ast.Name):
                        continue
                    fname = stmt.target.id
                    spec = _py_annotation_spec(stmt.annotation)
                    norm_t, is_opt, inner, raw_t, enum_vals = (
                        spec.type_name,
                        spec.is_optional,
                        spec.inner,
                        spec.raw,
                        list(spec.enum_values),
                    )
                    allowed_types = list(spec.allowed_types)
                    enum_types = list(spec.enum_types)
                    value_type = spec.value_type
                    value_enums = list(spec.value_enum_values)
                    item_enum_vals = list(spec.item_enum_values)
                    if inner and inner in local_enums and "object" in (allowed_types or [norm_t]):
                        enum_t, enum_vs, _ = local_enums[inner]
                        if norm_t != "array":
                            norm_t = enum_t
                            enum_vals = list(enum_vs)
                            if enum_t not in enum_types:
                                enum_types.append(enum_t)
                            if allowed_types:
                                allowed_types = [
                                    enum_t if t == "object" else t for t in allowed_types
                                ]
                    if value_type == "object" and value_enums:
                        value_enums = list(value_enums)
                    wire_name = fname
                    default_val = None
                    has_default = False
                    min_len = max_len = None
                    minimum = maximum = None
                    excl_min = excl_max = None
                    desc = None
                    if isinstance(stmt.value, ast.Call) and ast.unparse(stmt.value.func).split(".")[-1] == "Field":
                        meta = _py_extract_field_call(stmt.value, local_enums)
                        has_default = bool(meta.get("has_default"))
                        default_val = meta.get("default")
                        if meta.get("alias"):
                            wire_name = str(meta["alias"])
                        if meta.get("description"):
                            desc = str(meta["description"])
                        max_len = meta.get("max_length")
                        min_len = meta.get("min_length")
                        minimum = meta.get("ge")
                        maximum = meta.get("le")
                        excl_min = meta.get("gt")
                        excl_max = meta.get("lt")
                    elif stmt.value is not None:
                        ok, val = _py_const_value(stmt.value, local_enums)
                        has_default = True
                        if ok:
                            default_val = val
                    cls_fields.append(
                        FieldConstraint(
                            name=wire_name,
                            java_name=fname,
                            type_name=norm_t,
                            raw_type=raw_t,
                            required=not is_opt and not has_default,
                            default_value=default_val,
                            max_length=max_len,
                            min_length=min_len,
                            minimum=minimum,
                            maximum=maximum,
                            exclusive_minimum=excl_min,
                            exclusive_maximum=excl_max,
                            description=desc,
                            item_type=inner if norm_t == "array" else None,
                            enum_values=enum_vals,
                            item_enum_values=item_enum_vals,
                            allowed_types=allowed_types,
                            enum_types=enum_types,
                            value_type=value_type,
                            value_enum_values=value_enums,
                        )
                    )
                models[node.name] = (bases, cls_fields)

        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
                    continue
                http_m = dec.func.attr.upper()
                if http_m not in {"GET", "POST", "PUT", "PATCH", "DELETE"}:
                    continue
                obj_name = ast.unparse(dec.func.value).split(".")[-1]
                sub_path = ""
                if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                    sub_path = dec.args[0].value
                mod_info.raw_routes.append((http_m, sub_path, obj_name, node.name, node.lineno, node, rel))
                prefix = router_prefixes.get(obj_name, "")
                full_path = _combine_paths(prefix, sub_path)
                routes.append((http_m, full_path, obj_name, node.name, node.lineno, node, rel))

    if modules is not None:
        modules.append(mod_info)


def _expand_py_routes_with_includes(
    modules: list[_PyModuleInfo],
) -> list[tuple[str, str, str, str, int, ast.FunctionDef | ast.AsyncFunctionDef, str]]:
    """Resolve same-file and cross-file include_router mount prefixes transitively."""
    dotted_to_mod = {m.dotted: m for m in modules if m.dotted}
    local_prefix: dict[tuple[str, str], str] = {}
    for m in modules:
        for var, pref in m.routers.items():
            local_prefix[(m.rel_path, var)] = pref

    # child_key -> list of (parent_key, mount_prefix)
    parents_map: dict[tuple[str, str], list[tuple[tuple[str, str], str]]] = {}
    for m in modules:
        for parent_var, tgt_name, tgt_attr, mount_pref in m.includes:
            resolved = _resolve_include_target(m, tgt_name, tgt_attr, dotted_to_mod)
            if resolved is None:
                continue
            parent_key = (m.rel_path, parent_var)
            parents_map.setdefault(resolved, []).append((parent_key, mount_pref))

    def _effective_prefixes(key: tuple[str, str], visited: set[tuple[str, str]]) -> list[str]:
        own = local_prefix.get(key, "")
        parents = [p for p in parents_map.get(key, []) if p[0] not in visited]
        if not parents:
            return [own]
        out: list[str] = []
        next_visited = visited | {key}
        for p_key, mount_pref in parents:
            for p_eff in _effective_prefixes(p_key, next_visited):
                combined = _combine_paths(_combine_paths(p_eff, mount_pref), own)
                if combined == "/":
                    combined = ""
                if combined not in out:
                    out.append(combined)
        return out or [own]

    resolved_routes: list[tuple[str, str, str, str, int, ast.FunctionDef | ast.AsyncFunctionDef, str]] = []
    seen_route: set[tuple[str, str, str, str]] = set()
    for m in modules:
        for http_m, sub_path, obj_name, fn_name, lineno, fn_node, rel in m.raw_routes:
            prefixes = _effective_prefixes((rel, obj_name), set())
            for pref in prefixes:
                full_path = _combine_paths(pref, sub_path)
                sig = (http_m, full_path, rel, fn_name)
                if sig in seen_route:
                    continue
                seen_route.add(sig)
                resolved_routes.append((http_m, full_path, obj_name, fn_name, lineno, fn_node, rel))
    return resolved_routes


def _extract_py_ref_name(raw_type: str) -> str:
    base_ref = re.sub(r"\s*\|\s*None\s*$", "", raw_type.strip())
    m_opt = re.fullmatch(r"(?:typing\.)?Optional\[(.+)\]", base_ref)
    if m_opt:
        base_ref = m_opt.group(1).strip()
    return base_ref.split(".")[-1]


def _resolve_py_model_fields(
    name: str,
    models: dict[str, tuple[list[str], list[FieldConstraint]]],
    visited: set[str] | None = None,
    py_enums: dict[str, tuple[str, list[Any], dict[str, Any]]] | None = None,
    *,
    depth: int = 0,
) -> list[FieldConstraint]:
    entry = models.get(name)
    if entry is None:
        return []
    seen = visited if visited is not None else {name}
    bases, own_fields = entry
    merged: list[FieldConstraint] = []
    seen_names: set[str] = set()
    for base in bases:
        if base in models and base not in seen:
            for item in _resolve_py_model_fields(
                base, models, seen | {base}, py_enums, depth=depth
            ):
                if item.name not in seen_names:
                    merged.append(item)
                    seen_names.add(item.name)
    for item in own_fields:
        resolved_type = item.type_name
        resolved_enums = list(item.enum_values)
        resolved_item_type = item.item_type
        resolved_item_enums = list(item.item_enum_values)
        resolved_nested = list(item.nested_fields)
        resolved_allowed_types = list(item.allowed_types)
        resolved_enum_types = list(item.enum_types)
        resolved_value_type = item.value_type
        resolved_value_enums = list(item.value_enum_values)

        if item.type_name == "object":
            ref_name = _extract_py_ref_name(item.raw_type)
            if py_enums and not resolved_enums and ref_name in py_enums:
                enum_t, enum_vs, _ = py_enums[ref_name]
                resolved_type = enum_t
                resolved_enums = list(enum_vs)
                if enum_t not in resolved_enum_types:
                    resolved_enum_types.append(enum_t)
                if resolved_allowed_types:
                    resolved_allowed_types = [
                        enum_t if t == "object" else t for t in resolved_allowed_types
                    ]
            elif (
                depth < MAX_NEST_DEPTH
                and ref_name in models
                and ref_name not in seen
                and not resolved_nested
            ):
                resolved_nested = _resolve_py_model_fields(
                    ref_name,
                    models,
                    seen | {ref_name},
                    py_enums,
                    depth=depth + 1,
                )
        elif item.type_name == "array" and item.item_type:
            if py_enums and item.item_type in py_enums:
                enum_t, enum_vs, _ = py_enums[item.item_type]
                resolved_item_type = enum_t
                resolved_item_enums = list(enum_vs)
                if resolved_item_type not in resolved_enum_types:
                    resolved_enum_types.append(resolved_item_type)
            elif (
                depth < MAX_NEST_DEPTH
                and item.item_type in models
                and item.item_type not in seen
                and not resolved_nested
            ):
                resolved_nested = _resolve_py_model_fields(
                    item.item_type,
                    models,
                    seen | {item.item_type},
                    py_enums,
                    depth=depth + 1,
                )

        resolved_item = FieldConstraint(
            name=item.name,
            java_name=item.java_name,
            type_name=resolved_type,
            raw_type=item.raw_type,
            required=item.required,
            default_value=item.default_value,
            max_length=item.max_length,
            min_length=item.min_length,
            minimum=item.minimum,
            maximum=item.maximum,
            exclusive_minimum=item.exclusive_minimum,
            exclusive_maximum=item.exclusive_maximum,
            description=item.description,
            item_type=resolved_item_type,
            enum_values=resolved_enums,
            item_enum_values=resolved_item_enums,
            allowed_types=resolved_allowed_types,
            enum_types=resolved_enum_types,
            value_type=resolved_value_type,
            value_enum_values=resolved_value_enums,
            nested_fields=resolved_nested,
        )
        if resolved_item.name in seen_names:
            merged = [existing for existing in merged if existing.name != resolved_item.name]
        merged.append(resolved_item)
        seen_names.add(resolved_item.name)
    return merged


def _unwrap_py_annotated(
    node: ast.expr | None,
) -> tuple[ast.expr | None, ast.Call | None]:
    if (
        isinstance(node, ast.Subscript)
        and ast.unparse(node.value).split(".")[-1] == "Annotated"
        and isinstance(node.slice, ast.Tuple)
        and len(node.slice.elts) >= 2
    ):
        inner_type = node.slice.elts[0]
        meta_call: ast.Call | None = None
        for meta in node.slice.elts[1:]:
            if isinstance(meta, ast.Call):
                callee = ast.unparse(meta.func).split(".")[-1]
                if callee in {"Query", "Path", "Header", "Body", "Form", "File", "Field", "Depends"}:
                    meta_call = meta
                    break
        return inner_type, meta_call
    return node, None


def _build_fastapi_contracts(
    models: dict[str, tuple[list[str], list[FieldConstraint]]],
    routes: list[tuple[str, str, str, str, int, ast.FunctionDef | ast.AsyncFunctionDef, str]],
    py_enums: dict[str, tuple[str, list[Any], dict[str, Any]]] | None = None,
) -> list[EndpointParamContract]:
    contracts: list[EndpointParamContract] = []
    for http_m, full_path, obj_name, fn_name, lineno, fn_node, rel in routes:
        path_vars = set(JAVA_PATH_PARAM_RE.findall(full_path))
        path_params: list[FieldConstraint] = []
        query_params: list[FieldConstraint] = []
        form_params: list[FieldConstraint] = []
        header_params: list[FieldConstraint] = []
        body_type_name: str | None = None
        body_is_array = False
        body_is_open = False
        body_required = False
        body_fields: list[FieldConstraint] = []
        has_multipart = False

        args = list(fn_node.args.args)
        defaults = list(fn_node.args.defaults)
        default_offset = len(args) - len(defaults)

        for idx, arg in enumerate(args):
            if arg.arg in {"self", "cls"}:
                continue
            default_node = defaults[idx - default_offset] if idx >= default_offset else None
            ann_node, ann_meta_call = _unwrap_py_annotated(arg.annotation)
            meta_call = ann_meta_call or (
                default_node if isinstance(default_node, ast.Call) else None
            )
            callee = (
                ast.unparse(meta_call.func).split(".")[-1]
                if isinstance(meta_call, ast.Call)
                else None
            )
            if callee == "Depends":
                continue

            spec = _py_annotation_spec(ann_node)
            norm_t, is_opt, inner, raw_t, enum_vals = (
                spec.type_name,
                spec.is_optional,
                spec.inner,
                spec.raw,
                list(spec.enum_values),
            )
            allowed_types = list(spec.allowed_types)
            enum_types = list(spec.enum_types)
            value_type = spec.value_type
            value_enums = list(spec.value_enum_values)
            item_enum_vals_ann = list(spec.item_enum_values)
            if py_enums and inner and inner in py_enums and norm_t != "array":
                norm_t, enum_vals = py_enums[inner][0], list(py_enums[inner][1])
                if norm_t not in enum_types:
                    enum_types.append(norm_t)
            if inner in PY_IGNORED_TYPES or raw_t.split(".")[-1] in PY_IGNORED_TYPES:
                continue
            if callee == "File" or "UploadFile" in raw_t:
                has_multipart = True
                continue

            has_default = False
            default_val = None
            wire_name = arg.arg
            max_len = min_len = None
            minimum = maximum = None
            excl_min = excl_max = None
            desc = None
            if isinstance(meta_call, ast.Call) and callee in {
                "Query", "Path", "Header", "Body", "Form", "Field"
            }:
                meta = _py_extract_field_call(meta_call, py_enums)
                has_default = bool(meta.get("has_default"))
                default_val = meta.get("default")
                if meta.get("alias"):
                    wire_name = str(meta["alias"])
                desc = meta.get("description")
                max_len = meta.get("max_length")
                min_len = meta.get("min_length")
                minimum = meta.get("ge")
                maximum = meta.get("le")
                excl_min = meta.get("gt")
                excl_max = meta.get("lt")
            elif default_node is not None and not isinstance(default_node, ast.Call):
                ok, val = _py_const_value(default_node, py_enums)
                has_default = True
                if ok:
                    default_val = val

            # Annotated[str, Form()] = "fallback" still has a default from default_node
            if (
                ann_meta_call is not None
                and default_node is not None
                and not isinstance(default_node, ast.Call)
            ):
                ok, val = _py_const_value(default_node, py_enums)
                has_default = True
                if ok:
                    default_val = val

            if callee == "Header":
                header_params.append(
                    FieldConstraint(
                        name=wire_name,
                        java_name=arg.arg,
                        type_name=norm_t,
                        raw_type=raw_t,
                        required=not is_opt and not has_default,
                        default_value=default_val,
                        description=desc,
                        enum_values=enum_vals,
                        allowed_types=allowed_types,
                        enum_types=enum_types,
                        value_type=value_type,
                        value_enum_values=value_enums,
                    )
                )
                continue

            item_type_val = inner if norm_t == "array" else None
            item_enum_vals: list[Any] = list(item_enum_vals_ann)
            if norm_t == "array" and py_enums and inner and inner in py_enums:
                item_type_val = py_enums[inner][0]
                item_enum_vals = list(py_enums[inner][1])

            if callee == "Form":
                has_multipart = True
                form_params.append(
                    FieldConstraint(
                        name=wire_name,
                        java_name=arg.arg,
                        type_name=norm_t,
                        raw_type=raw_t,
                        required=not is_opt and not has_default,
                        default_value=default_val,
                        max_length=max_len,
                        min_length=min_len,
                        minimum=minimum,
                        maximum=maximum,
                        exclusive_minimum=excl_min,
                        exclusive_maximum=excl_max,
                        description=desc,
                        item_type=item_type_val,
                        enum_values=enum_vals,
                        item_enum_values=item_enum_vals,
                        allowed_types=allowed_types,
                        enum_types=enum_types,
                        value_type=value_type,
                        value_enum_values=value_enums,
                    )
                )
                continue

            if arg.arg in path_vars or callee == "Path":
                path_params.append(
                    FieldConstraint(
                        name=wire_name,
                        java_name=arg.arg,
                        type_name=norm_t,
                        raw_type=raw_t,
                        required=True,
                        max_length=max_len,
                        min_length=min_len,
                        minimum=minimum,
                        maximum=maximum,
                        exclusive_minimum=excl_min,
                        exclusive_maximum=excl_max,
                        description=desc,
                        enum_values=enum_vals,
                        allowed_types=allowed_types,
                        enum_types=enum_types,
                        value_type=value_type,
                        value_enum_values=value_enums,
                    )
                )
            elif inner and inner in models:
                body_type_name = raw_t
                body_is_array = norm_t == "array"
                body_required = not is_opt and not has_default
                body_fields = _resolve_py_model_fields(inner, models, py_enums=py_enums)
            elif norm_t == "object" and inner == "dict":
                body_type_name = raw_t
                body_is_open = True
                body_required = not is_opt and not has_default
            elif callee == "Body":
                body_type_name = body_type_name or "Body"
                body_required = body_required or (not is_opt and not has_default)
                body_fields.append(
                    FieldConstraint(
                        name=wire_name,
                        java_name=arg.arg,
                        type_name=norm_t,
                        raw_type=raw_t,
                        required=not is_opt and not has_default,
                        default_value=default_val,
                        max_length=max_len,
                        min_length=min_len,
                        minimum=minimum,
                        maximum=maximum,
                        exclusive_minimum=excl_min,
                        exclusive_maximum=excl_max,
                        description=desc,
                        item_type=item_type_val,
                        enum_values=enum_vals,
                        item_enum_values=item_enum_vals,
                        allowed_types=allowed_types,
                        enum_types=enum_types,
                        value_type=value_type,
                        value_enum_values=value_enums,
                    )
                )
            else:
                query_params.append(
                    FieldConstraint(
                        name=wire_name,
                        java_name=arg.arg,
                        type_name=norm_t,
                        raw_type=raw_t,
                        required=not is_opt and not has_default,
                        default_value=default_val,
                        max_length=max_len,
                        min_length=min_len,
                        minimum=minimum,
                        maximum=maximum,
                        exclusive_minimum=excl_min,
                        exclusive_maximum=excl_max,
                        description=desc,
                        item_type=item_type_val,
                        enum_values=enum_vals,
                        item_enum_values=item_enum_vals,
                        allowed_types=allowed_types,
                        enum_types=enum_types,
                        value_type=value_type,
                        value_enum_values=value_enums,
                    )
                )

        existing_path = {p.name for p in path_params}
        for pv in path_vars:
            if pv not in existing_path:
                path_params.append(
                    FieldConstraint(
                        name=pv,
                        java_name=pv,
                        type_name="string",
                        raw_type="str",
                        required=True,
                    )
                )

        contracts.append(
            EndpointParamContract(
                http_method=http_m,
                path=full_path,
                controller=obj_name,
                method_name=fn_name,
                file=rel,
                line=lineno,
                path_params=path_params,
                query_params=query_params,
                form_params=form_params,
                header_params=header_params,
                body_type_name=body_type_name,
                body_is_array=body_is_array,
                body_is_open=body_is_open,
                body_required=body_required,
                body_fields=body_fields,
                has_multipart_file=has_multipart,
            )
        )
    return contracts


# ---------------------------------------------------------------------------
# 对外入口：构建索引 + 路由匹配
# ---------------------------------------------------------------------------


def build_source_contract_index(source_path: str) -> SourceContractIndex:
    """只读扫描源码目录，提取 Java/Spring Boot 与 Python/FastAPI 接口传参契约."""
    root = Path(source_path).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        return SourceContractIndex()

    java_classes: dict[str, _JavaClassInfo] = {}
    py_models: dict[str, tuple[list[str], list[FieldConstraint]]] = {}
    py_routes: list[tuple[str, str, str, str, int, ast.FunctionDef | ast.AsyncFunctionDef, str]] = []
    py_modules: list[_PyModuleInfo] = []
    py_enums: dict[str, tuple[str, list[Any], dict[str, Any]]] = {}
    scanned = 0

    for current_root, directories, names in os.walk(root):
        directories[:] = [name for name in directories if name not in SKIP_DIRS]
        for name in names:
            if scanned >= MAX_SCAN_FILES:
                break
            suffix = Path(name).suffix.lower()
            if suffix not in {".java", ".py"}:
                continue
            item = Path(current_root) / name
            try:
                if item.is_symlink() and not item.resolve().is_relative_to(root):
                    continue
            except OSError:
                continue
            scanned += 1
            if suffix == ".java":
                info = _parse_java_class_info(item, root)
                if info is not None:
                    java_classes[info.name] = info
            elif suffix == ".py":
                _parse_python_module(
                    item, root, py_models, py_routes, py_modules, py_enums
                )
        if scanned >= MAX_SCAN_FILES:
            break

    expanded_py_routes = _expand_py_routes_with_includes(py_modules) if py_modules else py_routes
    contracts: list[EndpointParamContract] = []
    for info in java_classes.values():
        if info.is_controller:
            contracts.extend(_extract_java_controller_contracts(info, java_classes))
    contracts.extend(_build_fastapi_contracts(py_models, expanded_py_routes, py_enums))

    dto_count = sum(1 for info in java_classes.values() if not info.is_controller) + len(py_models)
    return SourceContractIndex(contracts=contracts, dto_count=dto_count)


_UUID_SEG_RE = re.compile(
    r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
)
_HEX_ID_SEG_RE = re.compile(r"^[0-9a-f]{16,}$")


def _normalize_url_segments(raw_url: str, *, is_template: bool = False) -> list[str]:
    cleaned = raw_url.split("?", 1)[0].strip()
    if not is_template:
        if "://" in cleaned:
            after_scheme = cleaned.split("://", 1)[1]
            cleaned = "/" + after_scheme.split("/", 1)[1] if "/" in after_scheme else "/"
        # Only strip a leading base-URL placeholder like {{baseUrl}}/orders/...
        cleaned = re.sub(r"^\{\{\s*[A-Za-z0-9_.-]+\s*\}\}(?=/|$)", "", cleaned)
    # Normalize all remaining path placeholders to {id} (never delete them!)
    cleaned = re.sub(r"\{\{\s*[A-Za-z_][A-Za-z0-9_]*\s*\}\}", "{id}", cleaned)
    cleaned = re.sub(r"\{[A-Za-z_][A-Za-z0-9_]*(?::[^}]*)?\}", "{id}", cleaned)
    cleaned = re.sub(r":[A-Za-z_][A-Za-z0-9_]*", "{id}", cleaned)
    cleaned = re.sub(r"/{2,}", "/", cleaned).strip("/").lower()
    if not cleaned:
        return []
    out: list[str] = []
    for seg in cleaned.split("/"):
        if seg == "{id}":
            out.append("{id}")
        elif not is_template and (
            seg.isdigit()
            or _UUID_SEG_RE.fullmatch(seg)
            or (_HEX_ID_SEG_RE.fullmatch(seg) and any(ch.isdigit() for ch in seg))
        ):
            out.append("{id}")
        else:
            out.append(seg)
    return out


def _segments_match(case_sub: list[str], cand_segs: list[str]) -> tuple[bool, int]:
    if len(case_sub) != len(cand_segs):
        return False, 0
    literal_matches = 0
    for c_seg, p_seg in zip(case_sub, cand_segs, strict=True):
        if p_seg == "{id}":
            if not c_seg:
                return False, 0
        elif c_seg == p_seg:
            literal_matches += 1
        else:
            return False, 0
    return True, literal_matches


def match_endpoint_contract(
    case_url: str,
    case_method: str,
    contracts: list[EndpointParamContract],
) -> EndpointParamContract | None:
    """按分段精确/网关前缀后缀匹配契约，禁止子串误匹配与单词误归一为 {id}."""
    if not case_url or not contracts:
        return None
    case_segs = _normalize_url_segments(case_url, is_template=False)
    method = (case_method or "").upper()

    best: tuple[int, EndpointParamContract] | None = None
    for contract in contracts:
        cand_segs = _normalize_url_segments(contract.path, is_template=True)
        if not cand_segs:
            if not case_segs:
                score = 1000
            else:
                continue
        elif len(case_segs) == len(cand_segs):
            matched, literal_matches = _segments_match(case_segs, cand_segs)
            if not matched:
                continue
            score = 1000 + literal_matches * 10
        elif len(case_segs) > len(cand_segs) and any(s != "{id}" for s in cand_segs):
            matched, literal_matches = _segments_match(
                case_segs[-len(cand_segs) :], cand_segs
            )
            if not matched:
                continue
            score = 800 + len(cand_segs) * 10 + literal_matches * 5
        else:
            continue

        if contract.http_method == method or contract.http_method == "ANY":
            score += 50
        if best is None or score > best[0]:
            best = (score, contract)
    return best[1] if best else None
