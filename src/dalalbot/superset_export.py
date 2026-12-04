"""Turn a stored chart spec into what Superset needs: a table of rows (or a SQL query) + a chart config.

    table, config = recipe_export(spec, frames)   # recipe charts: rows computed here, from the spec
    sql, config = sql_export(spec)                # SQL charts: the stored (guard-checked) query

The config is the `config` argument of Superset's MCP tool `generate_chart` (Superset 6.1):
chart_type "xy" (line/bar/area/scatter), "mixed_timeseries" (two y axes) or "pivot_table".
Superset 6.1's MCP tools have no candlestick, heatmap or histogram, so those become the nearest
equivalent; NEAREST says which (shown to the user with the link).

Pure functions: no database, no Superset. The figure is rebuilt from the spec with the same
recipe code the chat uses, and the rows are read from it, so Superset gets the same numbers.
"""

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from dalalbot.chart_recipes import ChartSpecError, build_recipe_figure
from dalalbot.sql_guard import check_sql

# What the Superset version shows instead, for charts Superset can't draw the same way.
NEAREST = {
    "candlestick": "close price line with volume bars (Superset has no candlestick chart)",
    "rsi": "RSI on the right axis, price on the left (one panel instead of two)",
    "macd": "MACD and signal lines with histogram bars, one colour per stock (one panel)",
    "return_histogram": "bar chart of the same bins",
    "monthly_returns": "pivot table of monthly returns (Superset's MCP has no heatmap)",
    "correlation_heatmap": "pivot table of correlations (Superset's MCP has no heatmap)",
    "volume": "volume bars with the average on the right axis",
    "heatmap": "pivot table (Superset's MCP has no heatmap)",
    "histogram": "bar chart of 30 equal bins",
}


def _col(name: str, aggregate: str | None = None, label: str | None = None) -> dict:
    ref: dict = {"name": name}
    if aggregate:
        ref["aggregate"] = aggregate
    if label:
        ref["label"] = label
    return ref


def _xy(x: str, y: list[dict], kind: str = "line", group_by: str | None = None, temporal: bool = True) -> dict:
    config = {"chart_type": "xy", "kind": kind, "x": _col(x), "y": y}
    if group_by:
        config["group_by"] = [_col(group_by)]
    if temporal:
        config["time_grain"] = "P1D"
    return config


def _mixed(y: list[dict], y2: list[dict], kind: str = "line", kind2: str = "line", group_by: str | None = None) -> dict:
    config = {
        "chart_type": "mixed_timeseries", "x": _col("trade_date"), "time_grain": "P1D",
        "y": y, "primary_kind": kind, "y_secondary": y2, "secondary_kind": kind2,
    }  # fmt: skip
    if group_by:
        config["group_by"] = [_col(group_by)]
        config["group_by_secondary"] = [_col(group_by)]
    return config


def _pivot(rows: str, columns: str, metric: str) -> dict:
    return {
        "chart_type": "pivot_table", "rows": [_col(rows)], "columns": [_col(columns)],
        "metrics": [_col(metric, "MAX", metric)], "show_row_totals": False, "show_column_totals": False,
        "value_format": ".2f",
    }  # fmt: skip


def _dates(x) -> pd.DatetimeIndex:
    return pd.to_datetime(pd.Series(list(x))).dt.normalize()


# ---------------------------------------------------------------- recipe charts


def _lines(fig: go.Figure, y_title: str) -> tuple[pd.DataFrame, dict]:
    """Every line in the figure -> (trade_date, series, value). Marker-only traces are skipped."""
    parts = []
    for t in fig.data:
        if t.type != "scatter" or (t.mode and "lines" not in t.mode):
            continue
        parts.append(pd.DataFrame({"trade_date": _dates(t.x), "series": t.name, "value": list(t.y)}))
    table = pd.concat(parts, ignore_index=True).dropna()
    return table, _xy("trade_date", [_col("value", "MAX", y_title)], group_by="series")


def _candlestick(fig, spec):
    candles = fig.data[0]
    table = pd.DataFrame({
        "trade_date": _dates(candles.x), "open": list(candles.open), "high": list(candles.high),
        "low": list(candles.low), "close": list(candles.close),
    })  # fmt: skip
    if len(fig.data) > 1:
        table["volume"] = list(fig.data[1].y)
        return table, _mixed([_col("close", "MAX", "close")], [_col("volume", "MAX", "volume")], "line", "bar")
    return table, _xy("trade_date", [_col("close", "MAX", "close")])


def _rsi(fig, spec):
    if len(spec["symbols"]) > 1:
        return _lines(fig, "RSI")
    price, rsi = fig.data[0], fig.data[1]
    table = pd.DataFrame({"trade_date": _dates(rsi.x), "rsi": list(rsi.y)})
    table = table.merge(pd.DataFrame({"trade_date": _dates(price.x), "close": list(price.y)}), how="left")
    return table, _mixed([_col("close", "MAX", "close")], [_col("rsi", "MAX", "RSI")])


def _macd(fig, spec):
    traces = [t for t in fig.data if t.type == "bar" or t.name in ("MACD", "signal")]
    parts = []
    for i, symbol in enumerate(spec["symbols"]):
        hist, line, signal = traces[3 * i : 3 * i + 3]
        parts.append(pd.DataFrame({
            "trade_date": _dates(line.x), "symbol": symbol, "macd": list(line.y),
            "signal": list(signal.y), "histogram": list(hist.y),
        }))  # fmt: skip
    table = pd.concat(parts, ignore_index=True)
    many = len(spec["symbols"]) > 1
    return table, _mixed(
        [_col("macd", "MAX", "MACD"), _col("signal", "MAX", "signal")], [_col("histogram", "MAX", "histogram")],
        "line", "bar", group_by="symbol" if many else None,
    )  # fmt: skip


def _return_histogram(fig, spec):
    values = {t.name: np.asarray(t.x, dtype=float) for t in fig.data}
    everything = np.concatenate(list(values.values()))
    edges = np.histogram_bin_edges(everything, bins=spec["options"]["bins"])
    middles = np.round((edges[:-1] + edges[1:]) / 2, 3)
    parts = [pd.DataFrame({"return_pct": middles, "symbol": s, "periods": np.histogram(v, edges)[0]}) for s, v in values.items()]
    table = pd.concat(parts, ignore_index=True)
    return table, _xy("return_pct", [_col("periods", "SUM", "periods")], "bar", group_by="symbol", temporal=False)


def _monthly_returns(fig, spec):
    t = fig.data[0]
    if t.type == "heatmap":  # one stock: year x month
        rows = [
            {"year": str(year), "month": f"{m + 1:02d} {month}", "return_pct": value}
            for year, zrow in zip(t.y, t.z) for m, (month, value) in enumerate(zip(t.x, zrow))
            if value is not None and not (isinstance(value, float) and np.isnan(value))
        ]  # fmt: skip
        return pd.DataFrame(rows), _pivot("year", "month", "return_pct")
    parts = [
        pd.DataFrame({"trade_date": pd.to_datetime(list(b.x), format="%b %Y"), "symbol": b.name, "return_pct": list(b.y)})
        for b in fig.data
    ]
    table = pd.concat(parts, ignore_index=True)
    config = _xy("trade_date", [_col("return_pct", "MAX", "return %")], "bar", group_by="symbol", temporal=False)
    config["time_grain"] = "P1M"
    return table, config


def _correlation(fig, spec):
    t = fig.data[0]
    rows = [{"stock": a, "versus": b, "correlation": t.z[i][j]} for i, a in enumerate(t.y) for j, b in enumerate(t.x)]
    return pd.DataFrame(rows), _pivot("stock", "versus", "correlation")


def _risk_return(fig, spec):
    t = fig.data[0]
    table = pd.DataFrame({"symbol": list(t.text), "volatility_pct": list(t.x), "cagr_pct": list(t.y)})
    return table, _xy("volatility_pct", [_col("cagr_pct", "MAX", "CAGR %")], "scatter", group_by="symbol", temporal=False)


def _volume(fig, spec):
    bars, average = fig.data[0], fig.data[1]
    table = pd.DataFrame({"trade_date": _dates(bars.x), "volume": list(bars.y)})
    table = table.merge(pd.DataFrame({"trade_date": _dates(average.x), "average": list(average.y)}), how="left")
    return table, _mixed([_col("volume", "MAX", "volume")], [_col("average", "MAX", "average")], "bar", "line")


Y_TITLES = {
    "growth": "value of 100", "price": "adjusted price", "drawdown": "% below peak",
    "moving_averages": "price", "bollinger": "price", "rolling_volatility": "volatility %",
}  # fmt: skip
SPECIAL = {
    "candlestick": _candlestick, "rsi": _rsi, "macd": _macd, "return_histogram": _return_histogram,
    "monthly_returns": _monthly_returns, "correlation_heatmap": _correlation, "risk_return": _risk_return,
    "volume": _volume,
}  # fmt: skip


def recipe_export(spec: dict, frames: dict[str, pd.DataFrame]) -> tuple[pd.DataFrame, dict]:
    """Rows + Superset chart config for a recipe chart, rebuilt from its spec and freshly loaded prices."""
    fig = build_recipe_figure(spec, frames)
    recipe = spec["recipe"]
    if recipe in SPECIAL:
        table, config = SPECIAL[recipe](fig, spec)
    else:
        table, config = _lines(fig, Y_TITLES.get(recipe, "value"))
    if table.empty:
        raise ChartSpecError("no rows to send to Superset")
    return table.reset_index(drop=True), config


# ---------------------------------------------------------------- SQL charts

HISTOGRAM_BINS = 30


def sql_export(spec: dict) -> tuple[str, dict]:
    """The dataset SQL + chart config for a SQL chart. The query goes through sql_guard again."""
    chart = spec["chart"]
    sql = check_sql(spec["sql"])  # same guard as when the chart was made (adds LIMIT)
    t, x, y, series, z = chart["chart_type"], chart["x"], chart["y"], chart["series"], chart["z"]
    if t == "histogram":  # count values into equal bins, in SQL
        q = '"' + x.replace('"', '""') + '"'
        sql = (
            f"WITH q AS ({sql}), b AS (SELECT min({q}) AS lo, max({q}) AS hi FROM q) "
            f"SELECT round((lo + (width_bucket({q}, lo, hi + 1e-9, {HISTOGRAM_BINS}) - 0.5) * (hi - lo) / {HISTOGRAM_BINS})::numeric, 4) AS bin, "
            f"count(*) AS count FROM q, b GROUP BY 1 ORDER BY 1"
        )
        return sql, _xy("bin", [_col("count", "SUM", "count")], "bar", temporal=False)
    if t == "heatmap":
        return sql, _pivot(y[0], x, z)
    kind = t if t in ("line", "bar", "area", "scatter") else "line"
    metrics = [_col(c, "MAX", c) for c in y]
    config = _xy(x, metrics, kind, group_by=series, temporal=False)
    return sql, config
