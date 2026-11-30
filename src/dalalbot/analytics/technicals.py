"""Technical indicators for one stock over a period, ready to quote (the analyst's indicator tool).

    technical_snapshot(close, start=date(2025, 11, 27))
      -> {"as_of": ..., "close": ..., "rsi_14": ..., "macd": ..., "golden_crosses": [...], ...}

PRICE USED: `close` (split-adjusted, NOT dividend-adjusted), as broker charts and TradingView do,
so levels like "SMA 200 = 3,450" match the prices people see. Returns and risk use `adj_close`.

WARM-UP: a 200-day average needs 200 days BEFORE the first day you want it for. So the caller passes
the full history (or at least WARMUP_DAYS calendar days before `start`); the indicators are computed
on all of it, and only the values inside [start, end] are reported.
"""

from datetime import date

import numpy as np
import pandas as pd

from dalalbot.analytics.indicators import bollinger, crossovers, ema, macd, rsi, sma

MA_WINDOWS = (20, 50, 200)
WARMUP_DAYS = 450  # calendar days of history to load before `start` (> 200 trading days + EMA settling)


def _r(x, digits: int = 2):
    """Round, and turn NaN into None (shown as n/a): not enough history yet."""
    if x is None or pd.isna(x):
        return None
    return round(float(x), digits)


def _cross_list(events: pd.Series) -> list[dict]:
    return [{"date": d.date(), "direction": "up" if v > 0 else "down"} for d, v in events.items()]


def technical_snapshot(close: pd.Series, start: date | None = None, end: date | None = None) -> dict:
    """Latest indicator values (as of the last day in the period) + what happened during the period."""
    close = close.dropna()
    if end:
        close = close[close.index <= pd.Timestamp(end)]
    in_period = close.index >= pd.Timestamp(start) if start else np.ones(len(close), dtype=bool)
    period = close[in_period]
    if len(period) < 2:
        raise ValueError("fewer than 2 trading days in that period")

    last = period.index[-1]
    smas = {n: sma(close, n) for n in MA_WINDOWS}
    emas = {n: ema(close, n) for n in MA_WINDOWS}
    rsi14 = rsi(close)
    m = macd(close)
    bands = bollinger(close)
    price = float(close.loc[last])

    def pct_vs(line: pd.Series):
        value = line.loc[last]
        return None if pd.isna(value) else _r((price / value - 1) * 100)

    rsi_period = rsi14[in_period].dropna()
    hist = m["histogram"]
    macd_crosses = crossovers(m["macd"], m["signal"])
    ma_crosses = crossovers(smas[50], smas[200])
    within = lambda s: s[(s.index >= period.index[0]) & (s.index <= last)]  # noqa: E731
    upper, lower, middle = bands["upper"].loc[last], bands["lower"].loc[last], bands["middle"].loc[last]

    out = {
        "period_start": period.index[0].date(),
        "as_of": last.date(),
        "close": _r(price),
        **{f"sma_{n}": _r(smas[n].loc[last]) for n in MA_WINDOWS},
        **{f"ema_{n}": _r(emas[n].loc[last]) for n in MA_WINDOWS},
        "pct_above_sma_50": pct_vs(smas[50]),
        "pct_above_sma_200": pct_vs(smas[200]),
        "rsi_14": _r(rsi14.loc[last], 1),
        "rsi_14_min_in_period": _r(rsi_period.min(), 1) if len(rsi_period) else None,
        "rsi_14_max_in_period": _r(rsi_period.max(), 1) if len(rsi_period) else None,
        "rsi_14_avg_in_period": _r(rsi_period.mean(), 1) if len(rsi_period) else None,
        "days_rsi_above_70": int((rsi_period > 70).sum()),
        "days_rsi_below_30": int((rsi_period < 30).sum()),
        "macd": _r(m["macd"].loc[last]),
        "macd_signal": _r(m["signal"].loc[last]),
        "macd_histogram": _r(hist.loc[last]),
        "macd_above_signal": None if pd.isna(hist.loc[last]) else bool(hist.loc[last] > 0),
        "macd_signal_crosses_in_period": _cross_list(within(macd_crosses)),
        "bollinger_upper": _r(upper),
        "bollinger_middle": _r(middle),
        "bollinger_lower": _r(lower),
        # %B: where the price sits in the band, 0 = lower band, 1 = upper band (can go outside 0..1)
        "bollinger_percent_b": None if pd.isna(upper) or upper == lower else _r((price - lower) / (upper - lower)),
        "bollinger_bandwidth_pct": None if pd.isna(middle) else _r((upper - lower) / middle * 100),
        "sma_50_above_sma_200": None if pd.isna(smas[200].loc[last]) else bool(smas[50].loc[last] > smas[200].loc[last]),
        # golden cross = 50-day crosses above the 200-day ("up"); death cross = crosses below ("down")
        "sma_50_200_crosses_in_period": _cross_list(within(ma_crosses)),
    }
    return out


# ---------------------------------------------------------------- the compact comparison table

ROWS = [  # (label, key, how to show)
    ("as of", "as_of", "date"), ("close", "close", "num"),
    ("SMA 20 / 50 / 200", ("sma_20", "sma_50", "sma_200"), "trio"),
    ("EMA 20 / 50 / 200", ("ema_20", "ema_50", "ema_200"), "trio"),
    ("% above SMA 50 / 200", ("pct_above_sma_50", "pct_above_sma_200"), "pair_pct"),
    ("SMA 50 vs 200", "sma_50_above_sma_200", "golden"),
    ("golden/death crosses in period", "sma_50_200_crosses_in_period", "crosses_ma"),
    ("RSI 14", "rsi_14", "num"),
    ("RSI 14 min / avg / max in period", ("rsi_14_min_in_period", "rsi_14_avg_in_period", "rsi_14_max_in_period"), "trio"),
    ("days RSI >70 / <30", ("days_rsi_above_70", "days_rsi_below_30"), "pair"),
    ("MACD / signal / histogram", ("macd", "macd_signal", "macd_histogram"), "trio"),
    ("MACD vs signal", "macd_above_signal", "bullish"),
    ("MACD signal crosses in period", "macd_signal_crosses_in_period", "crosses_macd"),
    ("Bollinger lower / middle / upper", ("bollinger_lower", "bollinger_middle", "bollinger_upper"), "trio"),
    ("Bollinger %B / bandwidth %", ("bollinger_percent_b", "bollinger_bandwidth_pct"), "pair"),
]  # fmt: skip


def _num(x) -> str:
    if x is None:
        return "n/a"
    if isinstance(x, float):
        return f"{x:,.2f}"
    return str(x)


def _cell(snapshot: dict, key, how: str) -> str:
    if how == "date":
        return str(snapshot[key])
    if how == "num":
        return _num(snapshot[key])
    if how in ("trio", "pair"):
        return " / ".join(_num(snapshot[k]) for k in key)
    if how == "pair_pct":
        return " / ".join(f"{snapshot[k]:+.2f}%" if snapshot[k] is not None else "n/a" for k in key)
    value = snapshot[key]
    if how == "golden":
        return "n/a" if value is None else ("50 above 200" if value else "50 below 200")
    if how == "bullish":
        return "n/a" if value is None else ("above (bullish)" if value else "below (bearish)")
    if how in ("crosses_ma", "crosses_macd"):
        if not value:
            return "none"
        last = value[-1]
        up = last["direction"] == "up"
        word = ("golden" if up else "death") if how == "crosses_ma" else ("up" if up else "down")
        return f"{len(value)} (last: {word} {last['date']})"
    raise ValueError(how)


def technical_table(snapshots: dict[str, dict]) -> list[tuple]:
    """Rows of (metric, value per stock): one column per stock, easy to compare side by side."""
    return [(label, *(_cell(s, key, how) for s in snapshots.values())) for label, key, how in ROWS]
