"""Load end-of-day prices into Postgres: `ensure_data("TCS")`.

What it decides, step by step:
  1. Unknown symbol?              -> UnknownSymbolError (the agent should resolve the name first)
  2. Checked in the last 6 hours? -> do nothing ("up_to_date"); spares Yahoo and time
  3. Nothing stored yet?          -> fetch the FULL history                     ("full")
  4. Some stored?                 -> fetch from a week before the last stored day ("new_days")
       ...and if Yahoo's adjusted close for those overlap days changed, a split/bonus/dividend
       happened, which re-scales ALL older adjusted prices -> refetch everything ("readjusted")

The price rows go straight from the MCP server into Postgres. The LLM only ever sees
IngestResult.summary(), a single line, which keeps the free LLM quota safe.

Command line:   uv run python -m dalalbot.data.ingest TCS INFY [--force]
"""

import argparse
import asyncio
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

import psycopg
from mcp import ClientSession

from dalalbot.db import connect
from dalalbot.mcp_clients import call_tool, market_session

RECHECK_AFTER = timedelta(hours=6)
OVERLAP_DAYS = 7  # calendar days re-fetched before the last stored day, to spot re-adjustments
ADJ_TOLERANCE = 1e-4  # 0.01% relative difference counts as "adjusted close changed"


class UnknownSymbolError(ValueError):
    pass


@dataclass
class IngestResult:
    symbol: str
    status: str  # full / new_days / readjusted / up_to_date
    rows_written: int
    rows_total: int
    first_date: date | None
    last_date: date | None

    def summary(self) -> str:
        """The one line an agent gets to see."""
        if self.rows_total == 0:
            return f"{self.symbol}: no price data available"
        return (
            f"{self.symbol}: {self.rows_total} trading days stored "
            f"({self.first_date} to {self.last_date}); this run: {self.status}, {self.rows_written} rows written"
        )


# ---------------------------------------------------------------- pure helpers (unit-tested)


def needs_check(last_checked_at: datetime | None, now: datetime) -> bool:
    return last_checked_at is None or now - last_checked_at >= RECHECK_AFTER


def adjustments_changed(stored: dict[date, float], fresh_rows: list[dict]) -> bool:
    """True if any overlapping day's adjusted close differs from what we stored."""
    for row in fresh_rows:
        day = date.fromisoformat(row["date"])
        old = stored.get(day)
        if old is not None and abs(row["adj_close"] - old) > ADJ_TOLERANCE * old:
            return True
    return False


# ---------------------------------------------------------------- database helpers


def _stats(conn: psycopg.Connection, symbol: str) -> tuple[int, date | None, date | None]:
    return conn.execute(
        "SELECT count(*), min(trade_date), max(trade_date) FROM raw.daily_prices WHERE symbol = %s", (symbol,)
    ).fetchone()


def _write_rows(conn: psycopg.Connection, symbol: str, rows: list[dict]) -> int:
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO raw.daily_prices (symbol, trade_date, open, high, low, close, adj_close, volume)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (symbol, trade_date) DO UPDATE SET
                open = EXCLUDED.open, high = EXCLUDED.high, low = EXCLUDED.low,
                close = EXCLUDED.close, adj_close = EXCLUDED.adj_close, volume = EXCLUDED.volume,
                fetched_at = now()
            """,
            [
                (symbol, r["date"], r["open"], r["high"], r["low"], r["close"], r["adj_close"], r["volume"])
                for r in rows
            ],
        )
    return len(rows)


def _log_check(conn: psycopg.Connection, symbol: str, status: str, rows_total: int, now: datetime) -> None:
    conn.execute(
        """
        INSERT INTO raw.fetch_log (symbol, last_checked_at, last_status, rows_total) VALUES (%s, %s, %s, %s)
        ON CONFLICT (symbol) DO UPDATE SET
            last_checked_at = EXCLUDED.last_checked_at, last_status = EXCLUDED.last_status,
            rows_total = EXCLUDED.rows_total
        """,
        (symbol, now, status, rows_total),
    )


# ---------------------------------------------------------------- the main function


async def _fetch(session: ClientSession, yahoo_symbol: str, start: date | None) -> list[dict]:
    args = {"yahoo_symbol": yahoo_symbol, "start": start.isoformat() if start else None}
    return (await call_tool(session, "get_daily_history", args))["rows"]


async def ensure_data(
    symbol: str, *, session: ClientSession | None = None, force: bool = False, now: datetime | None = None
) -> IngestResult:
    """Make sure `symbol` (an NSE symbol like "TCS") has up-to-date prices in Postgres."""
    if session is None:  # no shared session given: open one just for this call
        async with market_session() as own_session:
            return await ensure_data(symbol, session=own_session, force=force, now=now)

    symbol = symbol.strip().upper()
    now = now or datetime.now(timezone.utc)

    with connect("app") as conn:
        found = conn.execute("SELECT yahoo_symbol FROM raw.symbols WHERE symbol = %s", (symbol,)).fetchone()
        if found is None:
            raise UnknownSymbolError(f"'{symbol}' is not in the symbol master. Resolve the company name first.")
        yahoo_symbol = found[0]
        checked = conn.execute("SELECT last_checked_at FROM raw.fetch_log WHERE symbol = %s", (symbol,)).fetchone()
        total, first, last = _stats(conn, symbol)

    if not force and total > 0 and not needs_check(checked[0] if checked else None, now):
        return IngestResult(symbol, "up_to_date", 0, total, first, last)

    if last is None:
        status, rows = "full", await _fetch(session, yahoo_symbol, None)
    else:
        start = last - timedelta(days=OVERLAP_DAYS)
        rows = await _fetch(session, yahoo_symbol, start)
        with connect("app") as conn:
            stored = dict(
                conn.execute(
                    "SELECT trade_date, adj_close FROM raw.daily_prices WHERE symbol = %s AND trade_date >= %s",
                    (symbol, start),
                ).fetchall()
            )
        if adjustments_changed(stored, rows):
            status, rows = "readjusted", await _fetch(session, yahoo_symbol, None)
        else:
            status = "new_days"

    with connect("app") as conn:  # one transaction: all rows + the log, or nothing
        written = _write_rows(conn, symbol, rows)
        total, first, last = _stats(conn, symbol)
        _log_check(conn, symbol, status, total, now)
    return IngestResult(symbol, status, written, total, first, last)


# ---------------------------------------------------------------- command line


async def _main(symbols: list[str], force: bool) -> None:
    async with market_session() as session:
        for sym in symbols:
            try:
                print((await ensure_data(sym, session=session, force=force)).summary())
            except UnknownSymbolError as e:
                print(f"SKIPPED {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Load end-of-day prices into Postgres")
    parser.add_argument("symbols", nargs="+", help="NSE symbols, e.g. TCS INFY NIFTY50")
    parser.add_argument("--force", action="store_true", help="check Yahoo even if checked recently")
    args = parser.parse_args()
    asyncio.run(_main(args.symbols, args.force))
