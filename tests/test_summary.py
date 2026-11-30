"""Unit tests for the high-level summaries the agent will use."""

import pandas as pd
import pytest

from dalalbot.analytics.summary import compare, stock_summary


def growing(n: int, start="2025-01-01", daily=0.001, start_price=100.0) -> pd.Series:
    idx = pd.bdate_range(start, periods=n)
    return pd.Series([start_price * (1 + daily) ** i for i in range(n)], index=idx)


def test_summary_has_all_numbers_rounded():
    out = stock_summary(growing(300))
    assert out["trading_days"] == 300
    assert out["total_return_pct"] == pytest.approx(round(((1.001**299) - 1) * 100, 2))
    assert out["max_drawdown_pct"] == 0.0 and out["recovered_on"] is None
    assert out["rsi_14"] == 100.0  # never fell
    assert out["above_200_day_average"] is True
    assert "beta_vs_benchmark" not in out


def test_summary_with_benchmark():
    market = growing(50)
    assert "beta_vs_benchmark" in stock_summary(growing(50, daily=0.002), benchmark=market)


def test_short_series_skips_long_window_indicators():
    out = stock_summary(growing(10))
    assert "rsi_14" not in out and "above_200_day_average" not in out


def wiggly(dates: pd.DatetimeIndex, scale: float = 1.0) -> pd.Series:
    """Prices that go up AND down (correlation needs movement), following a fixed pattern."""
    pattern = [0.01, -0.02, 0.015, -0.005, 0.02, -0.01]
    price, prices = 100.0, []
    for i in range(len(dates)):
        price *= 1 + scale * pattern[i % len(pattern)]
        prices.append(price)
    return pd.Series(prices, index=dates)


def test_compare_uses_only_the_common_date_range():
    dates = pd.bdate_range("2025-01-01", periods=100)
    old = wiggly(dates)
    new = wiggly(dates, scale=2)[60:]  # "listed later", and moves twice as much in the same direction
    out = compare(pd.DataFrame({"OLD": old, "NEW": new}))
    assert out["common_start"] == new.index[0].date()
    assert out["stocks"]["OLD"]["start_date"] == out["stocks"]["NEW"]["start_date"]
    assert out["correlation"]["OLD"]["NEW"] == pytest.approx(1.0, abs=0.01)  # same pattern of ups and downs


def test_compare_needs_overlap():
    a = growing(10, start="2020-01-01")
    b = growing(10, start="2024-01-01")
    with pytest.raises(ValueError, match="in common"):
        compare(pd.DataFrame({"A": a, "B": b}))
