"""Tests for the agent's tools: formatting (unit) and the real tools on real data (integration)."""

import json

import psycopg
import pytest

from dalalbot.agents.tools import SQL_ERROR_PREFIX, analyze_stocks, find_stock, format_table, run_sql
from dalalbot.db import connect

# ---------------------------------------------------------------- unit


def test_format_table_shows_header_and_rows():
    out = format_table(["symbol", "close"], [("TCS", 2376.2), ("INFY", 1098.0)])
    assert out.splitlines() == ["symbol | close", "TCS | 2,376.20", "INFY | 1,098.00"]


def test_format_table_cuts_long_results():
    out = format_table(["n"], [(i,) for i in range(100)], max_rows=5)
    assert len(out.splitlines()) == 1 + 5 + 1
    assert "95 more rows not shown" in out


# ---------------------------------------------------------------- integration (real database)


@pytest.fixture
def seeded():
    try:
        with connect("reader") as conn:
            if conn.execute("SELECT count(*) FROM raw.daily_prices WHERE symbol = 'TCS'").fetchone()[0] == 0:
                pytest.skip("not seeded")
    except (psycopg.OperationalError, RuntimeError) as e:
        pytest.skip(f"database not ready ({e})")


@pytest.mark.integration
def test_find_stock_tool(seeded):
    assert find_stock.invoke({"name": "infosys"}).startswith("INFY: Infosys Limited")
    assert "No stock found" in find_stock.invoke({"name": "zzzz nothing"})


@pytest.mark.integration
def test_analyze_stocks_tool_returns_json_with_benchmark(seeded):
    out = json.loads(analyze_stocks.invoke({"symbols": ["TCS", "INFY"], "start_date": "2024-01-01"}))
    assert set(out["stocks"]) == {"TCS", "INFY"}
    assert "beta_vs_benchmark" in out["stocks"]["TCS"]
    assert -1 <= out["correlation_of_daily_returns"]["TCS"]["INFY"] <= 1


@pytest.mark.integration
def test_analyze_stocks_tool_reports_errors_as_text(seeded):
    assert analyze_stocks.invoke({"symbols": ["NOT_LOADED"]}).startswith("ERROR:")


@pytest.mark.integration
def test_run_sql_tool_success_and_fixable_error(seeded):
    ok = run_sql.invoke({"query": "SELECT symbol, count(*) FROM raw.daily_prices WHERE symbol = 'TCS' GROUP BY symbol"})
    assert ok.startswith("1 rows:") and "TCS" in ok
    bad = run_sql.invoke({"query": "SELECT adjclose FROM raw.daily_prices"})
    assert bad.startswith(SQL_ERROR_PREFIX) and 'column "adjclose" does not exist' in bad
    blocked = run_sql.invoke({"query": "DELETE FROM raw.daily_prices"})
    assert blocked.startswith(SQL_ERROR_PREFIX) and "only SELECT" in blocked
