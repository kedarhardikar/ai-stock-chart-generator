"""Integration tests for M3: maths and the guarded query runner on the REAL seeded data.

Needs the server running and seeded (scripts/db.py start, scripts/seed.py).
    uv run pytest -m integration
"""

from datetime import date

import psycopg
import pytest

from dalalbot.analytics.prices import load_prices
from dalalbot.analytics.summary import compare, stock_summary
from dalalbot.db import connect
from dalalbot.sql_guard import UnsafeSqlError, run_readonly_query

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module", autouse=True)
def needs_seeded_prices():
    try:
        with connect("reader") as conn:
            n = conn.execute("SELECT count(*) FROM raw.daily_prices WHERE symbol IN ('TCS', 'INFY', 'NIFTY50')").fetchone()[0]
    except (psycopg.OperationalError, RuntimeError) as e:
        pytest.skip(f"database not ready ({e})")
    if n == 0:
        pytest.skip("prices not seeded. Run: uv run python scripts/seed.py")


@pytest.fixture(scope="module")
def prices():
    with connect("reader") as conn:
        return load_prices(conn, ["TCS", "INFY", "NIFTY50"], start=date(2023, 1, 1))


def test_load_prices_gives_one_column_per_symbol(prices):
    assert list(prices.columns) == ["TCS", "INFY", "NIFTY50"]
    assert prices.index.is_monotonic_increasing
    assert len(prices) > 500  # about 3 years of trading days


def test_load_prices_unknown_symbol_is_a_clear_error():
    with connect("reader") as conn, pytest.raises(LookupError, match="ensure_data"):
        load_prices(conn, ["NOT_LOADED"])


def test_real_summary_is_sane(prices):
    out = stock_summary(prices["TCS"], benchmark=prices["NIFTY50"])
    assert -90 < out["total_return_pct"] < 500
    assert 5 < out["annual_volatility_pct"] < 80  # large-cap stocks: roughly 15-35%
    assert -90 < out["max_drawdown_pct"] <= 0
    assert 0 <= out["rsi_14"] <= 100
    assert -1 < out["beta_vs_benchmark"] < 3


def test_real_comparison_correlation(prices):
    out = compare(prices[["TCS", "INFY"]])
    assert 0.3 < out["correlation"]["TCS"]["INFY"] < 1.0  # both IT services: strongly linked


def test_guarded_query_runs_as_reader():
    result = run_readonly_query(
        "SELECT symbol, count(*) AS days FROM analytics.daily_prices WHERE symbol = 'TCS' GROUP BY symbol"
    )
    assert result.columns == ["symbol", "days"]
    assert result.rows[0][0] == "TCS" and result.rows[0][1] > 5000
    assert result.sql.endswith("LIMIT 5000")


def test_row_limit_is_enforced_and_reported():
    result = run_readonly_query("SELECT * FROM raw.daily_prices", max_rows=100)
    assert len(result.rows) == 100 and result.truncated


def test_database_errors_come_back_as_fixable_messages():
    # A typo'd column: the guard can't know it's wrong, Postgres can. The agent must get the reason.
    with pytest.raises(UnsafeSqlError, match='column "adjclose" does not exist'):
        run_readonly_query("SELECT adjclose FROM raw.daily_prices")


def test_dangerous_query_never_reaches_the_database():
    with pytest.raises(UnsafeSqlError, match="only SELECT"):
        run_readonly_query("DELETE FROM raw.daily_prices")
    with connect("reader") as conn:
        assert conn.execute("SELECT count(*) FROM raw.daily_prices").fetchone()[0] > 100_000
