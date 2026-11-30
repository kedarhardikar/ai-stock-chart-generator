"""High-level answers the analyst agent will call (M4): numbers ready to quote, all rounded.

    stock_summary(prices["TCS"], benchmark=prices["NIFTY50"])
    compare(prices)   # DataFrame with one column per stock
"""

import pandas as pd

from dalalbot.analytics.indicators import rsi, sma
from dalalbot.analytics.returns import cagr, clean, total_return
from dalalbot.analytics.risk import annual_volatility, beta, correlation, max_drawdown, sharpe_ratio


def _pct(x: float) -> float:
    return round(x * 100, 2)


def stock_summary(prices: pd.Series, benchmark: pd.Series | None = None, risk_free: float = 0.0) -> dict:
    """Everything about one stock over the period given. Percentages are in %, e.g. 12.34."""
    p = clean(prices, minimum=3)
    dd = max_drawdown(p)
    out = {
        "start_date": p.index[0].date(),
        "end_date": p.index[-1].date(),
        "start_price": round(float(p.iloc[0]), 2),
        "end_price": round(float(p.iloc[-1]), 2),
        "total_return_pct": _pct(total_return(p)),
        "cagr_pct": _pct(cagr(p)),
        "annual_volatility_pct": _pct(annual_volatility(p)),
        "sharpe_ratio": round(sharpe_ratio(p, risk_free), 2),
        "max_drawdown_pct": _pct(dd["max_drawdown"]),
        "max_drawdown_peak": dd["peak_date"],
        "max_drawdown_trough": dd["trough_date"],
        "recovered_on": dd["recovery_date"],
        "trading_days": len(p),
    }
    if len(p) >= 15:
        out["rsi_14"] = round(float(rsi(p).iloc[-1]), 1)
    if len(p) >= 200:
        out["above_200_day_average"] = bool(p.iloc[-1] > sma(p, 200).iloc[-1])
    if benchmark is not None:
        out["beta_vs_benchmark"] = round(beta(p, benchmark), 2)
    return out


def compare(prices: pd.DataFrame, risk_free: float = 0.0) -> dict:
    """Side-by-side summary of several stocks over their COMMON date range (fair comparison)."""
    common = prices.dropna()
    if len(common) < 3:
        raise ValueError("these stocks have fewer than 3 trading days in common")
    return {
        "common_start": common.index[0].date(),
        "common_end": common.index[-1].date(),
        "stocks": {col: stock_summary(common[col], risk_free=risk_free) for col in common.columns},
        "correlation": correlation(common).round(2).to_dict(),
    }
