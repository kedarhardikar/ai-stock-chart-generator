"""Integration: the new tools on the real database (read-only login), and the generated data scope.

    uv run pytest -m integration
"""

import json

import psycopg
import pytest

from dalalbot.agents.data_scope import SCHEMA_TEXT
from dalalbot.agents.tools import CHART_ERROR_PREFIX, SQL_ERROR_PREFIX, make_chart, make_sql_chart, technical_indicators
from dalalbot.db import connect
from dalalbot.schema_doc import describe_schema

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module", autouse=True)
def stocks_loaded():
    try:
        with connect("reader") as conn:
            have = {r[0] for r in conn.execute("SELECT DISTINCT symbol FROM raw.daily_prices").fetchall()}
    except (psycopg.OperationalError, RuntimeError) as e:
        pytest.skip(f"database not ready ({e})")
    if not {"TCS", "INFY"} <= have:
        pytest.skip("TCS and INFY prices are not stored yet")


@pytest.fixture(autouse=True)
def charts_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr("dalalbot.charts.CHART_DIR", tmp_path)  # keep test charts out of tmp/charts


def call(tool, **args):
    return tool.invoke({"type": "tool_call", "id": "1", "name": tool.name, "args": args})


def test_generated_data_scope_matches_the_live_database():
    with connect("reader") as conn:
        assert describe_schema(conn) == SCHEMA_TEXT, "run: uv run python scripts/gen_data_scope.py"


def test_technical_indicators_real():
    out = technical_indicators.invoke({"symbols": ["TCS", "INFY"], "start_date": "2025-11-28"})
    assert out.startswith("Technical indicators (close prices), period")
    lines = out.splitlines()
    assert lines[1] == "metric | TCS | INFY"
    assert any(l.startswith("RSI 14 |") for l in lines) and any(l.startswith("MACD / signal / histogram |") for l in lines)
    assert "n/a" not in next(l for l in lines if l.startswith("SMA 20 / 50 / 200"))  # warm-up history was loaded


@pytest.mark.parametrize(
    ("kind", "symbols"), [("candlestick", ["TCS"]), ("macd", ["TCS", "INFY"]), ("correlation_heatmap", ["TCS", "INFY", "NIFTY50"])]
)
def test_new_chart_kinds_real(kind, symbols):
    msg = call(make_chart, symbols=symbols, kind=kind, start_date="2025-11-28")
    assert msg.content.startswith("Chart saved"), msg.content
    chart = msg.artifact
    assert chart["spec"] == {"type": "recipe", "recipe": kind, "symbols": symbols, "start_date": "2025-11-28",
                             "end_date": None, "options": chart["spec"]["options"]}  # fmt: skip
    figure = json.loads(open(chart["json_path"], encoding="utf-8").read())
    assert figure["data"]


def test_make_chart_unknown_stock_is_an_error_not_a_crash():
    msg = call(make_chart, symbols=["NOTASTOCK"], kind="price")
    assert msg.content.startswith("ERROR:") and msg.artifact is None


def test_sql_chart_real_and_guarded():
    query = """SELECT date_trunc('month', trade_date)::date AS month, symbol, avg(volume)::numeric AS avg_volume
               FROM analytics.daily_prices WHERE symbol IN ('TCS', 'INFY') AND trade_date >= '2026-01-01'
               GROUP BY 1, 2 ORDER BY 1"""
    msg = call(make_sql_chart, query=query, chart_type="bar", x="month", y=["avg_volume"], series="symbol", title="Volume")
    assert msg.content.startswith("Chart saved"), msg.content
    assert set(msg.artifact["symbols"]) == {"TCS", "INFY"} and msg.artifact["spec"]["sql"] == query
    bad = call(make_sql_chart, query="SELECT nope FROM analytics.daily_prices", chart_type="line", x="nope", y=["nope"], title="t")
    assert bad.content.startswith(SQL_ERROR_PREFIX) and "does not exist" in bad.content
    wrong = call(make_sql_chart, query="SELECT symbol FROM raw.symbols LIMIT 3", chart_type="bar", x="symbol", y=["symbol"], title="t")
    assert wrong.content.startswith(CHART_ERROR_PREFIX)
