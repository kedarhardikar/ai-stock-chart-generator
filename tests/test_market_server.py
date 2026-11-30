"""Unit tests for the market MCP server's data cleaning - no network."""

from datetime import datetime

import pandas as pd

from dalalbot.market_server import IST, frame_to_rows


def make_frame(rows: dict[str, dict]) -> pd.DataFrame:
    """Build a table shaped like yfinance's history() output."""
    index = pd.DatetimeIndex([pd.Timestamp(d, tz=IST) for d in rows], name="Date")
    return pd.DataFrame(list(rows.values()), index=index)


def candle(close=100.0, adj=99.0, volume=1000):
    return {"Open": 98.0, "High": 101.0, "Low": 97.0, "Close": close, "Adj Close": adj, "Volume": volume}


def test_rows_have_raw_and_adjusted_close():
    df = make_frame({"2026-11-18": candle()})
    rows = frame_to_rows(df, now=datetime(2026, 11, 20, 12, 0, tzinfo=IST))
    assert rows == [
        {"date": "2026-11-18", "open": 98.0, "high": 101.0, "low": 97.0, "close": 100.0, "adj_close": 99.0, "volume": 1000}
    ]


def test_today_is_skipped_while_market_day_is_not_final():
    df = make_frame({"2026-11-19": candle(), "2026-11-20": candle()})
    during_market = frame_to_rows(df, now=datetime(2026, 11, 20, 14, 0, tzinfo=IST))
    after_close = frame_to_rows(df, now=datetime(2026, 11, 20, 17, 0, tzinfo=IST))
    assert [r["date"] for r in during_market] == ["2026-11-19"]
    assert [r["date"] for r in after_close] == ["2026-11-19", "2026-11-20"]


def test_rows_without_a_usable_close_are_dropped():
    df = make_frame({"2026-11-17": candle(close=float("nan")), "2026-11-18": candle(close=0.0), "2026-11-19": candle()})
    rows = frame_to_rows(df, now=datetime(2026, 11, 20, 17, 0, tzinfo=IST))
    assert [r["date"] for r in rows] == ["2026-11-19"]


def test_missing_volume_becomes_none():
    df = make_frame({"2026-11-19": candle(volume=float("nan"))})
    assert frame_to_rows(df, now=datetime(2026, 11, 20, 17, 0, tzinfo=IST))[0]["volume"] is None
