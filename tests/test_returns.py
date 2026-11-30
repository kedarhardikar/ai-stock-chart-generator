"""Unit tests for returns - every expected number can be worked out by hand."""

import pandas as pd
import pytest

from dalalbot.analytics.returns import cagr, daily_returns, total_return


def series(prices, start="2026-01-01", freq="D") -> pd.Series:
    return pd.Series(prices, index=pd.date_range(start, periods=len(prices), freq=freq), dtype=float)


def test_daily_returns():
    # 100 -> 110 is +10%, 110 -> 99 is -10%
    assert daily_returns(series([100, 110, 99])).round(10).tolist() == [0.1, -0.1]


def test_total_return():
    # 100 -> 99 overall is -1%, even though it went +10% then -10%
    assert total_return(series([100, 110, 99])) == pytest.approx(-0.01)


def test_cagr_two_years():
    # 100 -> 121 over 2 years is 10% a year (1.1 * 1.1 = 1.21).
    # 2020-01-01 to 2022-01-01 is 731 days (2020 was a leap year), slightly more than 2 * 365.25,
    # so CAGR comes out a hair under 10%.
    p = pd.Series([100.0, 121.0], index=pd.to_datetime(["2020-01-01", "2022-01-01"]))
    assert cagr(p) == pytest.approx(0.09993, abs=1e-4)


def test_cagr_negative():
    p = pd.Series([100.0, 81.0], index=pd.to_datetime(["2020-01-01", "2022-01-01"]))
    assert cagr(p) == pytest.approx(-0.0999, abs=1e-3)  # 0.9 * 0.9 = 0.81


def test_missing_values_are_ignored():
    assert total_return(series([100, None, 120])) == pytest.approx(0.2)


@pytest.mark.parametrize("bad", [[], [100], [100, -5]])
def test_bad_input_gives_clear_error(bad):
    with pytest.raises(ValueError):
        total_return(series(bad))
