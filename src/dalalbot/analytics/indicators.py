"""Technical indicators. Each returns a Series (or a table) the same length as the input;
the first few values are NaN until there is enough history.

    SMA(n)        simple moving average: mean of the last n prices
    EMA(n)        exponential moving average: recent prices weigh more (alpha = 2 / (n + 1))
    RSI(n=14)     relative strength index (Wilder's smoothing), 0..100
                  > 70 often read as "overbought", < 30 as "oversold"
    MACD(12,26,9) EMA12 - EMA26, its 9-day EMA "signal" line, and their difference "histogram"
    Bollinger(20, 2)  SMA20 +/- 2 standard deviations (population std, as in most charting tools)
    crossovers    the days one line crosses another (golden / death cross, MACD signal crosses)
"""

import numpy as np
import pandas as pd


def sma(prices: pd.Series, window: int) -> pd.Series:
    return prices.rolling(window, min_periods=window).mean()


def ema(prices: pd.Series, window: int) -> pd.Series:
    return prices.ewm(span=window, adjust=False, min_periods=window).mean()


def _rsi_value(avg_gain: float, avg_loss: float) -> float:
    # RSI = 100 * gain / (gain + loss): the same as 100 - 100/(1+RS), but safe when loss is 0.
    # A completely flat stretch (no gains, no losses) is neutral: 50.
    total = avg_gain + avg_loss
    return 50.0 if total == 0 else 100.0 * avg_gain / total


def rsi(prices: pd.Series, window: int = 14) -> pd.Series:
    """Wilder's RSI exactly as charting tools compute it:
    1. the first average gain/loss = simple mean of the first `window` changes
    2. after that: avg = (previous avg * (window - 1) + today's value) / window
    """
    change = prices.diff().to_numpy()
    gains = np.where(change > 0, change, 0.0)
    losses = np.where(change < 0, -change, 0.0)
    out = np.full(len(prices), np.nan)
    if len(prices) > window:
        avg_gain = gains[1 : window + 1].mean()  # gains[0] is NaN-derived (no previous price)
        avg_loss = losses[1 : window + 1].mean()
        out[window] = _rsi_value(avg_gain, avg_loss)
        for i in range(window + 1, len(prices)):
            avg_gain = (avg_gain * (window - 1) + gains[i]) / window
            avg_loss = (avg_loss * (window - 1) + losses[i]) / window
            out[i] = _rsi_value(avg_gain, avg_loss)
    return pd.Series(out, index=prices.index)


def macd(prices: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    line = prices.ewm(span=fast, adjust=False).mean() - prices.ewm(span=slow, adjust=False).mean()
    signal_line = line.ewm(span=signal, adjust=False).mean()
    out = pd.DataFrame({"macd": line, "signal": signal_line, "histogram": line - signal_line})
    out.iloc[: slow - 1] = float("nan")  # not meaningful until the slow EMA has enough data
    return out


def bollinger(prices: pd.Series, window: int = 20, k: float = 2.0) -> pd.DataFrame:
    middle = sma(prices, window)
    std = prices.rolling(window, min_periods=window).std(ddof=0)
    return pd.DataFrame({"middle": middle, "upper": middle + k * std, "lower": middle - k * std})


def crossovers(fast: pd.Series, slow: pd.Series) -> pd.Series:
    """Days where `fast` crosses `slow`: +1 = crossed above (bullish), -1 = crossed below (bearish).
    e.g. crossovers(sma(p, 50), sma(p, 200)) gives golden crosses (+1) and death crosses (-1).
    Only days where both lines exist count; returns just the crossing days."""
    both = pd.concat([fast, slow], axis=1).dropna()
    above = (both.iloc[:, 0] > both.iloc[:, 1]).astype(int)
    change = above.diff().dropna()
    return change[change != 0].astype(int)
