"""Returns: how much a stock went up or down.

Definitions (written out so they can be checked by hand):
    daily return   r_t   = p_t / p_(t-1) - 1
    total return         = p_last / p_first - 1
    CAGR                 = (p_last / p_first) ^ (365.25 / calendar_days) - 1
                           ("compound annual growth rate": the steady yearly return that would
                            turn p_first into p_last over the same time)
"""

import pandas as pd


def clean(prices: pd.Series, minimum: int = 2) -> pd.Series:
    """Drop missing values, sort by date, and insist on enough data points."""
    p = prices.dropna().sort_index()
    if len(p) < minimum:
        raise ValueError(f"need at least {minimum} prices, got {len(p)}")
    if (p <= 0).any():
        raise ValueError("prices must be positive")
    return p


def daily_returns(prices: pd.Series) -> pd.Series:
    return clean(prices).pct_change().dropna()


def total_return(prices: pd.Series) -> float:
    p = clean(prices)
    return float(p.iloc[-1] / p.iloc[0] - 1)


def cagr(prices: pd.Series) -> float:
    p = clean(prices)
    days = (p.index[-1] - p.index[0]).days
    if days <= 0:
        raise ValueError("CAGR needs prices on at least two different dates")
    return float((p.iloc[-1] / p.iloc[0]) ** (365.25 / days) - 1)
