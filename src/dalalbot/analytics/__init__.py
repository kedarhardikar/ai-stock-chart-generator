"""Stock maths. The LLM never calculates; it calls these tested functions instead.

    prices.py      load adjusted-close prices from the database into a pandas table
    returns.py     daily returns, total return, CAGR
    risk.py        volatility, max drawdown, Sharpe ratio, beta, correlation
    indicators.py  SMA, EMA, RSI, MACD, Bollinger Bands
    summary.py     one call that gives the agent everything about a stock / a comparison

Every function takes a pandas Series of prices indexed by date (oldest first) and returns plain
numbers or dicts, which are easy to hand to an agent.
"""
