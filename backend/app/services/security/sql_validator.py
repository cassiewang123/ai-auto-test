"""SQL 安全校验：使用 sqlglot 解析 AST，防止危险操作.

SEC-07 改造：
- 通过 sqlglot 解析 SQL AST，禁止多语句与写操作（含 writable CTE）
- 仅允许单条只读 SELECT（含 UNION / 子查询 / 只读 WITH-CTE）
- 禁止危险函数（LOAD_FILE / SLEEP / PG_SLEEP / XP_CMDSHELL / DBMS_LOCK 等）和 INTO 子句
- 提供方言感知的 add_limit，避免注释截断与 Oracle/DM 语法错误
"""
from __future__ import annotations

import re

import sqlglot
from sqlglot import exp


class SQLValidationError(Exception):
    """SQL 安全校验失败。"""

    pass


# 禁止的 SQL 语句类型（写操作 / DDL / 命令 / 事务控制）
_OPTIONAL_FORBIDDEN_NAMES = (
    "TruncateTable",
    "Grant",
    "Revoke",
    "Set",
    "Transaction",
    "Commit",
    "Rollback",
)
FORBIDDEN_STATEMENT_TYPES: set[type[exp.Expression]] = {
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Drop,
    exp.Create,
    exp.Alter,
    exp.Command,
    exp.Merge,
    *(
        cls
        for name in _OPTIONAL_FORBIDDEN_NAMES
        if isinstance((cls := getattr(exp, name, None)), type)
    ),
}

# 禁止的危险函数名（统一大写）
FORBIDDEN_FUNCTIONS = {
    "LOAD_FILE",
    "INTO_OUTFILE",
    "INTO_DUMPFILE",
    "BENCHMARK",
    "SLEEP",
    "PG_SLEEP",
    "WAITFOR",
    "EXEC",
    "EXECUTE",
    "XP_CMDSHELL",
    "DBMS_LOCK",
    "EXTRACTVALUE",
    "UPDATEXML",
    "UTL_HTTP",
    "UTL_FILE",
    "UTL_TCP",
    "DBMS_PIPE",
    "LOAD_EXTENSION",
    "PG_READ_FILE",
    "PG_LS_DIR",
    "COPY",
}

# 允许的只读语句类型
_ALLOWED_TYPES = (exp.Select, exp.Union, exp.Subquery, exp.With)

_TRAILING_LINE_COMMENT_RE = re.compile(r"--[^\r\n]*\Z")
_TRAILING_BLOCK_COMMENT_RE = re.compile(r"/\*.*?\*/\Z", re.S)


def _strip_trailing_comments_and_semicolons(sql: str) -> str:
    """安全剥离 SQL 末尾空白、分号与注释，避免追加分页子句被注释吞掉。"""
    cleaned = sql.strip()
    while True:
        prev = cleaned
        cleaned = cleaned.rstrip().rstrip(";").rstrip()
        cleaned = _TRAILING_LINE_COMMENT_RE.sub("", cleaned).rstrip()
        cleaned = _TRAILING_BLOCK_COMMENT_RE.sub("", cleaned).rstrip()
        if cleaned == prev:
            break
    return cleaned


def _check_node_forbidden_function(node: exp.Expression) -> None:
    if isinstance(node, (exp.Anonymous, exp.Func)):
        candidates: list[str] = []
        raw_name = getattr(node, "name", "")
        if raw_name:
            candidates.append(str(raw_name).upper())
        if hasattr(node, "sql_name"):
            try:
                sql_name = node.sql_name()
            except Exception:
                sql_name = ""
            if sql_name:
                candidates.append(str(sql_name).upper())
        for name in candidates:
            if name in FORBIDDEN_FUNCTIONS:
                raise SQLValidationError(f"禁止的函数: {name}")

    if isinstance(node, exp.Dot):
        left = (getattr(node.this, "name", "") or "").upper()
        right = (getattr(node.expression, "name", "") or "").upper()
        for candidate in (left, right, f"{left}.{right}" if left and right else ""):
            if candidate in FORBIDDEN_FUNCTIONS:
                raise SQLValidationError(f"禁止的函数: {candidate}")


def validate_sql(sql: str) -> str:
    """校验 SQL 语句安全性，返回清洗后的 SQL。

    校验规则：
    1. SQL 非空
    2. sqlglot 能成功解析，且仅允许单条语句（拒绝多语句注入）
    3. 顶层语句必须为只读类型（SELECT / UNION / Subquery / With）
    4. 递归遍历整棵 AST，禁止任何写操作节点（阻断 writable CTE）
    5. 递归禁止危险函数及 Oracle/PG/SQLServer 危险包调用
    6. 禁止任何 INTO 子句（防止 INTO OUTFILE/DUMPFILE）
    """
    sql = sql.strip()
    if not sql:
        raise SQLValidationError("SQL 不能为空")

    try:
        parsed = sqlglot.parse(sql)
    except Exception as e:
        raise SQLValidationError(f"SQL 解析失败: {e}")

    stmts = [stmt for stmt in parsed if stmt is not None]
    if not stmts:
        raise SQLValidationError("SQL 解析结果为空")
    if len(stmts) != 1:
        raise SQLValidationError("禁止多语句 SQL，仅允许单条 SELECT 查询")

    stmt = stmts[0]
    stmt_type = type(stmt)

    # 检查顶层语句类型
    if stmt_type in FORBIDDEN_STATEMENT_TYPES:
        raise SQLValidationError(
            f"禁止的 SQL 操作类型: {stmt_type.__name__}"
        )

    # 只允许 SELECT（含只读 WITH/CTE / UNION / 子查询）
    if not isinstance(stmt, _ALLOWED_TYPES):
        raise SQLValidationError(
            f"仅允许 SELECT 查询，当前类型: {stmt_type.__name__}"
        )

    # 递归遍历整棵 AST，阻断 writable CTE / 子查询写操作 / 危险函数 / INTO 子句
    for node in stmt.walk():
        node_type = type(node)
        if node_type in FORBIDDEN_STATEMENT_TYPES:
            raise SQLValidationError(
                f"禁止的 SQL 操作类型: {node_type.__name__}"
            )
        if isinstance(node, exp.Into):
            raise SQLValidationError("禁止 INTO 子句")
        _check_node_forbidden_function(node)

    return sql


def add_limit(
    sql: str,
    max_rows: int = 1000,
    dialect: str | None = None,
) -> str:
    """如果 SQL 没有 LIMIT/FETCH 子句，按方言添加行数限制。

    防止无限制的全表扫描导致资源耗尽。
    """
    parsed = sqlglot.parse_one(sql)
    if parsed.find(exp.Limit) or parsed.find(exp.Fetch):
        return sql
    cleaned = _strip_trailing_comments_and_semicolons(sql)
    limit = int(max_rows)
    if (dialect or "").strip().lower() in {"oracle", "dm", "dameng"}:
        return f"{cleaned} FETCH FIRST {limit} ROWS ONLY"
    return f"{cleaned} LIMIT {limit}"
