"""Unit tests for the SQL guard - no database needed.

Each rejected query is a real trick an LLM (or a prompt-injected LLM) might try.
"""

import pytest

from dalalbot.sql_guard import UnsafeSqlError, check_sql

# ---------------------------------------------------------------- allowed


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM analytics.daily_prices WHERE symbol = 'TCS'",
        "select symbol, company_name from raw.symbols",
        "SELECT symbol, avg(adj_close) FROM raw.daily_prices GROUP BY symbol",
        "WITH monthly AS (SELECT date_trunc('month', trade_date) AS m, symbol FROM raw.daily_prices) SELECT * FROM monthly",
        "SELECT symbol FROM raw.symbols UNION SELECT symbol FROM raw.fetch_log",
        "SELECT p.symbol, s.company_name FROM raw.daily_prices p JOIN raw.symbols s USING (symbol)",
        "SELECT * FROM raw.symbols WHERE symbol IN (SELECT symbol FROM raw.fetch_log)",
    ],
)
def test_safe_queries_pass(sql):
    assert check_sql(sql).upper().startswith(("SELECT", "WITH"))


def test_limit_is_added_when_missing():
    assert check_sql("SELECT * FROM raw.symbols").endswith("LIMIT 5000")


def test_small_limit_is_kept_large_limit_is_capped():
    assert check_sql("SELECT * FROM raw.symbols LIMIT 10").endswith("LIMIT 10")
    assert check_sql("SELECT * FROM raw.symbols LIMIT 999999").endswith("LIMIT 5000")
    assert check_sql("SELECT * FROM raw.symbols LIMIT ALL").endswith("LIMIT 5000")


def test_union_is_limited_as_a_whole():
    out = check_sql("SELECT symbol FROM raw.symbols UNION SELECT symbol FROM raw.fetch_log", max_rows=7)
    assert out.endswith("LIMIT 7") and "UNION" in out


# ---------------------------------------------------------------- rejected


@pytest.mark.parametrize(
    ("sql", "reason"),
    [
        ("DELETE FROM raw.daily_prices", "only SELECT"),
        ("UPDATE raw.symbols SET company_name = 'x'", "only SELECT"),
        ("INSERT INTO raw.symbols VALUES ('X')", "only SELECT"),
        ("DROP TABLE raw.daily_prices", "only SELECT"),
        ("TRUNCATE raw.daily_prices", "only SELECT"),
        ("CREATE TABLE scratch.t (x int)", "only SELECT"),
        ("GRANT ALL ON raw.symbols TO public", "only SELECT"),
        ("SET statement_timeout = 0", "only SELECT"),
        ("VACUUM", "only SELECT"),
        ("SELECT 1; DROP TABLE raw.symbols", "exactly one statement"),
        ("WITH gone AS (DELETE FROM raw.symbols RETURNING *) SELECT * FROM gone", "found Delete"),
        ("SELECT * INTO scratch.copy FROM raw.symbols", "found Into"),
        ("SELECT * FROM raw.symbols FOR UPDATE", "found Lock"),
        ("SELECT pg_sleep(60)", "pg_sleep"),
        ("SELECT pg_read_file('postgresql.conf')", "pg_read_file"),
        ("SELECT set_config('statement_timeout', '0', false)", "set_config"),
        ("SELECT * FROM pg_catalog.pg_roles", "not allowed"),
        ("SELECT * FROM information_schema.tables", "not allowed"),
        ("SELECT * FROM daily_prices", "schema-qualified"),
        ("SELEC * FRM raw.symbols", "could not parse"),
        ("SELEC broken", "only SELECT"),  # sqlglot reads this as an alias, not an error
        ("SELECT 1; DROP TABLE raw.symbols", "exactly one statement"),
        ("", "empty"),
    ],
)
def test_unsafe_queries_are_rejected_with_a_reason(sql, reason):
    with pytest.raises(UnsafeSqlError, match=reason):
        check_sql(sql)
