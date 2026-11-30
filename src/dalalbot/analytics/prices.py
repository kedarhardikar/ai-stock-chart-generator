"""Load prices from the database into pandas.

    load_prices(conn, ["TCS", "INFY"], start=date(2023, 1, 1))
    ->            TCS      INFY
       date
       2023-01-02 3250.1   1501.3
       ...

Uses `adj_close` (adjusted for splits/bonuses/dividends), the right price for returns.
"""

from datetime import date

import pandas as pd
import psycopg


def load_prices(
    conn: psycopg.Connection,
    symbols: list[str],
    start: date | None = None,
    end: date | None = None,
    column: str = "adj_close",
) -> pd.DataFrame:
    """One column per symbol, one row per trading day. Missing symbols raise a clear error."""
    if column not in {"adj_close", "close", "open", "high", "low", "volume"}:
        raise ValueError(f"unknown price column '{column}'")
    symbols = [s.strip().upper() for s in symbols]
    rows = conn.execute(
        f"""
        SELECT trade_date, symbol, {column}
        FROM raw.daily_prices
        WHERE symbol = ANY(%s)
          AND (%s::date IS NULL OR trade_date >= %s::date)
          AND (%s::date IS NULL OR trade_date <= %s::date)
        ORDER BY trade_date
        """,
        (symbols, start, start, end, end),
    ).fetchall()
    df = pd.DataFrame(rows, columns=["date", "symbol", "price"])
    missing = sorted(set(symbols) - set(df["symbol"]))
    if missing:
        raise LookupError(f"no prices stored for {', '.join(missing)} in that range - run ensure_data first")
    wide = df.pivot(index="date", columns="symbol", values="price")[symbols]
    wide.index = pd.to_datetime(wide.index)
    return wide.astype(float)


# Yahoo's `close` is already corrected for splits and bonuses; `adj_close` also corrects for
# dividends. So adj_close / close is a step line that steps up on each ex-dividend day.
# Splits and bonuses leave no trace in this ratio, so they can't be counted from our data.
DIVIDEND_STEP = 1e-4  # ignore float noise below 0.01%


def dividend_dates(adj_close: pd.Series, close: pd.Series) -> list[date]:
    """Ex-dividend days in the given range, found from the stored prices."""
    ratio = (adj_close / close).dropna()
    step = (ratio / ratio.shift(1) - 1).dropna()
    return [d.date() for d in step[step > DIVIDEND_STEP].index]
