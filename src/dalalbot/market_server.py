"""dalalbot's own market-data MCP server (built with FastMCP).

Why our own: existing Indian-market MCP servers cap history at 250-1,000 rows (they are built to
hand data to an LLM) and drop either raw or adjusted close. We need full history with both, sent
to our *code* (which stores it in Postgres), never to the LLM.

It talks over stdio: the client starts it as a subprocess
(`python -m dalalbot.market_server`) and they exchange JSON messages through stdin/stdout.
Try it by hand with the MCP Inspector:   npx @modelcontextprotocol/inspector uv run python -m dalalbot.market_server
"""

import math
from datetime import datetime, time
from zoneinfo import ZoneInfo

import pandas as pd
import yfinance as yf
from mcp.server.fastmcp import FastMCP

IST = ZoneInfo("Asia/Kolkata")
# NSE closes at 15:30 IST. Before 16:00 today's candle is still changing, so we leave it out.
DAY_FINAL_AFTER = time(16, 0)

mcp = FastMCP("dalalbot-market", log_level="WARNING")  # only show problems, not every request


def frame_to_rows(df: pd.DataFrame, now: datetime | None = None) -> list[dict]:
    """Turn a yfinance history table into plain rows. Pure function, easy to test.

    - skips rows without a usable close (Yahoo sometimes sends empty days)
    - skips today's row until the trading day is final
    """
    now = (now or datetime.now(IST)).astimezone(IST)
    rows = []
    for ts, r in df.iterrows():
        day = ts.date()
        if day == now.date() and now.time() < DAY_FINAL_AFTER:
            continue
        close, adj = r.get("Close"), r.get("Adj Close")
        if not _usable(close) or not _usable(adj):
            continue
        rows.append(
            {
                "date": day.isoformat(),
                "open": _num(r.get("Open")),
                "high": _num(r.get("High")),
                "low": _num(r.get("Low")),
                "close": float(close),
                "adj_close": float(adj),
                "volume": int(r["Volume"]) if _usable(r.get("Volume"), allow_zero=True) else None,
            }
        )
    return rows


def _usable(value, allow_zero: bool = False) -> bool:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return False
    return value >= 0 if allow_zero else value > 0


def _num(value) -> float | None:
    return float(value) if _usable(value, allow_zero=True) else None


@mcp.tool()
def get_daily_history(yahoo_symbol: str, start: str | None = None) -> dict:
    """End-of-day price history for one stock or index, with raw AND adjusted close.

    Args:
        yahoo_symbol: Yahoo ticker, e.g. "TCS.NS" for an NSE stock or "^NSEI" for NIFTY 50.
        start: first date to include, "YYYY-MM-DD". Leave empty for the full history.
    """
    ticker = yf.Ticker(yahoo_symbol)
    if start:
        df = ticker.history(start=start, auto_adjust=False, actions=False)
    else:
        df = ticker.history(period="max", auto_adjust=False, actions=False)
    rows = frame_to_rows(df)
    return {"yahoo_symbol": yahoo_symbol, "start": start, "count": len(rows), "rows": rows, "source": "yfinance"}


@mcp.tool()
def get_quote(yahoo_symbol: str) -> dict:
    """Latest price for one stock or index (Yahoo data, may be delayed by ~15 minutes), with
    the previous close and today's change.

    Args:
        yahoo_symbol: Yahoo ticker, e.g. "TCS.NS" or "^NSEI".
    """
    info = yf.Ticker(yahoo_symbol).fast_info
    last, prev = info.last_price, info.previous_close
    if not _usable(last):
        raise ValueError(f"no live price available for {yahoo_symbol}")
    change = (last - prev) if _usable(prev) else None
    return {
        "yahoo_symbol": yahoo_symbol,
        "last_price": round(float(last), 2),
        "previous_close": round(float(prev), 2) if _usable(prev) else None,
        "change_pct": round(change / prev * 100, 2) if change is not None else None,
        "fetched_at_ist": datetime.now(IST).strftime("%Y-%m-%d %H:%M"),
        "note": "Yahoo Finance data, may be delayed by about 15 minutes",
    }


if __name__ == "__main__":
    mcp.run()  # stdio transport by default
