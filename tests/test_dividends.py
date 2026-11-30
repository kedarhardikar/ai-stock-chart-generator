"""Unit tests for finding ex-dividend days from close vs adjusted close."""

from datetime import date

import pandas as pd

from dalalbot.analytics.prices import dividend_dates


def prices(ratios: list[float]) -> tuple[pd.Series, pd.Series]:
    """A flat close of 100 and an adjusted close of 100 * ratio for each day."""
    idx = pd.bdate_range("2025-01-01", periods=len(ratios))
    close = pd.Series(100.0, index=idx)
    return close * pd.Series(ratios, index=idx), close


def test_each_step_up_is_one_dividend():
    # adjusted/close steps up on day 3 (+1%) and day 5 (+0.5%): two ex-dividend days
    adj, close = prices([0.985, 0.985, 0.995, 0.995, 1.0, 1.0])
    assert dividend_dates(adj, close) == [date(2025, 1, 3), date(2025, 1, 7)]


def test_no_dividends_when_adjusted_equals_close():
    adj, close = prices([1.0] * 10)
    assert dividend_dates(adj, close) == []


def test_tiny_float_noise_is_ignored():
    adj, close = prices([1.0, 1.0 + 1e-7, 1.0 - 1e-7, 1.0])
    assert dividend_dates(adj, close) == []


def test_missing_days_are_skipped():
    adj, close = prices([0.99, float("nan"), 1.0])
    assert dividend_dates(adj, close) == [date(2025, 1, 3)]
