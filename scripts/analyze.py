"""Analyse stocks from the terminal: no AI yet, just the tested maths on real data.

    uv run python scripts/analyze.py TCS INFY                  # last 3 years (default)
    uv run python scripts/analyze.py RELIANCE --years 5
    uv run python scripts/analyze.py HDFCBANK ICICIBANK SBIN --since 2020-01-01
    uv run python scripts/analyze.py "infosys" wipro           # company names work too

Steps: resolve names -> load any missing prices (ensure_data) -> compare over common dates,
with each stock's beta vs NIFTY 50.
"""

import argparse
import asyncio
import sys
from datetime import date, timedelta

from dalalbot.analytics.prices import dividend_dates, load_prices
from dalalbot.analytics.summary import compare, stock_summary
from dalalbot.data.ingest import ensure_data
from dalalbot.data.symbols import INDICES, resolve_symbol
from dalalbot.db import connect
from dalalbot.mcp_clients import market_session

BENCHMARK = "NIFTY50"

ROWS = [  # (label, key in stock_summary, format)
    ("Price at start", "start_price", "{:,.2f}"),
    ("Price at end", "end_price", "{:,.2f}"),
    ("Total return", "total_return_pct", "{:+.2f}%"),
    ("CAGR (per year)", "cagr_pct", "{:+.2f}%"),
    ("Volatility (per year)", "annual_volatility_pct", "{:.2f}%"),
    ("Sharpe ratio", "sharpe_ratio", "{:.2f}"),
    ("Max drawdown", "max_drawdown_pct", "{:.2f}%"),
    ("  peak", "max_drawdown_peak", "{}"),
    ("  low", "max_drawdown_trough", "{}"),
    ("  recovered on", "recovered_on", "{}"),
    ("RSI-14 (today)", "rsi_14", "{:.1f}"),
    ("Above 200-day average", "above_200_day_average", "{}"),
    ("Beta vs NIFTY 50", "beta_vs_benchmark", "{:.2f}"),
]


def resolve_all(names: list[str]) -> list[str]:
    symbols = []
    with connect("reader") as conn:
        for name in names:
            found = resolve_symbol(conn, name)
            if not found:
                sys.exit(f"Could not find a stock matching '{name}'.")
            if len(found) > 1 and found[0].symbol.upper() != name.strip().upper():
                options = ", ".join(f"{s.symbol} ({s.company_name})" for s in found)
                print(f"'{name}' -> using {found[0].symbol}. Other matches: {options}")
            symbols.append(found[0].symbol)
    return symbols


async def load_missing(symbols: list[str]) -> None:
    async with market_session() as session:
        for sym in symbols:
            print("  " + (await ensure_data(sym, session=session)).summary())


INDEX_SYMBOLS = {i.symbol for i in INDICES}


def adjustment_note(symbol: str, adj_close, close) -> str:
    """One footer line per stock saying what was actually adjusted in the period."""
    if symbol in INDEX_SYMBOLS:
        return f"{symbol}: index, nothing to adjust"
    days = dividend_dates(adj_close, close)
    if not days:
        dividends = "no dividends"
    else:
        plural = "s" if len(days) > 1 else ""
        dividends = f"{len(days)} dividend{plural} (latest ex-date {days[-1]:%d %b %Y})"
    return f"{symbol}: {dividends}; any splits/bonuses are already built into Yahoo's prices"


def fmt(value, pattern: str) -> str:
    if value is None:
        return "-"
    return pattern.format(value)


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare stocks with dalalbot's tested maths")
    parser.add_argument("stocks", nargs="+", help="NSE symbols or company names")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--years", type=float, default=3, help="look back this many years (default 3)")
    group.add_argument("--since", type=date.fromisoformat, help="start date, YYYY-MM-DD")
    args = parser.parse_args()

    symbols = resolve_all(args.stocks)
    start = args.since or date.today() - timedelta(days=round(args.years * 365.25))

    print("Making sure prices are loaded ...")
    wanted = list(dict.fromkeys(symbols + [BENCHMARK]))  # no duplicate if NIFTY50 is asked for
    asyncio.run(load_missing(wanted))

    with connect("reader") as conn:
        prices = load_prices(conn, wanted, start=start)

    result = compare(prices[symbols]) if len(symbols) > 1 else None
    common = prices[wanted].dropna()
    summaries = {s: stock_summary(common[s], benchmark=common[BENCHMARK]) for s in symbols}

    first, last = common.index[0].date(), common.index[-1].date()
    print(f"\n{', '.join(symbols)}  |  {first} to {last}  ({len(common)} trading days in common)\n")
    width = max(12, *(len(s) + 2 for s in symbols))
    print(f"{'':24}" + "".join(f"{s:>{width}}" for s in symbols))
    for label, key, pattern in ROWS:
        print(f"{label:24}" + "".join(f"{fmt(summaries[s].get(key), pattern):>{width}}" for s in symbols))

    if result:
        print("\nCorrelation of daily returns (1 = move together, 0 = unrelated):")
        corr = result["correlation"]
        print(f"{'':12}" + "".join(f"{s:>{width}}" for s in symbols))
        for a in symbols:
            print(f"{a:12}" + "".join(f"{corr[a][b]:>{width}.2f}" for b in symbols))
    print("\nAdjustments in this period (prices are corrected so they don't distort returns):")
    with connect("reader") as conn:
        closes = load_prices(conn, symbols, start=first, end=last, column="close")
    for s in symbols:
        print("  " + adjustment_note(s, prices[s].loc[common.index[0] : common.index[-1]], closes[s]))
    print("Not investment advice.")


if __name__ == "__main__":
    main()
