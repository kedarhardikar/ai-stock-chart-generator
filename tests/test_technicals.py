"""Unit tests for crossovers and the technical-indicator snapshot/table (synthetic prices, no database)."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from dalalbot.analytics.indicators import crossovers
from dalalbot.analytics.technicals import technical_snapshot, technical_table


def series(values, start="2026-01-01") -> pd.Series:
    return pd.Series(values, index=pd.date_range(start, periods=len(values), freq="D"), dtype=float)


def walk(n: int = 600, seed: int = 1) -> pd.Series:
    rng = np.random.default_rng(seed)
    return pd.Series(1000 * np.exp(np.cumsum(rng.normal(0, 0.015, n))), index=pd.bdate_range("2024-01-01", periods=n))


def test_crossovers_finds_up_and_down_crossings():
    fast = series([1, 2, 3, 2, 1, 2])
    slow = series([2, 2, 2, 2, 2, 1.5])
    events = crossovers(fast, slow)
    # above slow: no, no, YES, no (2 is not above 2), no, YES
    assert events.to_dict() == {fast.index[2]: 1, fast.index[3]: -1, fast.index[5]: 1}


def test_crossovers_ignores_days_where_a_line_is_missing():
    fast = series([np.nan, np.nan, 3, 1])
    slow = series([2, 2, 2, 2])
    assert crossovers(fast, slow).to_dict() == {fast.index[3]: -1}  # nothing on the first real day


def test_snapshot_values_and_period():
    close = walk()
    snap = technical_snapshot(close, start=date(2025, 6, 2))
    assert snap["as_of"] == close.index[-1].date()
    assert snap["period_start"] == date(2025, 6, 2)
    assert snap["close"] == pytest.approx(round(close.iloc[-1], 2))
    assert snap["sma_20"] == pytest.approx(round(close.iloc[-20:].mean(), 2))
    assert 0 <= snap["rsi_14"] <= 100
    assert snap["rsi_14_min_in_period"] <= snap["rsi_14_avg_in_period"] <= snap["rsi_14_max_in_period"]
    assert snap["macd_histogram"] == pytest.approx(snap["macd"] - snap["macd_signal"], abs=0.02)
    assert snap["bollinger_lower"] < snap["bollinger_middle"] < snap["bollinger_upper"]
    assert snap["bollinger_middle"] == snap["sma_20"]
    for cross in snap["macd_signal_crosses_in_period"]:  # only crossings inside the period are counted
        assert cross["date"] >= date(2025, 6, 2) and cross["direction"] in ("up", "down")


def test_snapshot_respects_end_date():
    close = walk()
    snap = technical_snapshot(close, start=date(2025, 1, 1), end=date(2025, 3, 31))
    assert snap["as_of"] <= date(2025, 3, 31)


def test_short_history_gives_none_not_errors():
    snap = technical_snapshot(walk(60))  # too short for a 200-day average
    assert snap["sma_200"] is None and snap["sma_50_above_sma_200"] is None
    assert snap["sma_20"] is not None


def test_snapshot_needs_two_days():
    with pytest.raises(ValueError, match="fewer than 2"):
        technical_snapshot(walk(), start=date(2030, 1, 1))


def test_table_has_one_column_per_stock():
    snaps = {"A": technical_snapshot(walk(seed=1)), "B": technical_snapshot(walk(60, seed=2))}
    rows = technical_table(snaps)
    assert all(len(r) == 3 for r in rows)
    by_label = {r[0]: r[1:] for r in rows}
    assert by_label["SMA 20 / 50 / 200"][1].endswith("n/a")  # B is too short for SMA 200
    assert by_label["SMA 50 vs 200"][0] in ("50 above 200", "50 below 200")
    assert by_label["MACD vs signal"][0] in ("above (bullish)", "below (bearish)")
    assert "(last:" in by_label["MACD signal crosses in period"][0]
