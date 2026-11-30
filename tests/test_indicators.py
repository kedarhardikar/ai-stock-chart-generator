"""Unit tests for technical indicators - hand-worked numbers and the classic Wilder RSI example."""

import math

import pandas as pd
import pytest

from dalalbot.analytics.indicators import bollinger, ema, macd, rsi, sma


def s(values) -> pd.Series:
    return pd.Series(values, dtype=float)


def test_sma():
    out = sma(s([1, 2, 3, 4, 5]), 3)
    assert math.isnan(out[0]) and math.isnan(out[1])
    assert out[2:].tolist() == [2.0, 3.0, 4.0]  # (1+2+3)/3, (2+3+4)/3, (3+4+5)/3


def test_ema_by_hand():
    # span 3 -> alpha = 2 / (3 + 1) = 0.5; starts at the first price
    # 2 ; 0.5*4 + 0.5*2 = 3 ; 0.5*6 + 0.5*3 = 4.5
    assert ema(s([2, 4, 6]), 3).iloc[-1] == pytest.approx(4.5)


# The classic RSI example from Wilder-style tutorials (closing prices of one stock).
WILDER_CLOSES = [44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08,
                 45.89, 46.03, 45.61, 46.28, 46.28, 46.00, 46.03, 46.41, 46.22]  # fmt: skip


def test_rsi_first_value_by_hand():
    # The first 14 changes add up to gains 3.34 and losses 1.40, so
    # RSI = 100 * 3.34 / (3.34 + 1.40) = 70.46
    out = rsi(s(WILDER_CLOSES))
    assert out[:14].isna().all()  # not enough history yet
    assert out[14] == pytest.approx(100 * 3.34 / 4.74, abs=1e-6)


def test_rsi_second_value_uses_wilder_smoothing():
    # next change is -0.28: avg_gain = (3.34/14 * 13 + 0) / 14, avg_loss = (1.40/14 * 13 + 0.28) / 14
    g, l = (3.34 / 14 * 13) / 14, (1.40 / 14 * 13 + 0.28) / 14
    assert rsi(s(WILDER_CLOSES))[15] == pytest.approx(100 * g / (g + l), abs=1e-6)  # 66.25


def test_rsi_extremes():
    assert rsi(s(range(1, 30))).iloc[-1] == 100.0  # only ever went up
    assert rsi(s(range(30, 1, -1))).iloc[-1] == 0.0  # only ever went down
    assert rsi(s([10.0] * 20)).iloc[-1] == 50.0  # never moved: neutral


def test_bollinger_by_hand():
    # prices 1..20: mean 10.5, population std = sqrt((20^2 - 1) / 12) = 5.766
    bands = bollinger(s(range(1, 21)), window=20, k=2).iloc[-1]
    std = math.sqrt((20**2 - 1) / 12)
    assert bands["middle"] == pytest.approx(10.5)
    assert bands["upper"] == pytest.approx(10.5 + 2 * std)
    assert bands["lower"] == pytest.approx(10.5 - 2 * std)


def test_macd_is_zero_for_flat_prices():
    out = macd(s([50.0] * 40)).iloc[-1]
    assert out["macd"] == pytest.approx(0) and out["signal"] == pytest.approx(0)


def test_macd_positive_in_uptrend():
    out = macd(s([100 + i for i in range(60)]))
    assert out["macd"][:25].isna().all()  # hidden until the 26-day EMA has enough data
    assert out["macd"].iloc[-1] > 0  # fast average above slow one when prices keep rising
