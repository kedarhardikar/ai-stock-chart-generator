"""Integration tests for M2 market data, against the real database.

The ensure_data tests replace the MCP call with fake rows, so they are exact and need no
internet. One test (marked) does call the real market MCP server -> Yahoo.

    uv run pytest -m integration
"""

from datetime import date, datetime, timedelta, timezone

import psycopg
import pytest

from dalalbot.data import ingest
from dalalbot.data.ingest import UnknownSymbolError, ensure_data
from dalalbot.data.symbols import resolve_symbol
from dalalbot.db import connect
from dalalbot.mcp_clients import call_tool, market_session

pytestmark = pytest.mark.integration

TEST_SYMBOL = "ZZTEST"


@pytest.fixture(scope="module", autouse=True)
def database_must_be_seeded():
    try:
        with connect("reader") as conn:
            count = conn.execute("SELECT count(*) FROM raw.symbols").fetchone()[0]
    except (psycopg.OperationalError, RuntimeError) as e:
        pytest.skip(f"database not ready ({e}). Run scripts/db.py start")
    if count == 0:
        pytest.skip("symbol master empty. Run: uv run python scripts/seed.py --symbols-only")


@pytest.fixture
def test_symbol():
    """A fake stock that exists only during one test."""
    with connect("app") as conn:
        conn.execute(
            "INSERT INTO raw.symbols (symbol, yahoo_symbol, company_name) VALUES (%s, 'ZZTEST.NS', 'Test Co')",
            (TEST_SYMBOL,),
        )
    yield TEST_SYMBOL
    with connect("app") as conn:
        for table in ("raw.fetch_log", "raw.daily_prices", "raw.symbols"):
            conn.execute(f"DELETE FROM {table} WHERE symbol = %s", (TEST_SYMBOL,))


class FakeYahoo:
    """Stands in for the MCP server: returns whatever rows we tell it to and records each call."""

    def __init__(self):
        self.prices: dict[str, float] = {}  # date -> adj_close
        self.calls: list[str | None] = []  # the `start` of each call

    async def __call__(self, session, name, arguments):
        start = arguments["start"]
        self.calls.append(start)
        rows = [
            {"date": d, "open": p, "high": p, "low": p, "close": p, "adj_close": p, "volume": 10}
            for d, p in sorted(self.prices.items())
            if start is None or d >= start
        ]
        return {"rows": rows}


@pytest.fixture
def fake_yahoo(monkeypatch):
    fake = FakeYahoo()
    monkeypatch.setattr(ingest, "call_tool", fake)
    return fake


def days(n: int, start=date(2026, 1, 1), price=100.0) -> dict[str, float]:
    return {(start + timedelta(days=i)).isoformat(): price + i for i in range(n)}


T0 = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)


async def test_first_load_fetches_everything(test_symbol, fake_yahoo):
    fake_yahoo.prices = days(30)
    result = await ensure_data(test_symbol, session=object(), now=T0)
    assert (result.status, result.rows_written, result.rows_total) == ("full", 30, 30)
    assert fake_yahoo.calls == [None]  # None = full history


async def test_recently_checked_symbol_is_not_fetched_again(test_symbol, fake_yahoo):
    fake_yahoo.prices = days(30)
    await ensure_data(test_symbol, session=object(), now=T0)
    result = await ensure_data(test_symbol, session=object(), now=T0 + timedelta(hours=1))
    assert result.status == "up_to_date"
    assert len(fake_yahoo.calls) == 1


async def test_later_run_fetches_only_recent_days(test_symbol, fake_yahoo):
    fake_yahoo.prices = days(30)
    await ensure_data(test_symbol, session=object(), now=T0)
    fake_yahoo.prices = days(33)  # 3 new trading days appeared
    result = await ensure_data(test_symbol, session=object(), now=T0 + timedelta(hours=7))
    assert (result.status, result.rows_total) == ("new_days", 33)
    assert fake_yahoo.calls[1] == "2026-01-23"  # last stored day (Jan 30) minus 7 days


async def test_split_triggers_full_refetch(test_symbol, fake_yahoo):
    fake_yahoo.prices = days(30)
    await ensure_data(test_symbol, session=object(), now=T0)
    fake_yahoo.prices = {d: p / 2 for d, p in days(31).items()}  # 1:2 split: all history re-scaled
    result = await ensure_data(test_symbol, session=object(), now=T0 + timedelta(hours=7))
    assert result.status == "readjusted"
    assert fake_yahoo.calls[-1] is None  # went back for the full history
    with connect("reader") as conn:
        first_adj = conn.execute(
            "SELECT adj_close FROM raw.daily_prices WHERE symbol = %s ORDER BY trade_date LIMIT 1", (test_symbol,)
        ).fetchone()[0]
    assert first_adj == 50.0  # the OLD rows were corrected too, not just the new ones


async def test_unknown_symbol_is_rejected(fake_yahoo):
    with pytest.raises(UnknownSymbolError):
        await ensure_data("NOT_A_REAL_SYMBOL", session=object(), now=T0)
    assert fake_yahoo.calls == []


def test_resolve_symbol_against_real_master():
    with connect("reader") as conn:
        assert resolve_symbol(conn, "infosys")[0].symbol == "INFY"
        assert resolve_symbol(conn, "tcs")[0].symbol == "TCS"
        assert resolve_symbol(conn, "nifty 50")[0].symbol == "NIFTY50"


async def test_real_market_server_returns_nifty_rows():
    """End to end: our client -> our MCP server (subprocess) -> Yahoo. Needs internet."""
    start = (date.today() - timedelta(days=30)).isoformat()
    async with market_session() as session:
        data = await call_tool(session, "get_daily_history", {"yahoo_symbol": "^NSEI", "start": start})
    assert data["count"] > 10
    assert {"date", "close", "adj_close"} <= set(data["rows"][0])
