"""Tools the analyst agent can call. Each one wraps tested code from M2/M3.

The docstrings matter: the LLM reads them to decide WHEN and HOW to call each tool.
Every tool returns a short string. Errors are returned as text (not raised), so the LLM can
read them and try again; that is how the SQL self-repair loop works.
"""

import json
from datetime import date

from langchain_core.tools import tool

from dalalbot.analytics.prices import load_prices
from dalalbot.analytics.summary import compare, stock_summary
from dalalbot.charts import ChartKind, build_figure, save_chart
from dalalbot.data.ingest import UnknownSymbolError, ensure_data
from dalalbot.data.symbols import resolve_symbol
from dalalbot.db import connect
from dalalbot.mcp_clients import call_tool, market_session
from dalalbot.sql_guard import UnsafeSqlError, run_readonly_query

BENCHMARK = "NIFTY50"
MAX_ROWS_SHOWN = 40  # rows of a SQL result shown to the LLM (protects the free token quota)
SQL_ERROR_PREFIX = "SQL ERROR:"  # the graph counts tool results starting with this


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
    returns, CAGR, volatility, Sharpe ratio, max drawdown, RSI, 200-day average, beta vs NIFTY 50
    and correlation; never calculate these yourself.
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
def run_sql(query: str) -> str:
    """Run ONE read-only PostgreSQL SELECT for questions analyze_stocks can't answer (e.g. highest
    close, biggest one-day moves, average volume, prices on a date, monthly figures).
    Tables (always write the schema):
      analytics.daily_prices(symbol, company_name, is_index, trade_date, open, high, low, close, adj_close, volume)
      raw.symbols(symbol, yahoo_symbol, company_name, series, isin, listing_date, is_index)
    Use adj_close for returns and comparisons over time; close is the actual traded price.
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
    symbols: list[str], kind: ChartKind = "growth", start_date: str | None = None, end_date: str | None = None
) -> tuple[str, dict | None]:
    """Draw a chart of stored daily prices and save it as a file the user can open.
    kind: "growth" (growth of ₹100, best for comparing stocks), "price" (adjusted price) or
    "drawdown" (% below previous peak). Dates 'YYYY-MM-DD' (omit for all stored history).
    The stocks must already be loaded."""
    try:
        start = date.fromisoformat(start_date) if start_date else None
        end = date.fromisoformat(end_date) if end_date else None
        syms = [s.strip().upper() for s in symbols]
        with connect("reader") as conn:
            prices = load_prices(conn, syms, start=start, end=end)
        chart = save_chart(build_figure(prices, kind), syms, kind)
    except (LookupError, ValueError) as e:
        return f"ERROR: {e}", None
    return f"Chart saved: {chart['title']}\nOpen it: {chart['html_path']}", chart


ANALYST_TOOLS = [find_stock, load_stock_data, analyze_stocks, run_sql]  # M4 solo analyst

# M5 team: each worker only gets the tools for its own job.
DATA_TOOLS = [find_stock, load_stock_data, get_live_quote]
TEAM_ANALYST_TOOLS = [analyze_stocks, run_sql]
VIZ_TOOLS = [make_chart]
