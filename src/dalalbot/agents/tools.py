"""Tools the analyst agent can call. Each one wraps tested code from M2/M3.

The docstrings matter: the LLM reads them to decide WHEN and HOW to call each tool.
Every tool returns a short string. Errors are returned as text (not raised), so the LLM can
read them and try again; that is how the SQL self-repair loop works.
"""

import json
from datetime import date, timedelta

from langchain_core.tools import tool

from dalalbot.analytics.prices import load_prices
from dalalbot.analytics.summary import compare, stock_summary
from dalalbot.analytics.technicals import WARMUP_DAYS, technical_snapshot, technical_table
from dalalbot.chart_recipes import (
    RECIPES,
    ChartSpecError,
    RecipeName,
    build_recipe_figure,
    load_window,
    recipe_catalog,
    validate_recipe_spec,
)
from dalalbot.charts import save_chart
from dalalbot.data.ingest import UnknownSymbolError, ensure_data
from dalalbot.data.symbols import resolve_symbol
from dalalbot.db import connect
from dalalbot.mcp_clients import call_tool, market_session
from dalalbot.sql_charts import ChartType, figure_from_rows, parse_spec
from dalalbot.sql_guard import UnsafeSqlError, run_readonly_query

BENCHMARK = "NIFTY50"
MAX_ROWS_SHOWN = 40  # rows of a SQL result shown to the LLM (protects the free token quota)
SQL_ERROR_PREFIX = "SQL ERROR:"  # the graph counts tool results starting with these two
CHART_ERROR_PREFIX = "CHART ERROR:"


def format_table(columns: list[str], rows: list[tuple], max_rows: int = MAX_ROWS_SHOWN) -> str:
    """A compact text table for the LLM: header + up to `max_rows` rows."""

    def cell(v) -> str:
        if isinstance(v, float):
            return f"{v:.4g}" if abs(v) < 1 else f"{v:,.2f}"
        return str(v)

    lines = [" | ".join(columns)]
    lines += [" | ".join(cell(v) for v in row) for row in rows[:max_rows]]
    if len(rows) > max_rows:
        lines.append(f"... {len(rows) - max_rows} more rows not shown (aggregate in SQL instead)")
    return "\n".join(lines)


@tool
def find_stock(name: str) -> str:
    """Find the NSE symbol for a company or index the user mentioned, e.g. 'infosys' -> INFY,
    'nifty' -> NIFTY50. Returns up to 5 candidates, best match first. If several different
    companies match and the question doesn't make clear which one, ask the user."""
    with connect("reader") as conn:
        found = resolve_symbol(conn, name)
    if not found:
        return f"No stock found matching '{name}'."
    return "\n".join(f"{s.symbol}: {s.company_name}{' (index)' if s.is_index else ''}" for s in found)


@tool
async def load_stock_data(symbols: list[str]) -> str:
    """Make sure daily prices for these NSE symbols are stored, downloading any missing history.
    Call this BEFORE analyze_stocks or run_sql for any stock. Input: exact NSE symbols (use
    find_stock first if unsure). Returns one line per symbol with the stored date range."""
    lines = []
    async with market_session() as session:
        for sym in symbols:
            try:
                lines.append((await ensure_data(sym, session=session)).summary())
            except UnknownSymbolError as e:
                lines.append(str(e))
    return "\n".join(lines)


@tool
def analyze_stocks(symbols: list[str], start_date: str | None = None, end_date: str | None = None) -> str:
    """Correct, pre-computed statistics for one or more stocks over a period. ALWAYS use this for
    returns, CAGR, volatility, Sharpe ratio, max drawdown, beta vs NIFTY 50 and correlation; never
    calculate these yourself. (RSI, MACD, moving averages, Bollinger: use technical_indicators.)
    start_date / end_date: 'YYYY-MM-DD' (omit for all stored history). With 2+ stocks, all are
    compared over the dates they have in common. Percentages are already in %.
    Returns JSON."""
    try:
        start = date.fromisoformat(start_date) if start_date else None
        end = date.fromisoformat(end_date) if end_date else None
        symbols = [s.strip().upper() for s in symbols]
        with_benchmark = symbols + ([BENCHMARK] if BENCHMARK not in symbols else [])
        with connect("reader") as conn:
            prices = load_prices(conn, with_benchmark, start=start, end=end)
        common = prices.dropna()
        result = {
            "period": {"start": common.index[0].date(), "end": common.index[-1].date(), "trading_days": len(common)},
            "stocks": {
                s: stock_summary(common[s], benchmark=common[BENCHMARK] if s != BENCHMARK else None) for s in symbols
            },
        }
        if len(symbols) > 1:
            result["correlation_of_daily_returns"] = compare(common[symbols])["correlation"]
        return json.dumps(result, default=str)
    except (LookupError, ValueError) as e:
        return f"ERROR: {e}"


@tool
def technical_indicators(symbols: list[str], start_date: str | None = None, end_date: str | None = None) -> str:
    """Technical indicators for one or more stocks, side by side: SMA and EMA 20/50/200, % above the
    50/200-day averages, golden/death crosses (50-day vs 200-day), RSI 14 (latest + min/avg/max and
    days above 70 / below 30 in the period), MACD 12/26/9 (line, signal, histogram, signal crosses)
    and Bollinger bands 20/2 (%B, bandwidth). ALWAYS use this for indicator questions; never
    calculate them yourself. Values are as of end_date (or the latest stored day); the period
    start_date..end_date ('YYYY-MM-DD') is used for the min/avg/max and the crossovers.
    Computed on close prices (split-adjusted), as broker charts do. "n/a" = not enough history."""
    try:
        start = date.fromisoformat(start_date) if start_date else None
        end = date.fromisoformat(end_date) if end_date else None
        syms = [s.strip().upper() for s in symbols]
        # load extra history before `start` so the 200-day average already exists on day one
        load_from = start - timedelta(days=WARMUP_DAYS) if start else None
        with connect("reader") as conn:
            closes = load_prices(conn, syms, start=load_from, end=end, column="close")
        snapshots = {s: technical_snapshot(closes[s], start=start, end=end) for s in syms}
    except (LookupError, ValueError) as e:
        return f"ERROR: {e}"
    first = min(s["period_start"] for s in snapshots.values())
    last = max(s["as_of"] for s in snapshots.values())
    header = f"Technical indicators (close prices), period {first} to {last}:"
    return header + "\n" + format_table(["metric", *syms], technical_table(snapshots))


@tool
def run_sql(query: str) -> str:
    """Run ONE read-only PostgreSQL SELECT for questions the other tools can't answer (e.g. highest
    close, biggest one-day moves, average volume, prices on a date, monthly figures).
    Any table and column listed in your instructions can be queried (always write the schema);
    analytics.daily_prices is the easiest. Use adj_close for returns and comparisons over time;
    close is the actual traded price.
    Aggregate in SQL; at most 40 rows are shown. If the result starts with 'SQL ERROR', read the
    message, fix the query and call run_sql again."""
    try:
        result = run_readonly_query(query)
    except UnsafeSqlError as e:
        return f"{SQL_ERROR_PREFIX} {e}. Fix the query and call run_sql again."
    note = " (row limit reached, results cut off)" if result.truncated else ""
    return f"{len(result.rows)} rows{note}:\n" + format_table(result.columns, result.rows)


@tool
async def get_live_quote(symbols: list[str]) -> str:
    """Latest price, previous close and today's % change for NSE symbols or indices (Yahoo data,
    delayed by up to ~15 minutes). Use for "what is X trading at now / today" questions only;
    historical questions use the stored daily prices instead."""
    with connect("reader") as conn:
        rows = conn.execute(
            "SELECT symbol, yahoo_symbol FROM raw.symbols WHERE symbol = ANY(%s)",
            ([s.strip().upper() for s in symbols],),
        ).fetchall()
    known = dict(rows)
    lines = [f"{s}: unknown symbol, use find_stock first" for s in symbols if s.strip().upper() not in known]
    async with market_session() as session:
        for symbol, yahoo in known.items():
            try:
                q = await call_tool(session, "get_quote", {"yahoo_symbol": yahoo})
                lines.append(
                    f"{symbol}: {q['last_price']} (prev close {q['previous_close']}, {q['change_pct']:+}% today; "
                    f"fetched {q['fetched_at_ist']} IST, may be ~15 min delayed)"
                )
            except Exception as e:  # report and carry on with the other symbols
                lines.append(f"{symbol}: quote unavailable ({e})")
    return "\n".join(lines)


@tool(response_format="content_and_artifact")
def make_chart(
    symbols: list[str],
    kind: RecipeName = "growth",
    start_date: str | None = None,
    end_date: str | None = None,
    options: dict | None = None,
) -> tuple[str, dict | None]:
    """Draw a chart of stored daily prices (the code loads the data; you only choose the chart).
    Dates 'YYYY-MM-DD' (omit for all stored history). The stocks must already be loaded.
    `options` is optional: only the keys listed for that kind, e.g. {"windows": [50, 200]}.
    Call it again for each extra chart the user wants. Kinds:
    """
    try:
        start = date.fromisoformat(start_date) if start_date else None
        end = date.fromisoformat(end_date) if end_date else None
        spec = validate_recipe_spec(kind, symbols, start, end, options)
        load_from, load_to = load_window(spec)
        with connect("reader") as conn:
            frames = {
                c: load_prices(conn, spec["symbols"], start=load_from, end=load_to, column=c)
                for c in RECIPES[kind].columns
            }
        fig = build_recipe_figure(spec, frames)
        chart = save_chart(fig, spec["symbols"], kind, spec=spec)
    except ChartSpecError as e:
        return f"{CHART_ERROR_PREFIX} {str(e).rstrip('.')}. Fix the arguments and call make_chart again.", None
    except (LookupError, ValueError) as e:
        return f"ERROR: {e}", None
    return f"Chart saved: {chart['title']}\nOpen it: {chart['html_path']}", chart


make_chart.description += "\n" + recipe_catalog()


@tool(response_format="content_and_artifact")
def make_sql_chart(
    query: str,
    chart_type: ChartType,
    x: str,
    title: str,
    y: list[str] | None = None,
    series: str | None = None,
    z: str | None = None,
    x_title: str | None = None,
    y_title: str | None = None,
) -> tuple[str, dict | None]:
    """Draw a chart from ONE read-only SELECT on the market database, for charts make_chart has no
    kind for (e.g. average volume by month, highest close per year, 52-week highs of several stocks).
    The rows go straight from the database into the chart. Name the result columns with AS and use
    them for: x (x axis), y (one or more numeric columns), series (optional column that splits rows
    into separate lines/bars, e.g. symbol), z (heatmap colour). chart_type: line, bar, area, scatter,
    histogram (counts the values of x; no y) or heatmap (x, one y, z). Order the rows in SQL.
    If the result starts with 'SQL ERROR' or 'CHART ERROR', read it, fix the query/spec and call again."""
    try:
        spec = parse_spec(chart_type=chart_type, x=x, y=y or [], series=series, z=z, title=title,
                          x_title=x_title, y_title=y_title)  # fmt: skip
        result = run_readonly_query(query)
        fig = figure_from_rows(result.columns, result.rows, spec)
    except UnsafeSqlError as e:
        return f"{SQL_ERROR_PREFIX} {str(e).rstrip('.')}. Fix the query and call make_sql_chart again.", None
    except ChartSpecError as e:
        return f"{CHART_ERROR_PREFIX} {str(e).rstrip('.')}. Fix it and call make_sql_chart again.", None
    symbols = _symbols_in(result.columns, result.rows, spec)
    stored = {"type": "sql", "sql": query, "chart": spec.model_dump(), "truncated": result.truncated}
    chart = save_chart(fig, symbols, f"sql-{chart_type}", spec=stored)
    note = " (row limit reached: only the first rows are drawn)" if result.truncated else ""
    return f"Chart saved{note}: {chart['title']} ({len(result.rows)} rows)\nOpen it: {chart['html_path']}", chart


def _symbols_in(columns: list[str], rows: list[tuple], spec) -> list[str]:
    """The stocks a SQL chart is about, when it has a symbol column (used for the file name / UI)."""
    if "symbol" not in columns:
        return []
    i = columns.index("symbol")
    return list(dict.fromkeys(str(r[i]) for r in rows))[:20]


ANALYST_TOOLS = [find_stock, load_stock_data, analyze_stocks, technical_indicators, run_sql]  # M4 solo analyst

# M5 team: each worker only gets the tools for its own job.
DATA_TOOLS = [find_stock, load_stock_data, get_live_quote]
TEAM_ANALYST_TOOLS = [analyze_stocks, technical_indicators, run_sql]
VIZ_TOOLS = [make_chart, make_sql_chart]
