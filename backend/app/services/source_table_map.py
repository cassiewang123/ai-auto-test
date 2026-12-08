"""从被测模块源码里提取「接口 -> 表」对应关系.

自动造数如果只靠表名与用例文本猜对应关系，遇到 ``NPTS_NO_HEAD`` 对
``/noHead/page`` 这种命名差异就会全部落空。而源码本身就是权威依据：

    Controller.method  ->  XxxService.method
    XxxServiceImpl     ->  NptsXxxDao
    NptsXxxDao         ->  @Table(name = "NPTS_XXX")

按这条链路即可得到每个接口实际读写的表，无需人工维护映射文档。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

MAX_SCAN_FILES = 3000
MAX_FILE_BYTES = 1_500_000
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
}

JAVA_PACKAGE_RE = re.compile(r"^\s*package\s+([\w.]+)\s*;", re.M)
JAVA_CLASS_RE = re.compile(r"\b(?:class|interface)\s+([A-Za-z_][A-Za-z0-9_]*)")
TABLE_ANNOTATION_RE = re.compile(
    r"@Table\s*\(\s*(?:name\s*=\s*)?[\"']([^\"']+)[\"']"
)
CONTROLLER_CLASS_RE = re.compile(r"@(RestController|Controller)\b")
CLASS_MAPPING_RE = re.compile(r"@RequestMapping\s*\(\s*(?:value\s*=\s*)?[\"']([^\"']+)[\"']")
METHOD_MAPPING_RE = re.compile(
    r"@(Get|Post|Put|Patch|Delete)Mapping\s*\(\s*(?:value\s*=\s*)?[\"']([^\"']+)[\"']"
)
METHOD_DECL_RE = re.compile(
    r"\bpublic\s+[\w<>\[\],.?\s]+\s+([A-Za-z_][A-Za-z0-9_]*)\s*\("
)
# 字段注入：@Resource/@Autowired 后跟类型和变量名。修饰符可省略
# （项目里存在 `@Autowired DcrBillService dcrBillService;` 这种写法）
INJECTION_RE = re.compile(
    r"@(?:Resource|Autowired|Inject)\b[\s\S]{0,80}?"
    r"(?:(?:private|protected|public)\s+)?(?:final\s+)?"
    r"([A-Z][A-Za-z0-9_]*(?:<[^>]*>)?)\s+([a-z][A-Za-z0-9_]*)\s*(?:;|=)"
)
# 方法内的 service 调用：xxxService.yyy(
SERVICE_CALL_RE = re.compile(r"\b([a-z][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\s*\(")
# Service 实现里的 dao 调用
DAO_CALL_RE = re.compile(r"\b([a-z][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)\s*\(")
# 类继承：`class XxxServiceImpl extends DcrBaseService implements XxxService`
EXTENDS_CLASS_RE = re.compile(
    r"\bclass\s+[A-Za-z_][A-Za-z0-9_]*\s+extends\s+([A-Za-z_][A-Za-z0-9_]*)"
)
# DAO 泛型：extends EpHibernateBaseRepository<NptsNoHead, Long>
DAO_ENTITY_RE = re.compile(r"extends\s+[\w.]*Repository\s*<\s*([A-Z][A-Za-z0-9_]*)")
# 原生 SQL 里的表名（from/join/insert into/update/delete from）
SQL_TABLE_RE = re.compile(
    r"\b(?:from|join|into|update|delete\s+from)\s+([A-Za-z_][A-Za-z0-9_$#]*)",
    re.IGNORECASE,
)
SQL_STOP_WORDS = {
    "select",
    "where",
    "dual",
    "values",
    "set",
    "as",
    "on",
    "and",
    "or",
    "left",
    "right",
    "inner",
    "outer",
    "group",
    "order",
}
# 代码里出现的表名通常带项目前缀（NPTS_ / T_ / V_），据此过滤误判
TABLE_NAME_PREFIXES = ("NPTS_", "T_", "V_", "C_", "EMS_", "COMPANY_", "SWGD_", "BOND_", "SAS_", "UPLOAD_")
# 方法体里直接使用的实体/模型类型（Spring Data 仓配风格）：
#   Specification<EmsPutrecResultModel>、Page<EmsPutrecBscModel>、
#   EmsPutrecDtModel.class、Root<EmsPutrecDtModel>
MODEL_REFERENCE_RE = re.compile(r"\b([A-Z][A-Za-z0-9_]*(?:Model|Entity|PO))\b")


@dataclass
class JavaType:
    """A parsed Java type: its name, annotations, injections and methods."""

    name: str
    package: str
    file: str
    is_controller: bool = False
    base_path: str = ""
    table_name: str | None = None
    # DAO 关联的实体类型名（DAO 本身通常没有 @Table）
    entity_type: str | None = None
    # 变量名 -> 类型名
    injections: dict[str, str] = field(default_factory=dict)
    # 方法名 -> 调用到的 (变量名, 方法名)
    method_calls: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    # 方法名 -> 方法体里出现的表名（原生 SQL）
    sql_tables: dict[str, set[str]] = field(default_factory=dict)
    # 方法名 -> 方法体里直接引用的实体/模型类型名
    model_refs: dict[str, set[str]] = field(default_factory=dict)
    # 方法名 -> [(HTTP 方法, 路径)]
    mappings: dict[str, list[tuple[str, str]]] = field(default_factory=dict)
    # 父类名（DAO 常声明在基类里）
    super_type: str | None = None

    @property
    def is_dao(self) -> bool:
        return self.name.endswith("Dao") or self.name.endswith("Repository")

    @property
    def is_service_impl(self) -> bool:
        return self.name.endswith("ServiceImpl")

    @property
    def is_service(self) -> bool:
        return self.name.endswith("Service")


def _read_text(path: Path) -> str:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            return ""
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def _extract_method_calls(body: str) -> list[tuple[str, str]]:
    calls: list[tuple[str, str]] = []
    for match in SERVICE_CALL_RE.finditer(body):
        calls.append((match.group(1), match.group(2)))
    return calls


def _split_methods(content: str) -> dict[str, str]:
    """Split a Java class body into ``method name -> body`` pairs."""
    result: dict[str, str] = {}
    for match in METHOD_DECL_RE.finditer(content):
        name = match.group(1)
        if name in {"if", "for", "while", "switch", "catch", "return"}:
            continue
        # 从方法声明开始，按大括号配对截取方法体
        index = content.find("{", match.end())
        if index < 0:
            continue
        depth = 0
        end = index
        for position in range(index, len(content)):
            char = content[position]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    end = position
                    break
        body = content[index : end + 1]
        if name in result:
            result[name] += body
        else:
            result[name] = body
    return result


def extract_sql_tables(text: str) -> set[str]:
    """Extract table names that appear in native SQL inside Java code."""
    tables: set[str] = set()
    for match in SQL_TABLE_RE.finditer(text):
        name = match.group(1).upper()
        if name.lower() in SQL_STOP_WORDS:
            continue
        if not name.startswith(TABLE_NAME_PREFIXES):
            continue
        tables.add(name)
    return tables


def parse_java_file(path: Path, root: Path) -> JavaType | None:
    content = _read_text(path)
    if not content:
        return None
    class_match = JAVA_CLASS_RE.search(content)
    if not class_match:
        return None
    package_match = JAVA_PACKAGE_RE.search(content)
    item = JavaType(
        name=class_match.group(1),
        package=package_match.group(1) if package_match else "",
        file=str(path.relative_to(root)),
    )
    table_match = TABLE_ANNOTATION_RE.search(content)
    if table_match:
        item.table_name = table_match.group(1).upper()
    entity_match = DAO_ENTITY_RE.search(content)
    if entity_match:
        item.entity_type = entity_match.group(1)
    # 父类：`class Xxx extends DcrBaseService`（DAO 常声明在基类）
    extends_match = EXTENDS_CLASS_RE.search(content)
    if extends_match:
        candidate = extends_match.group(1)
        if candidate not in {"BaseService", "Object"}:
            item.super_type = candidate
    if CONTROLLER_CLASS_RE.search(content):
        item.is_controller = True
        base = CLASS_MAPPING_RE.search(content)
        item.base_path = base.group(1) if base else ""

    for injection in INJECTION_RE.finditer(content):
        type_name = injection.group(1).split("<", 1)[0]
        item.injections[injection.group(2)] = type_name

    methods = _split_methods(content)
    for name, body in methods.items():
        item.method_calls[name] = _extract_method_calls(body)
        sql_tables = extract_sql_tables(body)
        if sql_tables:
            item.sql_tables[name] = sql_tables
        # 方法体里直接引用的 *Model / *Entity 类型
        model_tables = set()
        for model_name in MODEL_REFERENCE_RE.findall(body):
            model_tables.add(model_name)
        if model_tables:
            item.model_refs.setdefault(name, set()).update(model_tables)

    if item.is_controller:
        # 方法级映射：@XxxMapping 之后最近的方法声明
        for match in METHOD_MAPPING_RE.finditer(content):
            http_method = match.group(1).upper()
            route = match.group(2)
            following = content[match.end() : match.end() + 800]
            method_match = METHOD_DECL_RE.search(following)
            if not method_match:
                continue
            method_name = method_match.group(1)
            item.mappings.setdefault(method_name, []).append((http_method, route))
    return item


def scan_java_sources(source_path: str) -> dict[str, JavaType]:
    """Parse every Java file under ``source_path`` keyed by simple type name."""
    root = Path(source_path).expanduser()
    if not root.exists() or not root.is_dir():
        return {}
    types: dict[str, JavaType] = {}
    scanned = 0
    for current_root, directories, names in __import__("os").walk(root):
        directories[:] = [name for name in directories if name not in SKIP_DIRS]
        for name in names:
            if not name.endswith(".java"):
                continue
            scanned += 1
            if scanned > MAX_SCAN_FILES:
                break
            path = Path(current_root) / name
            try:
                parsed = parse_java_file(path, root)
            except Exception:  # noqa: BLE001 - one bad file must not abort
                continue
            if parsed is not None:
                types[parsed.name] = parsed
        if scanned > MAX_SCAN_FILES:
            break
    return types


def _resolve_service_impl(service_type: str, types: dict[str, JavaType]) -> JavaType | None:
    """Resolve ``XxxService`` to its implementation ``XxxServiceImpl``."""
    candidate = types.get(f"{service_type}Impl")
    if candidate is not None:
        return candidate
    return None


def _table_of_type(item: JavaType, types: dict[str, JavaType]) -> str | None:
    """Resolve the table behind a DAO/entity type."""
    if item.table_name:
        return item.table_name
    if item.entity_type:
        entity = types.get(item.entity_type)
        if entity is not None and entity.table_name:
            return entity.table_name
    # DAO 名 NptsNoHeadDao -> 实体 NptsNoHead
    if item.is_dao and item.name.endswith("Dao"):
        entity = types.get(item.name[: -len("Dao")])
        if entity is not None and entity.table_name:
            return entity.table_name
    return None


def _resolve_injection(
    item: JavaType, variable: str, types: dict[str, JavaType]
) -> str | None:
    """Resolve an injected variable, walking up the inheritance chain.

    ``DcrEdocServiceImpl extends DcrBaseService`` 把 DAO 声明在基类里，只看
    子类会漏掉全部表。
    """
    current: JavaType | None = item
    depth = 0
    while current is not None and depth <= 6:
        if variable in current.injections:
            return current.injections[variable]
        current = types.get(current.super_type) if current.super_type else None
        depth += 1
    return None


def _collect_tables_from_service(
    service: JavaType,
    method_name: str,
    types: dict[str, JavaType],
    visited: set[tuple[str, str]] | None = None,
    depth: int = 0,
) -> set[str]:
    """Walk service -> dao calls to collect tables touched by one method."""
    if visited is None:
        visited = set()
    key = (service.name, method_name)
    if key in visited or depth > 6:
        return set()
    visited.add(key)
    tables: set[str] = set(service.sql_tables.get(method_name, set()))
    # 方法体里直接引用的实体类型（Spring Data / Specification 风格）
    for model_name in service.model_refs.get(method_name, set()):
        model = types.get(model_name)
        if model is not None and model.table_name:
            tables.add(model.table_name)
    # 收集调用点：本类方法体 + 基类同名方法体（DAO 常声明在基类）
    call_sites: list[tuple[str, str]] = list(
        service.method_calls.get(method_name, [])
    )
    parent = types.get(service.super_type) if service.super_type else None
    if parent is not None:
        call_sites.extend(parent.method_calls.get(method_name, []))
        for model_name in parent.model_refs.get(method_name, set()):
            model = types.get(model_name)
            if model is not None and model.table_name:
                tables.add(model.table_name)
    for variable, called in call_sites:
        target_type_name = _resolve_injection(service, variable, types)
        if not target_type_name:
            continue
        target = types.get(target_type_name)
        if target is None:
            # 变量名与类型名在 Java 里大小写不同，尝试首字母大写匹配
            target = types.get(target_type_name[0].upper() + target_type_name[1:])
        if target is None:
            continue
        if target.is_dao:
            table = _table_of_type(target, types)
            if table:
                tables.add(table)
        elif target.is_service_impl or target.is_service:
            impl = target if target.is_service_impl else _resolve_service_impl(
                target.name, types
            )
            if impl is not None:
                # 每层调用用独立的 visited 分支，避免同一 Service 的不同方法
                # 互相把对方标记成"已访问"而漏掉表
                tables |= _collect_tables_from_service(
                    impl, called, types, set(visited), depth + 1
                )
    return tables


@dataclass
class EndpointTableMapping:
    """One controller endpoint and the tables it touches."""

    http_method: str
    path: str
    controller: str
    method: str
    tables: list[str] = field(default_factory=list)


def build_endpoint_table_map(
    source_path: str,
    types: dict[str, JavaType] | None = None,
) -> list[EndpointTableMapping]:
    """Build ``controller endpoint -> tables`` mappings from source code."""
    parsed = types if types is not None else scan_java_sources(source_path)
    if not parsed:
        return []
    result: list[EndpointTableMapping] = []
    for item in parsed.values():
        if not item.is_controller or not item.mappings:
            continue
        base = item.base_path.rstrip("/")
        for method_name, routes in item.mappings.items():
            tables: set[str] = set()
            for variable, called in item.method_calls.get(method_name, []):
                service_type = item.injections.get(variable)
                if not service_type:
                    continue
                service = parsed.get(service_type) or _resolve_service_impl(
                    service_type, parsed
                )
                if service is None:
                    continue
                impl = (
                    service
                    if service.is_service_impl
                    else _resolve_service_impl(service.name, parsed)
                )
                if impl is None:
                    continue
                tables |= _collect_tables_from_service(
                    impl, called, parsed, set()
                )
            ordered = sorted(tables)
            for http_method, route in routes:
                full_path = "/".join(
                    part.strip("/") for part in (base, route) if part and part != "/"
                )
                result.append(
                    EndpointTableMapping(
                        http_method=http_method,
                        path="/" + full_path.lstrip("/"),
                        controller=item.name,
                        method=method_name,
                        tables=ordered,
                    )
                )
    return result


def match_endpoint_tables(
    case_url: str,
    case_method: str,
    mappings: list[EndpointTableMapping],
) -> list[str]:
    """Find the tables for a case URL by matching the endpoint path.

    用例 URL 里可能带 base_url 前缀和真实 ID（``/v1/orders/123``），而源码里
    的映射是 ``/v1/orders/{id}``。这里把两侧都归一化成"{id}"再比较，并且
    允许用例路径比映射路径更长（前缀场景）。
    """
    if not case_url:
        return []
    normalized = re.sub(r"\{\{[^}]+\}\}", "", case_url)
    normalized = normalized.split("?", 1)[0]
    normalized = re.sub(r":[A-Za-z_][A-Za-z0-9_]*", "{id}", normalized)
    normalized = re.sub(r"\{[A-Za-z_][A-Za-z0-9_]*\}", "{id}", normalized)
    normalized = re.sub(r"/{2,}", "/", normalized).rstrip("/").lower()
    # 去掉域名前缀，只保留路径
    if "://" in normalized:
        normalized = "/" + normalized.split("://", 1)[1].split("/", 1)[-1]
    # 路段里的真实 ID（纯数字）或长编码视作占位符
    segments = [
        "{id}"
        if (seg.isdigit() and len(seg) >= 2)
        or (re.fullmatch(r"[0-9a-z]{6,}", seg) and any(ch.isdigit() for ch in seg))
        else seg
        for seg in normalized.split("/")
    ]
    normalized = "/".join(segments)

    method = (case_method or "").upper()

    best: tuple[int, EndpointTableMapping] | None = None
    for mapping in mappings:
        candidate = re.sub(r"\{[^}]+\}", "{id}", mapping.path).rstrip("/").lower()
        if not candidate:
            continue
        if candidate == normalized:
            score = 1000
        elif normalized.endswith(candidate):
            score = 800
        elif candidate in normalized:
            score = 600
        else:
            continue
        if mapping.http_method == method:
            score += 50
        if best is None or score > best[0]:
            best = (score, mapping)
    return list(best[1].tables) if best else []
