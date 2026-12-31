"""基于源码契约与数据库元数据校验现有接口传参，并生成修正后的造数请求.

核心能力：
1. 判断现有传参是否正确（HTTP 方法、Query/Body 位置、必填项、字段名偏移、
   具体 DTO 的未知多余字段、类型冲突、长度超限、示例占位值）。
2. 当传参不正确时，严格按照源码契约重构请求，并按优先级造数：
   码表文档 -> 数据库真实样例 -> 源码默认值 -> 原合法值 -> 按约束兜底生成。
3. 保留模板占位符 ``{{var}}`` 兼容性：校验其已解析值而非字面量。
4. 防过度填充：查询类接口只补齐必填、原已传及带默认值的分页字段。
"""

from __future__ import annotations

import copy
import difflib
import math
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any

from app.services.security.data_redaction import redact_sensitive_data
from app.services.source_param_extractor import EndpointParamContract, FieldConstraint

PLACEHOLDER_VAR_RE = re.compile(r"^\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}$")
ANY_PLACEHOLDER_RE = re.compile(r"\{\{\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}")
DB_VARCHAR_LEN_RE = re.compile(r"(?:var)?char\w*\s*\(\s*(\d+)\s*\)", re.I)

PLACEHOLDER_LITERALS = {
    "string",
    "string1",
    "string2",
    "string11",
    "null",
    "none",
    "example",
    "sample",
    "todo",
    "xxx",
    "test",
}
FAKE_CODE_RE = re.compile(r"^(?:BTEST|TEST|DEMO)\d+$", re.I)

AUDIT_COLUMNS_NORM = {
    "createtime",
    "updatetime",
    "createdat",
    "updatedat",
    "createby",
    "updateby",
    "createdby",
    "updatedby",
    "creator",
    "updater",
    "delFlag".lower(),
    "isdeleted",
    "deleted",
    "version",
}

PAGINATION_FIELDS_NORM = {
    "page",
    "pageno",
    "pagenum",
    "current",
    "currentpage",
    "size",
    "pagesize",
    "limit",
    "offset",
}

SENSITIVE_MARKERS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "cookie",
)

MAX_CREATE_ENRICH_FIELDS = 15
FUZZY_MATCH_THRESHOLD = 0.72


@dataclass
class AuditSynthesisResult:
    """单个用例的传参校验与造数修正结果."""

    corrected_method: str
    corrected_params: dict[str, Any]
    corrected_body: Any
    has_corrected_body: bool
    corrected_path_values: dict[str, str]
    param_audit: dict[str, Any] = field(default_factory=dict)


def _norm(value: Any) -> str:
    return re.sub(r"[^a-z0-9]", "", str(value or "").lower())


def _is_sensitive(name: str) -> bool:
    n = _norm(name)
    return any(marker in n for marker in SENSITIVE_MARKERS)


def _to_camel(name: str) -> str:
    parts = [part for part in re.split(r"[_\W]+", name.lower()) if part]
    return parts[0] + "".join(part.title() for part in parts[1:]) if parts else name


def _is_placeholder_value(value: Any) -> bool:
    if value is None or value == "":
        return True
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return True
        if PLACEHOLDER_VAR_RE.fullmatch(stripped):
            return False
        if stripped.lower() in PLACEHOLDER_LITERALS:
            return True
        if FAKE_CODE_RE.match(stripped):
            return True
    return False


def _resolve_template_value(value: Any, variables: dict[str, Any]) -> tuple[bool, Any]:
    """若 value 是单个 {{var}} 且已解析，返回 (True, resolved_value)."""
    if isinstance(value, str):
        m = PLACEHOLDER_VAR_RE.fullmatch(value.strip())
        if m:
            var_name = m.group(1)
            if var_name in variables:
                return True, variables[var_name]
            return True, value
        if ANY_PLACEHOLDER_RE.search(value):
            rendered = value
            for var_name in ANY_PLACEHOLDER_RE.findall(value):
                if var_name in variables:
                    rendered = rendered.replace("{{" + var_name + "}}", str(variables[var_name]))
            return True, rendered
    return False, value


def _db_column_max_length(col: dict[str, Any]) -> int | None:
    col_type = str(col.get("type") or "")
    m = DB_VARCHAR_LEN_RE.search(col_type)
    if m:
        try:
            return int(m.group(1))
        except ValueError:
            return None
    return None


def _db_column_type_name(col: dict[str, Any]) -> str:
    col_type = str(col.get("type") or "").lower()
    if any(k in col_type for k in ("int", "bigint", "smallint", "tinyint")):
        return "integer"
    if any(k in col_type for k in ("decimal", "numeric", "float", "double", "real", "number")):
        return "number"
    if "bool" in col_type:
        return "boolean"
    if "datetime" in col_type or "timestamp" in col_type:
        return "datetime"
    if "date" in col_type:
        return "date"
    return "string"


def _db_columns_by_norm(table: Any) -> dict[str, dict[str, Any]]:
    if table is None:
        return {}
    return {_norm(col.get("name")): col for col in (table.columns or []) if col.get("name")}


def _find_sample(table: Any, fallback_tables: list[Any], field_name: str) -> Any:
    if _is_sensitive(field_name):
        return None
    target = _norm(field_name)
    if not target:
        return None
    tables: list[Any] = []
    if table is not None:
        tables.append(table)
    for item in fallback_tables:
        if item is not table:
            tables.append(item)
    for tbl in tables:
        for row in getattr(tbl, "samples", []) or []:
            for key, val in row.items():
                if _norm(key) == target and val not in (None, ""):
                    return val
    return None


def _find_code_table(field_name: str, code_table_values: dict[str, Any] | None) -> Any:
    if not code_table_values:
        return None
    from app.services.code_table_document import match_value_for_field

    return match_value_for_field(field_name, code_table_values)


def _effective_int_bounds(
    minimum: float | None,
    maximum: float | None,
    exclusive_minimum: float | None,
    exclusive_maximum: float | None,
) -> tuple[int | None, int | None]:
    low: int | None = None
    if minimum is not None:
        low = math.ceil(minimum)
    if exclusive_minimum is not None:
        excl_low = math.floor(exclusive_minimum) + 1
        low = excl_low if low is None else max(low, excl_low)
    high: int | None = None
    if maximum is not None:
        high = math.floor(maximum)
    if exclusive_maximum is not None:
        excl_high = math.ceil(exclusive_maximum) - 1
        high = excl_high if high is None else min(high, excl_high)
    return low, high


def _validate_numeric_bounds(
    value: Any, constraint: FieldConstraint | None
) -> str | None:
    if constraint is None or isinstance(value, bool) or value is None:
        return None
    if constraint.type_name not in {"integer", "number"}:
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if constraint.minimum is not None and num < constraint.minimum:
        return f"值 {value} 小于最小值 {constraint.minimum}"
    if constraint.exclusive_minimum is not None and num <= constraint.exclusive_minimum:
        return f"值 {value} 必须严格大于 {constraint.exclusive_minimum}"
    if constraint.maximum is not None and num > constraint.maximum:
        return f"值 {value} 大于最大值 {constraint.maximum}"
    if constraint.exclusive_maximum is not None and num >= constraint.exclusive_maximum:
        return f"值 {value} 必须严格小于 {constraint.exclusive_maximum}"
    return None


def _coerce_value(
    value: Any,
    type_name: str,
    *,
    max_length: int | None = None,
    minimum: float | None = None,
    maximum: float | None = None,
    exclusive_minimum: float | None = None,
    exclusive_maximum: float | None = None,
) -> Any:
    if value is None:
        return None
    if type_name == "integer":
        if isinstance(value, bool):
            result = int(value)
        elif isinstance(value, int):
            result = value
        elif isinstance(value, float) and value.is_integer():
            result = int(value)
        elif isinstance(value, str):
            try:
                result = int(value.strip())
            except ValueError:
                return value
        else:
            return value
        low, high = _effective_int_bounds(
            minimum, maximum, exclusive_minimum, exclusive_maximum
        )
        if low is not None and result < low:
            result = low
        if high is not None and result > high:
            result = high
        return result
    if type_name == "number":
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            result_f = float(value)
        elif isinstance(value, str):
            try:
                result_f = float(value.strip())
            except ValueError:
                return value
        else:
            return value
        if minimum is not None and result_f < minimum:
            result_f = float(minimum)
        if exclusive_minimum is not None and result_f <= exclusive_minimum:
            step = 0.1
            if maximum is not None and exclusive_minimum + step > maximum:
                step = max((maximum - exclusive_minimum) / 2, 1e-3)
            elif exclusive_maximum is not None and exclusive_minimum + step >= exclusive_maximum:
                step = max((exclusive_maximum - exclusive_minimum) / 2, 1e-3)
            result_f = round(exclusive_minimum + step, 4)
        if maximum is not None and result_f > maximum:
            result_f = float(maximum)
        if exclusive_maximum is not None and result_f >= exclusive_maximum:
            step = 0.1
            if minimum is not None and exclusive_maximum - step < minimum:
                step = max((exclusive_maximum - minimum) / 2, 1e-3)
            elif exclusive_minimum is not None and exclusive_maximum - step <= exclusive_minimum:
                step = max((exclusive_maximum - exclusive_minimum) / 2, 1e-3)
            result_f = round(exclusive_maximum - step, 4)
        return result_f
    if type_name == "boolean":
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            low = value.strip().lower()
            if low in {"true", "1", "yes"}:
                return True
            if low in {"false", "0", "no"}:
                return False
        if isinstance(value, int) and value in {0, 1}:
            return bool(value)
        return value
    if type_name == "string":
        text = str(value)
        if max_length is not None and max_length > 0 and len(text) > max_length:
            return text[:max_length]
        return text
    return value


def _check_type_compatible(value: Any, expected_type: str) -> bool:
    if expected_type in {"any", ""} or value is None:
        return True
    if expected_type == "string":
        return isinstance(value, (str, int, float)) and not isinstance(value, bool)
    if expected_type == "integer":
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        if isinstance(value, str):
            return bool(re.fullmatch(r"-?\d+", value.strip()))
        return False
    if expected_type == "number":
        if isinstance(value, bool):
            return False
        if isinstance(value, (int, float)):
            return True
        if isinstance(value, str):
            return bool(re.fullmatch(r"-?\d+(?:\.\d+)?", value.strip()))
        return False
    if expected_type == "boolean":
        if isinstance(value, bool):
            return True
        if isinstance(value, str):
            return value.strip().lower() in {"true", "false", "1", "0"}
        return False
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "object":
        return isinstance(value, dict)
    if expected_type in {"date", "datetime"}:
        return isinstance(value, str) and bool(re.match(r"^\d{4}-\d{2}-\d{2}", value.strip()))
    return True


def _is_valid_enum_value(
    value: Any, enum_values: list[Any], type_name: str
) -> bool:
    if not enum_values:
        return True
    coerced = _coerce_value(value, type_name)
    for member in enum_values:
        if type(member) is bool or type(coerced) is bool:
            if member is coerced:
                return True
        elif member == coerced:
            return True
    return False


def _constraint_allowed_types(constraint: FieldConstraint | None) -> list[str]:
    if constraint is None:
        return []
    return [t for t in (constraint.allowed_types or []) if t]


def _value_matches_allowed_types(value: Any, constraint: FieldConstraint) -> bool:
    """联合类型匹配：命中任一合法分支即通过；枚举约束分支需满足字面量候选."""
    allowed = _constraint_allowed_types(constraint)
    if not allowed:
        return True
    enum_types = set(constraint.enum_types or [])
    enums = list(constraint.enum_values or [])
    for typ in allowed:
        if not _check_type_compatible(value, typ):
            continue
        if enums and typ in enum_types:
            if _is_valid_enum_value(value, enums, typ):
                return True
            continue
        return True
    return False


def _dict_value_type_error(
    constraint: FieldConstraint | None, value: Any
) -> str | None:
    """校验 dict[str, T] 各值的类型/枚举约束，返回错误说明或 None."""
    if constraint is None or constraint.type_name != "object":
        return None
    value_type = constraint.value_type
    if not value_type or value_type in {"any", "object"}:
        return None
    if not isinstance(value, dict):
        return None
    for key, item in value.items():
        if not _check_type_compatible(item, value_type):
            return f"键「{key}」的值期望类型 {value_type}，实际为 {type(item).__name__}"
        if constraint.value_enum_values and not _is_valid_enum_value(
            item, constraint.value_enum_values, value_type
        ):
            return f"键「{key}」的值「{item}」不在允许枚举 {constraint.value_enum_values} 内"
    return None


def _generate_for_constraint(
    field_name: str,
    constraint: FieldConstraint | None,
    run_token: str,
    seed: int,
    *,
    is_pk: bool = False,
    is_mongo: bool = False,
) -> Any:
    """按联合类型/值类型等约束生成合规值（统一入口）."""
    if constraint is not None:
        allowed = _constraint_allowed_types(constraint)
        if allowed:
            first_type = allowed[0]
            enum_values = (
                list(constraint.enum_values)
                if first_type in set(constraint.enum_types or [])
                else []
            )
            synthetic = FieldConstraint(
                name=constraint.name,
                java_name=constraint.java_name,
                type_name=first_type,
                raw_type=constraint.raw_type,
                max_length=constraint.max_length,
                min_length=constraint.min_length,
                minimum=constraint.minimum,
                maximum=constraint.maximum,
                exclusive_minimum=constraint.exclusive_minimum,
                exclusive_maximum=constraint.exclusive_maximum,
                enum_values=enum_values,
                item_type=constraint.item_type,
                item_enum_values=list(constraint.item_enum_values),
            )
            return _generate_by_constraint(
                field_name or constraint.name,
                synthetic,
                run_token,
                seed,
                is_pk=is_pk,
                is_mongo=is_mongo,
            )
        if constraint.type_name == "object" and constraint.value_type:
            value_type = constraint.value_type
            if constraint.value_enum_values:
                sample = constraint.value_enum_values[seed % len(constraint.value_enum_values)]
            else:
                value_constraint = FieldConstraint(
                    name=field_name,
                    java_name=field_name,
                    type_name=value_type,
                    raw_type=value_type,
                )
                sample = _generate_by_constraint(
                    field_name, value_constraint, run_token, seed
                )
            key = f"{run_token}_{seed + 1}"
            return {key: sample}
    return _generate_by_constraint(
        field_name, constraint, run_token, seed, is_pk=is_pk, is_mongo=is_mongo
    )


def _generate_by_constraint(
    field_name: str,
    constraint: FieldConstraint | None,
    run_token: str,
    seed: int,
    *,
    is_pk: bool = False,
    is_mongo: bool = False,
) -> Any:
    if constraint is not None and constraint.enum_values:
        return constraint.enum_values[seed % len(constraint.enum_values)]
    norm_name = _norm(field_name)
    type_name = constraint.type_name if constraint else "string"
    max_len = constraint.max_length if constraint else None
    min_len = constraint.min_length if constraint else None
    minimum = constraint.minimum if constraint else None
    maximum = constraint.maximum if constraint else None
    excl_min = constraint.exclusive_minimum if constraint else None
    excl_max = constraint.exclusive_maximum if constraint else None

    if is_pk:
        val = 9_000_000_000 + seed
        if is_mongo:
            return f"AITEST_{val}"
        if type_name == "string":
            raw = f"{run_token}_{seed + 1}"
            return raw[:max_len] if max_len else raw
        return val

    if type_name == "integer":
        if norm_name in {"page", "pageno", "pagenum", "current", "currentpage"}:
            return 1
        if norm_name in {"size", "pagesize", "limit"}:
            return 10
        if norm_name in {"offset", "start"}:
            return 0
        low, high = _effective_int_bounds(minimum, maximum, excl_min, excl_max)
        if low is not None:
            base = low
        elif high is not None:
            base = min(seed + 1, high)
        else:
            base = seed + 1
        if high is not None and base > high:
            base = high
        return base
    if type_name == "number":
        base_f = float(minimum) if minimum is not None else float(seed + 1)
        if excl_min is not None and base_f <= excl_min:
            step = 0.1
            upper = maximum if maximum is not None else excl_max
            if upper is not None and excl_min + step >= upper:
                step = max((upper - excl_min) / 2, 1e-3)
            base_f = excl_min + step
        if maximum is not None and base_f > maximum:
            base_f = float(maximum)
        if excl_max is not None and base_f >= excl_max:
            step = 0.1
            lower = minimum if minimum is not None else excl_min
            if lower is not None and excl_max - step <= lower:
                step = max((excl_max - lower) / 2, 1e-3)
            base_f = excl_max - step
        return round(base_f, 4)
    if type_name == "boolean":
        return True
    if type_name == "date":
        return date.today().isoformat()
    if type_name == "datetime":
        return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
    if type_name == "array":
        if constraint and constraint.nested_fields:
            child: dict[str, Any] = {}
            for nf in constraint.nested_fields:
                if nf.required:
                    child[nf.name] = _generate_by_constraint(nf.name, nf, run_token, seed)
            return [child] if child else []
        if constraint and constraint.item_enum_values:
            return [constraint.item_enum_values[seed % len(constraint.item_enum_values)]]
        if constraint and constraint.item_type and constraint.item_type not in {"any", "object", "array"}:
            elem_constraint = FieldConstraint(
                name=field_name,
                java_name=field_name,
                type_name=constraint.item_type,
                raw_type=constraint.item_type,
            )
            return [_generate_by_constraint(field_name, elem_constraint, run_token, seed)]
        return []
    if type_name == "object":
        if constraint and constraint.nested_fields:
            child = {}
            for nf in constraint.nested_fields:
                if nf.required:
                    child[nf.name] = _generate_by_constraint(nf.name, nf, run_token, seed)
            return child
        return {}

    # string / any
    if norm_name in {"page", "pageno", "pagenum", "current", "currentpage"}:
        return "1" if type_name == "string" else 1
    if norm_name in {"size", "pagesize", "limit"}:
        return "10" if type_name == "string" else 10
    if "date" in norm_name:
        return date.today().isoformat()
    if "time" in norm_name and "stamp" in norm_name:
        return datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
    if norm_name.endswith("id") or norm_name in {"id", "uri"}:
        raw = f"{run_token}_{seed + 1}"
    elif "code" in norm_name:
        raw = f"A{seed + 1:06d}"
    elif "phone" in norm_name or "mobile" in norm_name or "tel" in norm_name:
        raw = "13800138000"
    elif "email" in norm_name or "mail" in norm_name:
        raw = "test@example.com"
    else:
        raw = f"{run_token}_{norm_name or 'val'}_{seed + 1}"
    if min_len is not None and len(raw) < min_len:
        raw = raw + ("0" * (min_len - len(raw)))
    if max_len is not None and max_len > 0 and len(raw) > max_len:
        raw = raw[:max_len]
    return raw


def _pick_value_with_source(
    field_name: str,
    original_value: Any,
    constraint: FieldConstraint | None,
    *,
    table: Any,
    fallback_tables: list[Any],
    code_table_values: dict[str, Any] | None,
    run_token: str,
    seed: int,
    create_like: bool,
    primary_keys_norm: set[str],
    db_col: dict[str, Any] | None,
    variables: dict[str, Any],
) -> tuple[Any, str]:
    """按优先级取正确值：码表 -> 数据库样例 -> 源码默认值 -> 原合法值 -> 按约束生成."""
    type_name = (
        constraint.type_name
        if constraint and constraint.type_name != "any"
        else (_db_column_type_name(db_col) if db_col else "string")
    )
    max_len = constraint.max_length if constraint else None
    min_len = constraint.min_length if constraint else None
    if max_len is None and db_col is not None:
        max_len = _db_column_max_length(db_col)
    minimum = constraint.minimum if constraint else None
    maximum = constraint.maximum if constraint else None
    excl_min = constraint.exclusive_minimum if constraint else None
    excl_max = constraint.exclusive_maximum if constraint else None
    is_pk = _norm(field_name) in primary_keys_norm
    is_mongo = getattr(table, "source", "") == "mongodb"

    # 若原值是 {{var}} 模板且已解析，保留模板占位（满足 generated_variables 契约），
    # 除非该值超长或类型完全不兼容（仅在下面约束不满足时替换为造数值）。
    is_tpl, resolved_tpl = _resolve_template_value(original_value, variables)
    if is_tpl and resolved_tpl != original_value:
        if _check_type_compatible(resolved_tpl, type_name):
            len_ok = not (
                max_len is not None
                and isinstance(resolved_tpl, str)
                and len(resolved_tpl) > max_len
            )
            min_len_ok = not (
                min_len is not None
                and isinstance(resolved_tpl, str)
                and len(resolved_tpl) < min_len
            )
            bounds_ok = _validate_numeric_bounds(resolved_tpl, constraint) is None
            if len_ok and min_len_ok and bounds_ok:
                return original_value, "template_variable"

    # 新建接口的主键必须重新生成，避免冲突
    if create_like and is_pk:
        doc_val = _find_code_table(field_name, code_table_values)
        if doc_val is not None:
            return _coerce_value(
                doc_val,
                type_name,
                max_length=max_len,
                minimum=minimum,
                maximum=maximum,
                exclusive_minimum=excl_min,
                exclusive_maximum=excl_max,
            ), "code_table_document"
        return _generate_by_constraint(
            field_name, constraint, run_token, seed, is_pk=True, is_mongo=is_mongo
        ), "generated"

    enum_values = constraint.enum_values if constraint else []

    def _acceptable(candidate: Any) -> bool:
        if constraint is not None and _constraint_allowed_types(constraint):
            if not _value_matches_allowed_types(candidate, constraint):
                return False
        elif not _check_type_compatible(candidate, type_name):
            return False
        if (
            enum_values
            and not (constraint is not None and _constraint_allowed_types(constraint))
            and not _is_valid_enum_value(candidate, enum_values, type_name)
        ):
            return False
        if min_len is not None and isinstance(candidate, str) and len(candidate) < min_len:
            return False
        if _dict_value_type_error(constraint, candidate):
            return False
        if _validate_numeric_bounds(candidate, constraint) is not None:
            return False
        return True

    # 1. 码表文档
    doc_val = _find_code_table(field_name, code_table_values)
    if doc_val is not None:
        coerced = _coerce_value(
            doc_val,
            type_name,
            max_length=max_len,
            minimum=minimum,
            maximum=maximum,
            exclusive_minimum=excl_min,
            exclusive_maximum=excl_max,
        )
        if _acceptable(coerced):
            return coerced, "code_table_document"

    # 2. 数据库真实样例
    sample = _find_sample(table, fallback_tables, field_name)
    if sample is not None:
        coerced = _coerce_value(
            sample,
            type_name,
            max_length=max_len,
            minimum=minimum,
            maximum=maximum,
            exclusive_minimum=excl_min,
            exclusive_maximum=excl_max,
        )
        if _acceptable(coerced):
            return coerced, "database_sample"

    # 2b. 若原值是合法枚举/字面量值，保留原值而不被源码默认值覆盖
    if enum_values and not _is_placeholder_value(original_value):
        coerced = _coerce_value(
            original_value,
            type_name,
            max_length=max_len,
            minimum=minimum,
            maximum=maximum,
            exclusive_minimum=excl_min,
            exclusive_maximum=excl_max,
        )
        if _acceptable(coerced):
            return coerced, "original"

    # 3. 源码默认值
    if constraint is not None and constraint.default_value is not None:
        coerced = _coerce_value(
            constraint.default_value,
            type_name,
            max_length=max_len,
            minimum=minimum,
            maximum=maximum,
            exclusive_minimum=excl_min,
            exclusive_maximum=excl_max,
        )
        if _acceptable(coerced):
            return coerced, "source_code"

    # 4. 原用例合法非占位值
    if not _is_placeholder_value(original_value):
        coerced = _coerce_value(
            original_value,
            type_name,
            max_length=max_len,
            minimum=minimum,
            maximum=maximum,
            exclusive_minimum=excl_min,
            exclusive_maximum=excl_max,
        )
        if _acceptable(coerced):
            return coerced, "original"

    # 5. 按源码/DB 约束生成兜底值
    return _generate_for_constraint(
        field_name,
        constraint or (
            FieldConstraint(
                name=field_name,
                java_name=field_name,
                type_name=type_name,
                raw_type=type_name,
                max_length=max_len,
            )
            if db_col is not None
            else None
        ),
        run_token,
        seed,
        is_pk=False,
        is_mongo=is_mongo,
    ), "generated"


def _find_closest_field_name(
    raw_key: str,
    candidates: list[FieldConstraint],
    already_used: set[str],
) -> FieldConstraint | None:
    """匹配大小写/下划线不同或拼写偏移（>= 0.72）的源码字段名."""
    norm_key = _norm(raw_key)
    if not norm_key:
        return None
    # 先精确归一化匹配（如 page_num -> pageNum）
    for item in candidates:
        if item.name in already_used:
            continue
        if _norm(item.name) == norm_key or _norm(item.java_name) == norm_key:
            return item
    # 再相似度匹配（如 dclEtpsCode -> dclEtpsNo / dclEtpsN）
    best: tuple[float, FieldConstraint] | None = None
    for item in candidates:
        if item.name in already_used:
            continue
        ratio = max(
            difflib.SequenceMatcher(None, raw_key.lower(), item.name.lower()).ratio(),
            difflib.SequenceMatcher(None, norm_key, _norm(item.name)).ratio(),
        )
        if ratio >= FUZZY_MATCH_THRESHOLD and (best is None or ratio > best[0]):
            best = (ratio, item)
    return best[1] if best else None


def _audit_object_container(
    location: str,
    original_map: dict[str, Any],
    expected_fields: list[FieldConstraint],
    *,
    is_open: bool,
    table: Any,
    fallback_tables: list[Any],
    code_table_values: dict[str, Any] | None,
    run_token: str,
    seed: int,
    create_like: bool,
    primary_keys_norm: set[str],
    db_cols: dict[str, dict[str, Any]],
    variables: dict[str, Any],
    issues: list[dict[str, Any]],
    diffs: list[dict[str, Any]],
    enrich_from_db: bool,
    prefix: str = "",
) -> tuple[dict[str, Any], bool]:
    """校验并重构单个字典对象（params 或 body），返回 (corrected_dict, data_enriched)."""
    expected_by_name = {item.name: item for item in expected_fields}
    expected_names = set(expected_by_name.keys())
    corrected: dict[str, Any] = {}
    used_expected: set[str] = set()
    data_enriched = False

    def full_field(name: str) -> str:
        return f"{prefix}.{name}" if prefix else name

    # 第一遍：处理原始请求里已有的字段
    for idx, (raw_key, raw_val) in enumerate(original_map.items()):
        key = str(raw_key)
        norm_key = _norm(key)

        # 平台结构字段原样保留
        if norm_key in {"tablename", "uri", "versionname"} and is_open:
            corrected[key] = raw_val
            continue

        constraint = expected_by_name.get(key)
        renamed_from: str | None = None
        if constraint is None and expected_fields:
            matched = _find_closest_field_name(key, expected_fields, used_expected)
            if matched is not None and matched.name not in original_map:
                constraint = matched
                renamed_from = key
                key = matched.name
                issues.append(
                    {
                        "code": "field_name_mismatch",
                        "severity": "error",
                        "location": location,
                        "field": full_field(renamed_from),
                        "expected_field": full_field(key),
                        "message": f"字段名「{renamed_from}」与源码定义「{key}」不符，已自动重命名",
                        "expected": constraint.type_name,
                        "actual": renamed_from,
                    }
                )
            elif not is_open:
                issues.append(
                    {
                        "code": "unknown_field",
                        "severity": "error",
                        "location": location,
                        "field": full_field(key),
                        "message": f"字段「{key}」不在源码定义中，已从修正请求中移除",
                        "actual": redact_sensitive_data(raw_val),
                    }
                )
                diffs.append(
                    {
                        "location": location,
                        "field": full_field(key),
                        "change": "remove",
                        "before": redact_sensitive_data(raw_val),
                        "after": None,
                        "source": "source_code",
                    }
                )
                continue

        if constraint is not None:
            used_expected.add(constraint.name)

        # 嵌套对象或对象数组递归处理
        if isinstance(raw_val, dict) and constraint and constraint.nested_fields:
            nested_out, nested_enriched = _audit_object_container(
                location,
                raw_val,
                constraint.nested_fields,
                is_open=False,
                table=table,
                fallback_tables=fallback_tables,
                code_table_values=code_table_values,
                run_token=run_token,
                seed=seed + idx,
                create_like=create_like,
                primary_keys_norm=primary_keys_norm,
                db_cols=db_cols,
                variables=variables,
                issues=issues,
                diffs=diffs,
                enrich_from_db=enrich_from_db,
                prefix=full_field(key),
            )
            corrected[key] = nested_out
            data_enriched = data_enriched or nested_enriched
            if renamed_from:
                diffs.append(
                    {
                        "location": location,
                        "field": full_field(key),
                        "change": "rename",
                        "before": f"{renamed_from}: ...",
                        "after": f"{key}: ...",
                        "source": "source_code",
                    }
                )
            continue

        if isinstance(raw_val, list) and constraint and constraint.nested_fields:
            new_list: list[Any] = []
            if not raw_val and constraint.required:
                item_out, item_enriched = _audit_object_container(
                    location,
                    {},
                    constraint.nested_fields,
                    is_open=False,
                    table=table,
                    fallback_tables=fallback_tables,
                    code_table_values=code_table_values,
                    run_token=run_token,
                    seed=seed + idx,
                    create_like=create_like,
                    primary_keys_norm=primary_keys_norm,
                    db_cols=db_cols,
                    variables=variables,
                    issues=issues,
                    diffs=diffs,
                    enrich_from_db=enrich_from_db,
                    prefix=f"{full_field(key)}[0]",
                )
                new_list.append(item_out)
                data_enriched = True
            else:
                for elem_i, elem in enumerate(raw_val):
                    if isinstance(elem, dict):
                        item_out, item_enriched = _audit_object_container(
                            location,
                            elem,
                            constraint.nested_fields,
                            is_open=False,
                            table=table,
                            fallback_tables=fallback_tables,
                            code_table_values=code_table_values,
                            run_token=run_token,
                            seed=seed + idx + elem_i,
                            create_like=create_like,
                            primary_keys_norm=primary_keys_norm,
                            db_cols=db_cols,
                            variables=variables,
                            issues=issues,
                            diffs=diffs,
                            enrich_from_db=enrich_from_db,
                            prefix=f"{full_field(key)}[{elem_i}]",
                        )
                        new_list.append(item_out)
                        data_enriched = data_enriched or item_enriched
                    else:
                        issues.append(
                            {
                                "code": "type_mismatch",
                                "severity": "error",
                                "location": location,
                                "field": f"{full_field(key)}[{elem_i}]",
                                "message": f"数组「{key}」第 {elem_i} 项期望对象，实际为 {type(elem).__name__}",
                                "expected": "object",
                                "actual": type(elem).__name__,
                            }
                        )
                        gen_item = _generate_by_constraint(key, constraint, run_token, seed + idx + elem_i)
                        if isinstance(gen_item, list) and gen_item:
                            new_list.append(gen_item[0])
                        data_enriched = True
            corrected[key] = new_list
            continue

        if (
            isinstance(raw_val, list)
            and constraint
            and constraint.type_name == "array"
            and (
                (constraint.item_type and constraint.item_type not in {"any", "object", "array"})
                or constraint.item_enum_values
            )
            and not constraint.nested_fields
        ):
            elem_type = constraint.item_type or "any"
            if not raw_val and constraint.required:
                gen_list = _generate_by_constraint(key, constraint, run_token, seed + idx)
                corrected[key] = gen_list
                diffs.append(
                    {
                        "location": location,
                        "field": full_field(key),
                        "change": "replace",
                        "before": [],
                        "after": redact_sensitive_data(gen_list),
                        "source": "generated",
                    }
                )
                data_enriched = True
                continue
            fixed_list: list[Any] = []
            for elem_i, elem in enumerate(raw_val):
                elem_ok = _check_type_compatible(elem, elem_type)
                enum_ok = (
                    not constraint.item_enum_values
                    or _is_valid_enum_value(elem, constraint.item_enum_values, elem_type)
                )
                if not elem_ok:
                    issues.append(
                        {
                            "code": "type_mismatch",
                            "severity": "error",
                            "location": location,
                            "field": f"{full_field(key)}[{elem_i}]",
                            "message": f"数组「{key}」第 {elem_i} 项期望类型 {elem_type}，实际为「{elem}」",
                            "expected": elem_type,
                            "actual": redact_sensitive_data(elem),
                        }
                    )
                    gen_list = _generate_by_constraint(key, constraint, run_token, seed + idx + elem_i)
                    fixed_list.append(gen_list[0] if gen_list else elem)
                    data_enriched = True
                elif not enum_ok:
                    issues.append(
                        {
                            "code": "enum_mismatch",
                            "severity": "error",
                            "location": location,
                            "field": f"{full_field(key)}[{elem_i}]",
                            "message": f"数组「{key}」第 {elem_i} 项「{elem}」不在允许枚举 {constraint.item_enum_values} 内",
                            "expected": list(constraint.item_enum_values),
                            "actual": redact_sensitive_data(elem),
                        }
                    )
                    fixed_list.append(constraint.item_enum_values[(seed + elem_i) % len(constraint.item_enum_values)])
                    data_enriched = True
                else:
                    fixed_list.append(_coerce_value(elem, elem_type))
            corrected[key] = fixed_list
            continue

        if (
            isinstance(raw_val, dict)
            and constraint
            and constraint.type_name == "object"
            and constraint.value_type
            and not constraint.nested_fields
        ):
            value_type = constraint.value_type
            fixed_dict: dict[str, Any] = {}
            for map_key, map_val in raw_val.items():
                value_err = _dict_value_type_error(
                    FieldConstraint(
                        name=constraint.name,
                        java_name=constraint.java_name,
                        type_name="object",
                        raw_type=constraint.raw_type,
                        value_type=value_type,
                        value_enum_values=list(constraint.value_enum_values),
                    ),
                    {map_key: map_val},
                )
                if value_err:
                    issues.append(
                        {
                            "code": "type_mismatch",
                            "severity": "error",
                            "location": location,
                            "field": f"{full_field(key)}.{map_key}",
                            "message": f"字段「{key}」{value_err}",
                            "expected": value_type,
                            "actual": type(map_val).__name__,
                        }
                    )
                    value_constraint = FieldConstraint(
                        name=str(map_key),
                        java_name=str(map_key),
                        type_name=value_type,
                        raw_type=value_type,
                        enum_values=list(constraint.value_enum_values),
                    )
                    fixed_dict[str(map_key)] = _generate_for_constraint(
                        str(map_key), value_constraint, run_token, seed + idx
                    )
                    diffs.append(
                        {
                            "location": location,
                            "field": f"{full_field(key)}.{map_key}",
                            "change": "replace",
                            "before": redact_sensitive_data(map_val),
                            "after": redact_sensitive_data(fixed_dict[str(map_key)]),
                            "source": "generated",
                        }
                    )
                    data_enriched = True
                else:
                    fixed_dict[str(map_key)] = map_val
            corrected[key] = fixed_dict
            continue

        if isinstance(raw_val, (dict, list)) and (not constraint or not constraint.nested_fields):
            # 未展开结构的复杂对象/数组，检查类型兼容性
            is_tpl, resolved_val = _resolve_template_value(raw_val, variables)
            if constraint is None or _check_type_compatible(resolved_val, constraint.type_name):
                corrected[key] = copy.deepcopy(raw_val)
                continue
            issues.append(
                {
                    "code": "type_mismatch",
                    "severity": "error",
                    "location": location,
                    "field": full_field(key),
                    "message": f"字段「{key}」期望类型 {constraint.type_name}，实际为 {type(resolved_val).__name__}",
                    "expected": constraint.type_name,
                    "actual": type(resolved_val).__name__,
                }
            )
            fixed_val, src = _pick_value_with_source(
                key,
                None,
                constraint,
                table=table,
                fallback_tables=fallback_tables,
                code_table_values=code_table_values,
                run_token=run_token,
                seed=seed + idx,
                create_like=create_like,
                primary_keys_norm=primary_keys_norm,
                db_col=db_cols.get(_norm(key)),
                variables=variables,
            )
            corrected[key] = fixed_val
            diffs.append(
                {
                    "location": location,
                    "field": full_field(key),
                    "change": "replace",
                    "before": redact_sensitive_data(raw_val),
                    "after": redact_sensitive_data(fixed_val),
                    "source": src,
                }
            )
            data_enriched = True
            continue

        db_col = db_cols.get(_norm(key))
        is_tpl, check_val = _resolve_template_value(raw_val, variables)
        expected_type = (
            constraint.type_name
            if constraint and constraint.type_name != "any"
            else (_db_column_type_name(db_col) if db_col else "any")
        )
        max_len = constraint.max_length if constraint else None
        if max_len is None and db_col is not None:
            max_len = _db_column_max_length(db_col)

        has_allowed_types = bool(constraint and _constraint_allowed_types(constraint))
        type_ok = (
            _value_matches_allowed_types(check_val, constraint)
            if has_allowed_types
            else _check_type_compatible(check_val, expected_type)
        ) if not _is_placeholder_value(raw_val) else True
        if is_tpl and check_val == raw_val:
            # 未解析模板占位符交由变量校验处理
            type_ok = True
        if not type_ok:
            issues.append(
                {
                    "code": "type_mismatch",
                    "severity": "error",
                    "location": location,
                    "field": full_field(key),
                    "message": (
                        f"字段「{key}」期望类型 {' / '.join(_constraint_allowed_types(constraint)) if has_allowed_types else expected_type}，当前值「{raw_val}」类型不符"
                    ),
                    "expected": list(_constraint_allowed_types(constraint)) if has_allowed_types else expected_type,
                    "actual": redact_sensitive_data(raw_val),
                }
            )
        elif (
            constraint is not None
            and constraint.enum_values
            and not has_allowed_types
            and not _is_placeholder_value(raw_val)
            and not (is_tpl and check_val == raw_val)
            and not _is_valid_enum_value(check_val, constraint.enum_values, expected_type)
        ):
            issues.append(
                {
                    "code": "enum_mismatch",
                    "severity": "error",
                    "location": location,
                    "field": full_field(key),
                    "message": f"字段「{key}」取值「{raw_val}」不在允许的枚举范围 {constraint.enum_values} 内",
                    "expected": list(constraint.enum_values),
                    "actual": redact_sensitive_data(raw_val),
                }
            )

        min_len = constraint.min_length if constraint else None
        if (
            min_len is not None
            and min_len > 0
            and isinstance(check_val, str)
            and not _is_placeholder_value(raw_val)
            and not (is_tpl and check_val == raw_val)
            and len(check_val) < min_len
        ):
            issues.append(
                {
                    "code": "min_length_violation",
                    "severity": "error",
                    "location": location,
                    "field": full_field(key),
                    "message": f"字段「{key}」长度 {len(check_val)} 小于最小长度 {min_len}",
                    "expected": f">= {min_len}",
                    "actual": len(check_val),
                }
            )

        bound_error = (
            _validate_numeric_bounds(check_val, constraint)
            if type_ok
            and not _is_placeholder_value(raw_val)
            and not (is_tpl and check_val == raw_val)
            else None
        )
        if bound_error:
            issues.append(
                {
                    "code": "range_violation",
                    "severity": "error",
                    "location": location,
                    "field": full_field(key),
                    "message": f"字段「{key}」{bound_error}",
                    "expected": {
                        k: v
                        for k, v in {
                            "ge": constraint.minimum if constraint else None,
                            "gt": constraint.exclusive_minimum if constraint else None,
                            "le": constraint.maximum if constraint else None,
                            "lt": constraint.exclusive_maximum if constraint else None,
                        }.items()
                        if v is not None
                    },
                    "actual": redact_sensitive_data(check_val),
                }
            )

        len_exceeded = (
            max_len is not None
            and max_len > 0
            and isinstance(check_val, str)
            and not (is_tpl and check_val == raw_val)
            and len(check_val) > max_len
        )
        if len_exceeded:
            issues.append(
                {
                    "code": "length_exceeded",
                    "severity": "error",
                    "location": location,
                    "field": full_field(key),
                    "message": f"字段「{key}」长度 {len(check_val)} 超过上限 {max_len}",
                    "expected": f"<= {max_len}",
                    "actual": len(check_val),
                }
            )

        if (
            constraint is not None
            and constraint.type_name == "object"
            and constraint.value_type
            and isinstance(check_val, dict)
            and not _is_placeholder_value(raw_val)
            and not (is_tpl and check_val == raw_val)
        ):
            value_err = _dict_value_type_error(constraint, check_val)
            if value_err:
                issues.append(
                    {
                        "code": "type_mismatch",
                        "severity": "error",
                        "location": location,
                        "field": full_field(key),
                        "message": f"字段「{key}」{value_err}",
                        "expected": constraint.value_type,
                        "actual": type(check_val).__name__,
                    }
                )
                type_ok = False

        new_val, src = _pick_value_with_source(
            key,
            raw_val,
            constraint,
            table=table,
            fallback_tables=fallback_tables,
            code_table_values=code_table_values,
            run_token=run_token,
            seed=seed + idx,
            create_like=create_like,
            primary_keys_norm=primary_keys_norm,
            db_col=db_col,
            variables=variables,
        )

        # 未匹配源码时，若无真实数据且原值非占位符，仍保留原值（除非类型/长度错）
        if (
            constraint is None
            and src == "generated"
            and not _is_placeholder_value(raw_val)
            and type_ok
            and not len_exceeded
            and not (create_like and _norm(key) in primary_keys_norm)
        ):
            new_val = raw_val
            src = "original"

        # 原值为占位值/示例值且被替换为真实值 -> warning
        if (
            _is_placeholder_value(raw_val)
            and new_val != raw_val
            and src in {"code_table_document", "database_sample", "source_code", "generated"}
            and not renamed_from
            and type_ok
        ):
            issues.append(
                {
                    "code": "placeholder_or_stale_value",
                    "severity": "warning",
                    "location": location,
                    "field": full_field(key),
                    "message": f"字段「{key}」原为示例/空值，已用 {src} 真实值填充",
                    "actual": redact_sensitive_data(raw_val),
                    "expected": redact_sensitive_data(new_val),
                }
            )
            data_enriched = True
        elif new_val != raw_val and src in {"code_table_document", "database_sample"}:
            data_enriched = True

        corrected[key] = new_val
        if renamed_from:
            diffs.append(
                {
                    "location": location,
                    "field": full_field(key),
                    "change": "rename",
                    "before": f"{renamed_from}={redact_sensitive_data(raw_val)}",
                    "after": redact_sensitive_data(new_val),
                    "source": src,
                }
            )
        elif new_val != raw_val:
            diffs.append(
                {
                    "location": location,
                    "field": full_field(key),
                    "change": "replace",
                    "before": redact_sensitive_data(raw_val),
                    "after": redact_sensitive_data(new_val),
                    "source": src,
                }
            )

    # 第二遍：补齐缺少的必填字段（及查询接口带默认值的分页字段）
    for idx, constraint in enumerate(expected_fields):
        if constraint.name in corrected:
            continue
        is_pagination_default = (
            not create_like
            and _norm(constraint.name) in PAGINATION_FIELDS_NORM
            and constraint.default_value is not None
        )
        should_add = constraint.required or is_pagination_default
        if not should_add:
            continue
        db_col = db_cols.get(_norm(constraint.name))
        val, src = _pick_value_with_source(
            constraint.name,
            None,
            constraint,
            table=table,
            fallback_tables=fallback_tables,
            code_table_values=code_table_values,
            run_token=run_token,
            seed=seed + 100 + idx,
            create_like=create_like,
            primary_keys_norm=primary_keys_norm,
            db_col=db_col,
            variables=variables,
        )
        corrected[constraint.name] = val
        if constraint.required:
            issues.append(
                {
                    "code": "missing_required",
                    "severity": "error",
                    "location": location,
                    "field": full_field(constraint.name),
                    "message": f"缺少必填字段「{constraint.name}」（{constraint.type_name}），已从 {src} 补齐",
                    "expected": constraint.type_name,
                    "actual": None,
                }
            )
        else:
            data_enriched = True
        diffs.append(
            {
                "location": location,
                "field": full_field(constraint.name),
                "change": "add",
                "before": None,
                "after": redact_sensitive_data(val),
                "source": src,
            }
        )

    # 第三遍：新建写接口（create_like）补齐 DB NOT NULL 列与部分可选 DTO 真实样例字段
    if create_like and enrich_from_db:
        existing_norm = {_norm(k) for k in corrected}
        enriched_count = 0
        # 优先补 DB NOT NULL 列
        for col_norm, col in db_cols.items():
            if col_norm in existing_norm or col_norm in AUDIT_COLUMNS_NORM:
                continue
            col_name = str(col.get("name") or "")
            if _is_sensitive(col_name):
                continue
            if bool(col.get("nullable", True)):
                continue
            # 源码封闭 DTO 中若不存在该字段，则不强行加入
            if expected_fields and not is_open:
                matched_fc = next(
                    (fc for fc in expected_fields if _norm(fc.name) == col_norm or _norm(fc.java_name) == col_norm),
                    None,
                )
                if matched_fc is None:
                    continue
                target_name = matched_fc.name
                constraint = matched_fc
            else:
                target_name = _to_camel(col_name)
                constraint = None
            if target_name in corrected or target_name in expected_names and target_name in corrected:
                continue
            val, src = _pick_value_with_source(
                target_name,
                None,
                constraint,
                table=table,
                fallback_tables=fallback_tables,
                code_table_values=code_table_values,
                run_token=run_token,
                seed=seed + 200 + enriched_count,
                create_like=create_like,
                primary_keys_norm=primary_keys_norm,
                db_col=col,
                variables=variables,
            )
            corrected[target_name] = val
            existing_norm.add(col_norm)
            enriched_count += 1
            data_enriched = True
            issues.append(
                {
                    "code": "missing_required",
                    "severity": "error",
                    "location": location,
                    "field": full_field(target_name),
                    "message": f"数据库表字段「{col_name}」为 NOT NULL，已从 {src} 补齐",
                    "expected": _db_column_type_name(col),
                    "actual": None,
                }
            )
            diffs.append(
                {
                    "location": location,
                    "field": full_field(target_name),
                    "change": "add",
                    "before": None,
                    "after": redact_sensitive_data(val),
                    "source": src,
                }
            )

        # 再补齐有真实 DB/码表样例的 DTO 非审计字段（最多 MAX_CREATE_ENRICH_FIELDS 个）
        for fc in expected_fields:
            if enriched_count >= MAX_CREATE_ENRICH_FIELDS:
                break
            if fc.name in corrected or _norm(fc.name) in AUDIT_COLUMNS_NORM or _is_sensitive(fc.name):
                continue
            doc_val = _find_code_table(fc.name, code_table_values)
            sample = _find_sample(table, fallback_tables, fc.name)
            if doc_val is None and sample is None:
                continue
            val, src = _pick_value_with_source(
                fc.name,
                None,
                fc,
                table=table,
                fallback_tables=fallback_tables,
                code_table_values=code_table_values,
                run_token=run_token,
                seed=seed + 300 + enriched_count,
                create_like=create_like,
                primary_keys_norm=primary_keys_norm,
                db_col=db_cols.get(_norm(fc.name)),
                variables=variables,
            )
            corrected[fc.name] = val
            enriched_count += 1
            data_enriched = True
            diffs.append(
                {
                    "location": location,
                    "field": full_field(fc.name),
                    "change": "add",
                    "before": None,
                    "after": redact_sensitive_data(val),
                    "source": src,
                }
            )

    return corrected, data_enriched


def audit_and_synthesize_plan(
    *,
    case: Any,
    contract: EndpointParamContract | None,
    table: Any,
    fallback_tables: list[Any],
    code_table_values: dict[str, Any] | None,
    variables: dict[str, Any],
    existing_path_values: dict[str, str],
    run_token: str,
    seed: int,
    create_like: bool,
) -> AuditSynthesisResult:
    """校验单个用例传参是否与源码+数据库一致，并合成修正后的请求."""
    orig_method = str(case.method or "GET").upper()
    orig_params = copy.deepcopy(dict(case.params or {}))
    orig_body = copy.deepcopy(case.body)
    db_cols = _db_columns_by_norm(table)
    primary_keys_norm = {
        _norm(pk) for pk in (getattr(table, "primary_key", None) or [])
    }

    issues: list[dict[str, Any]] = []
    diffs: list[dict[str, Any]] = []
    corrected_method = orig_method
    corrected_params = copy.deepcopy(orig_params)
    corrected_body = copy.deepcopy(orig_body)
    has_corrected_body = orig_body is not None
    corrected_path_values = dict(existing_path_values)
    data_enriched = False

    if contract is not None:
        # 1) HTTP 方法核对
        if contract.http_method != "ANY" and contract.http_method.upper() != orig_method:
            corrected_method = contract.http_method.upper()
            issues.append(
                {
                    "code": "method_mismatch",
                    "severity": "error",
                    "location": "method",
                    "field": "method",
                    "message": f"请求方法应为 {corrected_method}，当前用例为 {orig_method}",
                    "expected": corrected_method,
                    "actual": orig_method,
                }
            )
            diffs.append(
                {
                    "location": "method",
                    "field": "method",
                    "change": "replace",
                    "before": orig_method,
                    "after": corrected_method,
                    "source": "source_code",
                }
            )

        # 2) Path 参数核对
        for pv in contract.path_params:
            cur_val = corrected_path_values.get(pv.name)
            if cur_val is None or cur_val == "":
                val, src = _pick_value_with_source(
                    pv.name,
                    None,
                    pv,
                    table=table,
                    fallback_tables=fallback_tables,
                    code_table_values=code_table_values,
                    run_token=run_token,
                    seed=seed,
                    create_like=create_like,
                    primary_keys_norm=primary_keys_norm,
                    db_col=db_cols.get(_norm(pv.name)),
                    variables=variables,
                )
                corrected_path_values[pv.name] = str(val)
                issues.append(
                    {
                        "code": "missing_required",
                        "severity": "error",
                        "location": "path",
                        "field": pv.name,
                        "message": f"缺少路径参数「{pv.name}」，已从 {src} 补齐",
                        "expected": pv.type_name,
                        "actual": None,
                    }
                )
                diffs.append(
                    {
                        "location": "path",
                        "field": pv.name,
                        "change": "add",
                        "before": None,
                        "after": str(val),
                        "source": src,
                    }
                )

        # 3) Query / Body / Form 位置错配检测与自动迁移
        expects_body = contract.body_type_name is not None
        expects_form = bool(getattr(contract, "form_params", None))
        expects_query = bool(contract.query_params)
        working_params = copy.deepcopy(orig_params)
        working_body = copy.deepcopy(orig_body)
        working_has_body = orig_body is not None

        if (expects_body or expects_form) and not expects_query and working_params and (working_body is None or working_body == {}):
            # Query -> Body / Form
            target_desc = "Form/Multipart 字段" if expects_form and not expects_body else "@RequestBody"
            issues.append(
                {
                    "code": "location_mismatch",
                    "severity": "error",
                    "location": "body",
                    "field": "params -> body",
                    "message": f"源码声明使用 {target_desc}，但原用例把参数放在 Query 中，已迁移到 Body/Form",
                    "expected": "form" if expects_form and not expects_body else "body",
                    "actual": "query",
                }
            )
            diffs.append(
                {
                    "location": "body",
                    "field": "params -> body",
                    "change": "move",
                    "before": redact_sensitive_data(working_params),
                    "after": f"移入 Body/Form ({len(working_params)} 字段)",
                    "source": "source_code",
                }
            )
            working_body = copy.deepcopy(working_params)
            working_params = {}
            working_has_body = True
        elif not expects_body and not expects_form and expects_query and isinstance(working_body, dict) and working_body and not working_params:
            # Body -> Query
            issues.append(
                {
                    "code": "location_mismatch",
                    "severity": "error",
                    "location": "query",
                    "field": "body -> params",
                    "message": "源码声明使用 Query/@RequestParam 参数而非 JSON Body，已迁移到 Query",
                    "expected": "query",
                    "actual": "body",
                }
            )
            diffs.append(
                {
                    "location": "query",
                    "field": "body -> params",
                    "change": "move",
                    "before": redact_sensitive_data(working_body),
                    "after": f"移入 Query ({len(working_body)} 字段)",
                    "source": "source_code",
                }
            )
            working_params = copy.deepcopy(working_body)
            working_body = None
            working_has_body = True  # 标记需显式覆盖 body 为 None

        # 4) 校验并重构 Query 参数
        if expects_query or working_params:
            q_out, q_enriched = _audit_object_container(
                "query",
                working_params,
                contract.query_params,
                is_open=not expects_query and (expects_body or expects_form),
                table=table,
                fallback_tables=fallback_tables,
                code_table_values=code_table_values,
                run_token=run_token,
                seed=seed,
                create_like=create_like,
                primary_keys_norm=primary_keys_norm,
                db_cols=db_cols,
                variables=variables,
                issues=issues,
                diffs=diffs,
                enrich_from_db=False,
            )
            corrected_params = q_out
            data_enriched = data_enriched or q_enriched
        else:
            corrected_params = {}

        # 5) 校验并重构 Body
        if expects_body:
            has_corrected_body = True
            if contract.body_is_array:
                raw_items = working_body if isinstance(working_body, list) else []
                if working_body is not None and not isinstance(working_body, list):
                    issues.append(
                        {
                            "code": "type_mismatch",
                            "severity": "error",
                            "location": "body",
                            "field": "body",
                            "message": f"源码期望数组请求体 ({contract.body_type_name})，实际为 {type(working_body).__name__}",
                            "expected": "array",
                            "actual": type(working_body).__name__,
                        }
                    )
                    raw_items = [working_body] if isinstance(working_body, dict) else []
                if not raw_items and contract.body_required:
                    item_out, item_enriched = _audit_object_container(
                        "body",
                        {},
                        contract.body_fields,
                        is_open=contract.body_is_open,
                        table=table,
                        fallback_tables=fallback_tables,
                        code_table_values=code_table_values,
                        run_token=run_token,
                        seed=seed,
                        create_like=create_like,
                        primary_keys_norm=primary_keys_norm,
                        db_cols=db_cols,
                        variables=variables,
                        issues=issues,
                        diffs=diffs,
                        enrich_from_db=create_like,
                        prefix="[0]",
                    )
                    corrected_body = [item_out] if item_out else []
                    data_enriched = data_enriched or item_enriched
                else:
                    out_items: list[Any] = []
                    for elem_i, elem in enumerate(raw_items):
                        if isinstance(elem, dict):
                            item_out, item_enriched = _audit_object_container(
                                "body",
                                elem,
                                contract.body_fields,
                                is_open=contract.body_is_open,
                                table=table,
                                fallback_tables=fallback_tables,
                                code_table_values=code_table_values,
                                run_token=run_token,
                                seed=seed + elem_i,
                                create_like=create_like,
                                primary_keys_norm=primary_keys_norm,
                                db_cols=db_cols,
                                variables=variables,
                                issues=issues,
                                diffs=diffs,
                                enrich_from_db=create_like,
                                prefix=f"[{elem_i}]",
                            )
                            out_items.append(item_out)
                            data_enriched = data_enriched or item_enriched
                        else:
                            out_items.append(elem)
                    corrected_body = out_items
            else:
                if working_body is None and contract.body_required:
                    issues.append(
                        {
                            "code": "missing_required",
                            "severity": "error",
                            "location": "body",
                            "field": "body",
                            "message": f"缺少必填请求体 ({contract.body_type_name})，已根据源码与数据库生成",
                            "expected": contract.body_type_name,
                            "actual": None,
                        }
                    )
                base_dict = working_body if isinstance(working_body, dict) else {}
                b_out, b_enriched = _audit_object_container(
                    "body",
                    base_dict,
                    contract.body_fields,
                    is_open=contract.body_is_open,
                    table=table,
                    fallback_tables=fallback_tables,
                    code_table_values=code_table_values,
                    run_token=run_token,
                    seed=seed,
                    create_like=create_like,
                    primary_keys_norm=primary_keys_norm,
                    db_cols=db_cols,
                    variables=variables,
                    issues=issues,
                    diffs=diffs,
                    enrich_from_db=create_like,
                )
                corrected_body = b_out
                data_enriched = data_enriched or b_enriched
        elif expects_form:
            has_corrected_body = True
            base_form = working_body if isinstance(working_body, dict) else {}
            f_out, f_enriched = _audit_object_container(
                "form",
                base_form,
                contract.form_params,
                is_open=False,
                table=table,
                fallback_tables=fallback_tables,
                code_table_values=code_table_values,
                run_token=run_token,
                seed=seed,
                create_like=create_like,
                primary_keys_norm=primary_keys_norm,
                db_cols=db_cols,
                variables=variables,
                issues=issues,
                diffs=diffs,
                enrich_from_db=create_like,
            )
            corrected_body = f_out
            data_enriched = data_enriched or f_enriched
        else:
            corrected_body = working_body
            has_corrected_body = working_has_body
    else:
        # 未匹配源码契约：仅做数据库样例替换、主键隔离与长度校验
        if orig_params:
            q_out, q_enriched = _audit_object_container(
                "query",
                orig_params,
                [],
                is_open=True,
                table=table,
                fallback_tables=fallback_tables,
                code_table_values=code_table_values,
                run_token=run_token,
                seed=seed,
                create_like=create_like,
                primary_keys_norm=primary_keys_norm,
                db_cols=db_cols,
                variables=variables,
                issues=issues,
                diffs=diffs,
                enrich_from_db=False,
            )
            corrected_params = q_out
            data_enriched = data_enriched or q_enriched
        if isinstance(orig_body, dict):
            b_out, b_enriched = _audit_object_container(
                "body",
                orig_body,
                [],
                is_open=True,
                table=table,
                fallback_tables=fallback_tables,
                code_table_values=code_table_values,
                run_token=run_token,
                seed=seed,
                create_like=create_like,
                primary_keys_norm=primary_keys_norm,
                db_cols=db_cols,
                variables=variables,
                issues=issues,
                diffs=diffs,
                enrich_from_db=False,
            )
            corrected_body = b_out
            has_corrected_body = True
            data_enriched = data_enriched or b_enriched
        elif orig_body is not None:
            corrected_body = orig_body
            has_corrected_body = True

    error_count = sum(1 for item in issues if item.get("severity") == "error")
    warning_count = sum(1 for item in issues if item.get("severity") == "warning")
    if contract is None:
        status = "unmatched"
    elif error_count > 0:
        status = "mismatch"
    else:
        status = "valid"

    param_audit = {
        "status": status,
        "error_count": error_count,
        "warning_count": warning_count,
        "data_enriched": data_enriched,
        "matched_source": (
            f"{contract.controller}.{contract.method_name}"
            if contract is not None
            else None
        ),
        "issues": issues,
        "field_diffs": diffs,
        "original_request": {
            "method": orig_method,
            "params": redact_sensitive_data(orig_params),
            "body": redact_sensitive_data(orig_body),
        },
        "corrected_request": {
            "method": corrected_method,
            "params": redact_sensitive_data(corrected_params),
            "body": redact_sensitive_data(corrected_body if has_corrected_body else None),
        },
        "expected_contract": contract.to_dict() if contract is not None else None,
    }

    return AuditSynthesisResult(
        corrected_method=corrected_method,
        corrected_params=corrected_params,
        corrected_body=corrected_body,
        has_corrected_body=has_corrected_body,
        corrected_path_values=corrected_path_values,
        param_audit=param_audit,
    )
