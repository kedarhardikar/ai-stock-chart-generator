"""Unit tests for risk measures - hand-checkable numbers."""

import math
from datetime import date

import pandas as pd
import pytest

from dalalbot.analytics.risk import annual_volatility, beta, correlation, max_drawdown, sharpe_ratio


def series(prices, start="2026-01-01") -> pd.Series:
    return pd.Series(prices, index=pd.date_range(start, periods=len(prices), freq="D"), dtype=float)


def from_returns(returns, start_price=100.0) -> pd.Series:
    prices = [start_price]
    for r in returns:
        prices.append(prices[-1] * (1 + r))
    return series(prices)


def test_volatility_by_hand():
    # returns +1% then -1%: sample std = sqrt((0.01^2 + 0.01^2) / 1) = 0.014142
    # annualised: 0.014142 * sqrt(252) = 0.22450
    assert annual_volatility(from_returns([0.01, -0.01])) == pytest.approx(0.014142 * math.sqrt(252), rel=1e-4)


def test_volatility_of_steady_growth_is_zero():
    assert annual_volatility(from_returns([0.01] * 5)) == pytest.approx(0.0, abs=1e-12)


def test_max_drawdown_with_recovery():
    # 100 -> 120 (peak) -> 90 (trough: -25%) -> 100 -> 130 (back above 120: recovered)
    dd = max_drawdown(series([100, 120, 90, 100, 130]))
    assert dd["max_drawdown"] == pytest.approx(-0.25)
    assert dd["peak_date"] == date(2026, 1, 2)
    assert dd["trough_date"] == date(2026, 1, 3)
    assert dd["recovery_date"] == date(2026, 1, 5)


def test_max_drawdown_not_yet_recovered():
    assert max_drawdown(series([100, 120, 90]))["recovery_date"] is None


def test_max_drawdown_picks_the_worst_fall():
    # first fall 100 -> 95 (-5%), later fall 150 -> 90 (-40%)
    assert max_drawdown(series([100, 95, 150, 90]))["max_drawdown"] == pytest.approx(-0.40)


def test_no_drawdown_when_only_rising():
    assert max_drawdown(series([1, 2, 3]))["max_drawdown"] == 0.0


def test_sharpe_by_hand():
    p = from_returns([0.01, -0.01])  # mean daily return is 0
    assert sharpe_ratio(p) == pytest.approx(0.0, abs=1e-9)
    # with a 5% risk-free rate: (0 - 0.05) / 0.22450 = -0.2227
    assert sharpe_ratio(p, risk_free=0.05) == pytest.approx(-0.2227, abs=1e-3)


def test_beta_and_correlation_of_a_leveraged_copy():
    market_returns = [0.01, 0.02, -0.01, 0.03, -0.02]
    market = from_returns(market_returns)
    stock = from_returns([2 * r for r in market_returns])  # always moves exactly 2x the market
    assert beta(stock, market) == pytest.approx(2.0)
    both = pd.DataFrame({"stock": stock, "market": market})
    assert correlation(both).loc["stock", "market"] == pytest.approx(1.0)


def test_correlation_of_opposites_is_minus_one():
    up_down = [0.01, -0.02, 0.03, -0.01]
    a, b = from_returns(up_down), from_returns([-r for r in up_down])
    assert correlation(pd.DataFrame({"a": a, "b": b})).loc["a", "b"] == pytest.approx(-1.0)
