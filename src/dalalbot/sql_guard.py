"""The gate every AI-written SQL query passes through before it reaches the database.

    check_sql("SELECT * FROM analytics.daily_prices WHERE symbol = 'TCS'")
      -> "SELECT * FROM analytics.daily_prices WHERE symbol = 'TCS' LIMIT 5000"   (safe, runnable)
    check_sql("DELETE FROM raw.daily_prices")
      -> raises UnsafeSqlError("only SELECT queries are allowed (got Delete)")

The error messages are written for the LLM: in M4 they are fed back so it can fix its own query.

This is layer 1 of 3. Even if something slipped through, layer 2 (the read-only database login)
and layer 3 (the 10-second statement timeout) still stop it. See docs/04 and docs/07.
"""

from dataclasses import dataclass

import psycopg
import sqlglot
import sqlglot.errors
import sqlglot.expressions as exp

from dalalbot.db import connect

DEFAULT_MAX_ROWS = 5000
ALLOWED_SCHEMAS = {"raw", "analytics", "scratch"}

# Anything that changes data, structure, permissions or server state.
FORBIDDEN_NODES = (
    exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Alter,
    exp.TruncateTable, exp.Grant, exp.Copy, exp.Command, exp.Set, exp.Transaction,
    exp.Commit, exp.Rollback, exp.Into, exp.Lock,
)  # fmt: skip
# Postgres admin/system functions start with "pg_" (pg_sleep, pg_read_file, pg_terminate_backend, ...).
FORBIDDEN_FUNCTION_PREFIXES = ("pg_", "lo_", "dblink", "set_config", "query_to_xml", "current_setting")


class UnsafeSqlError(ValueError):
    """The query was rejected. The message says why, in words an LLM can act on."""


def _function_name(node: exp.Func) -> str:
    return (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()


def check_sql(sql: str, max_rows: int = DEFAULT_MAX_ROWS) -> str:
    """Return a safe, runnable version of `sql`, or raise UnsafeSqlError explaining the problem."""
    if not sql or not sql.strip():
        raise UnsafeSqlError("the query is empty")
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.ParseError as e:
        raise UnsafeSqlError(f"could not parse the SQL: {str(e).splitlines()[0]}") from e

    # 1. exactly one statement (no "SELECT ...; DROP ...")
    if len(statements) != 1:
        raise UnsafeSqlError(f"send exactly one statement, got {len(statements)}")
    tree = statements[0]

    # 2. it must be a query (SELECT, or UNION/INTERSECT/EXCEPT of SELECTs)
    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        raise UnsafeSqlError(f"only SELECT queries are allowed (got {type(tree).__name__})")

    # 3. nothing anywhere inside it may modify anything (catches e.g. WITH x AS (DELETE ...) SELECT ...)
    for node in tree.walk():
        if isinstance(node, FORBIDDEN_NODES):
            raise UnsafeSqlError(f"only SELECT queries are allowed (found {type(node).__name__})")

    # 4. no system/admin functions
    for func in tree.find_all(exp.Func):
        name = _function_name(func)
        if name.startswith(FORBIDDEN_FUNCTION_PREFIXES):
            raise UnsafeSqlError(f"function {name}() is not allowed")

    # 5. only our schemas (CTE names like `WITH monthly AS (...)` are fine without a schema)
    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        if not table.name:  # e.g. a table-valued function such as generate_series(...)
            continue
        if not table.db and table.name.lower() in cte_names:
            continue
        if table.db.lower() not in ALLOWED_SCHEMAS:
            where = f"{table.db}.{table.name}" if table.db else table.name
            raise UnsafeSqlError(
                f"table {where} is not allowed; use a schema-qualified table from "
                f"{', '.join(sorted(ALLOWED_SCHEMAS))} (e.g. analytics.daily_prices)"
            )

    # 6. cap the number of rows
    return _with_row_limit(tree, max_rows).sql(dialect="postgres")


def _with_row_limit(tree: exp.Expression, max_rows: int) -> exp.Expression:
    if isinstance(tree, exp.SetOperation):  # UNION: wrap it so the limit applies to the whole result
        tree = exp.select("*").from_(tree.subquery("q"))
    limit = tree.args.get("limit")
    current = limit.expression if limit else None
    if isinstance(current, exp.Literal) and current.is_int and int(current.this) <= max_rows:
        return tree  # already limited to an acceptable size
    return tree.limit(max_rows, copy=False)


# ---------------------------------------------------------------- running a checked query


@dataclass
class QueryResult:
    sql: str  # the query that actually ran (with LIMIT)
    columns: list[str]
    rows: list[tuple]
    truncated: bool  # True if the row limit was hit, so there may be more data


def run_readonly_query(sql: str, max_rows: int = DEFAULT_MAX_ROWS) -> QueryResult:
    """check_sql + run it as the read-only login. Database errors come back as UnsafeSqlError
    too (with Postgres's message), so the agent can fix its query either way."""
    safe_sql = check_sql(sql, max_rows)
    try:
        with connect("reader") as conn, conn.cursor() as cur:
            cur.execute(safe_sql)
            columns = [c.name for c in cur.description]
            rows = cur.fetchall()
    except psycopg.Error as e:
        message = (e.diag.message_primary or str(e)).strip()
        hint = f" (hint: {e.diag.message_hint})" if e.diag.message_hint else ""
        raise UnsafeSqlError(f"the database rejected the query: {message}{hint}") from e
    return QueryResult(safe_sql, columns, rows, truncated=len(rows) >= max_rows)
