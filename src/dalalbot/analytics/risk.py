"""Risk: how bumpy the ride was.

Definitions:
    annual volatility = std(daily returns, sample) * sqrt(252)       252 = trading days per year
    max drawdown      = the worst fall from a previous peak, e.g. -0.35 = fell 35% from its high
    Sharpe ratio      = (annualised mean daily return - risk-free rate) / annual volatility
                        "return per unit of risk"; risk_free is a yearly rate, default 0
    beta              = cov(stock returns, market returns) / var(market returns)
                        1.2 = tends to move 1.2% when the market moves 1%
    correlation       = Pearson correlation of daily returns (-1 .. 1)
"""

import math

import pandas as pd

from dalalbot.analytics.returns import clean, daily_returns

TRADING_DAYS = 252


def annual_volatility(prices: pd.Series) -> float:
    r = daily_returns(prices)
    if len(r) < 2:
        raise ValueError("volatility needs at least 3 prices")
    return float(r.std(ddof=1) * math.sqrt(TRADING_DAYS))


def max_drawdown(prices: pd.Series) -> dict:
    """Worst peak-to-trough fall, with the dates, and when (if ever) the old peak was regained."""
    p = clean(prices)
    running_peak = p.cummax()
    drawdowns = p / running_peak - 1
    trough_date = drawdowns.idxmin()
    depth = float(drawdowns.loc[trough_date])
    if depth == 0:
        return {"max_drawdown": 0.0, "peak_date": None, "trough_date": None, "recovery_date": None}
    peak_price = running_peak.loc[trough_date]
    peak_date = p.loc[:trough_date][p.loc[:trough_date] == peak_price].index[-1]
    after = p.loc[trough_date:]
    recovered = after[after >= peak_price]
    return {
        "max_drawdown": depth,
        "peak_date": peak_date.date(),
        "trough_date": trough_date.date(),
        "recovery_date": recovered.index[0].date() if len(recovered) else None,
    }


def sharpe_ratio(prices: pd.Series, risk_free: float = 0.0) -> float:
    r = daily_returns(prices)
    vol = annual_volatility(prices)
    if vol == 0:
        raise ValueError("Sharpe ratio is undefined when prices never move")
    return float((r.mean() * TRADING_DAYS - risk_free) / vol)


def _aligned_returns(a: pd.Series, b: pd.Series) -> pd.DataFrame:
    both = pd.concat([daily_returns(a), daily_returns(b)], axis=1, join="inner").dropna()
    if len(both) < 3:
        raise ValueError("need at least 3 overlapping days of returns")
    return both


def beta(stock: pd.Series, market: pd.Series) -> float:
    both = _aligned_returns(stock, market)
    market_var = both.iloc[:, 1].var(ddof=1)
    if market_var == 0:
        raise ValueError("beta is undefined when the market never moves")
    return float(both.iloc[:, 0].cov(both.iloc[:, 1]) / market_var)


def correlation(prices: pd.DataFrame) -> pd.DataFrame:
    """Correlation matrix of daily returns for every pair of columns."""
    returns = prices.sort_index().pct_change(fill_method=None).dropna(how="all")
    return returns.corr()
