# 07. Analytics maths and the SQL guard

**Milestone:** M3   **Date:** 2026-11-20   **Status:** Done

## Goal
Build the two things the AI agents will lean on, **before** any AI is involved:
1. **Correct maths:** tested functions for returns, risk and indicators, so the LLM never does arithmetic.
2. **A safety gate for AI-written SQL:** reject anything that isn't a plain, single, bounded `SELECT`,
   with error messages the LLM can use to fix its own query (that loop is M4).

## What was built
- `src/dalalbot/analytics/`
  - `prices.py`: `load_prices(conn, ["TCS", "INFY"], start=...)` loads a table with one column per stock (adjusted close)
  - `returns.py`: daily returns, total return, CAGR
  - `risk.py`: annual volatility, max drawdown (with peak / trough / recovery dates), Sharpe, beta, correlation
  - `indicators.py`: SMA, EMA, RSI (Wilder), MACD, Bollinger Bands
  - `summary.py`: `stock_summary()` and `compare()`. These are what the agent will actually call: every
    number ready to quote, rounded, with percentages in %.
- `src/dalalbot/sql_guard.py`: `check_sql()` (the gate) and `run_readonly_query()` (gate + run as the read-only login).
- Tests: `test_returns.py`, `test_risk.py`, `test_indicators.py`, `test_summary.py`, `test_sql_guard.py`
  (63 new unit tests) and `test_analytics_integration.py` (8 integration tests on the real seeded data).
- New dependency: `sqlglot` 30.33, an SQL parser that turns query text into a tree we can inspect.

## How to run / verify
```bash
uv run pytest                  # 98 unit tests
uv run pytest -m integration   # 25 integration tests (DB must be running and seeded)
```
**Easiest: the `analyze` command** (added after M3 so you can see real results). It resolves names,
loads missing prices, and prints a comparison table with beta vs NIFTY 50 and a correlation matrix:
```bash
uv run python scripts/analyze.py TCS infosys wipro
uv run python scripts/analyze.py RELIANCE --years 5
uv run python scripts/analyze.py HDFCBANK ICICIBANK --since 2020-01-01
```

Or in a Python shell (`uv run python`):
```python
from datetime import date
from dalalbot.db import connect
from dalalbot.analytics.prices import load_prices
from dalalbot.analytics.summary import compare
with connect("reader") as c:
    p = load_prices(c, ["TCS", "INFY"], start=date(2023, 11, 20))
compare(p)
```
Real result (20 Nov 2023 to 20 Nov 2026), checked by hand against the raw rows:

| | Total return | CAGR | Volatility | Max drawdown | Sharpe | RSI-14 |
|---|---|---|---|---|---|---|
| TCS | −25.73% | −9.44% | 24.36% | −53.39% (30 Aug 2024 → 1 Jul 2026) | −0.29 | 47.3 |
| INFY | −15.16% | −5.33% | 27.01% | −48.17% | −0.07 | 46.2 |

TCS–INFY correlation 0.75; TCS beta vs NIFTY 50 is 0.76.

## The formulas (also written at the top of each file)

| Measure | Formula | In plain words |
|---|---|---|
| Daily return | p_t / p_(t−1) − 1 | % change from yesterday |
| Total return | p_last / p_first − 1 | % change over the whole period |
| CAGR | (p_last / p_first)^(365.25 / days) − 1 | the steady yearly rate that gives the same result |
| Volatility | std(daily returns) × √252 | how bumpy, per year (252 trading days) |
| Max drawdown | min(p / running peak − 1) | worst fall from a previous high |
| Sharpe | (mean daily return × 252 − risk-free) / volatility | return per unit of risk |
| Beta | cov(stock, market) / var(market) | 1.2 = moves 1.2% when the market moves 1% |
| RSI | 100 × avg gain / (avg gain + avg loss), Wilder smoothing | 0–100; above 70 "overbought", below 30 "oversold" |

## The SQL guard: what it checks, in order

1. The query parses (sqlglot, Postgres dialect).
2. It is **exactly one** statement, so no `SELECT 1; DROP TABLE ...`.
3. The top of the tree is a `SELECT` (or `UNION` / `INTERSECT` / `EXCEPT` of SELECTs).
4. **Nothing anywhere in the tree** modifies anything. This catches hidden tricks like
   `WITH x AS (DELETE ... RETURNING *) SELECT * FROM x`, `SELECT ... INTO new_table` and `FOR UPDATE`.
5. No system functions (`pg_sleep`, `pg_read_file`, `set_config`, …).
6. Only tables from our schemas (`raw`, `analytics`, `scratch`), schema-qualified. Names defined in
   `WITH` are fine.
7. A `LIMIT` of at most 5,000 rows is added, or a bigger one is lowered.

The guard is **layer 1 of 3**. Even if a query slipped past it, the read-only login (layer 2, proven in
M1 tests) and the 10-second timeout (layer 3) still apply. `run_readonly_query()` also turns database
errors (like a misspelled column) into `UnsafeSqlError` with Postgres's own message, e.g.
`column "adjclose" does not exist`. That's exactly what the LLM needs to correct itself.

## Key concepts
- **Parse, don't pattern-match:** checking `sql.startswith("SELECT")` is easy to fool. Turning SQL into
  a tree and walking every node is not.
- **Defense in depth:** several independent safety layers, so one mistake doesn't cause harm.
- **Hand-checkable tests:** every expected value in the unit tests is derived in a comment (e.g. RSI
  = 100 × 3.34 / 4.74), so you can verify the test itself, not just trust that it passes.
- **Adjusted vs raw close, in real numbers:** TCS closed at 3,519.60 on 20 Nov 2023, but its adjusted price
  is 3,199.39 because dividends were paid since. Using raw prices would show −32.5% instead of the true −25.7%.
- **Fair comparisons:** `compare()` uses only the dates that *all* stocks have, so a stock listed later
  isn't compared over a different period.

## Decisions and why

| Decision | Why | Alternatives considered |
|---|---|---|
| pandas (not polars as first planned) | Already installed with yfinance, the most common library for this, plenty of learning material | polars (faster, but one more library to learn, and speed doesn't matter at this size) |
| RSI written as an explicit Wilder loop | Matches TradingView/StockCharts. pandas' `ewm` starts differently, so early values would differ | `ewm(alpha=1/14)` (shorter, but not the standard numbers) |
| Sample std (ddof=1) for volatility; population std (ddof=0) for Bollinger | The usual conventions for each (finance texts vs. charting tools) | One convention for both |
| Risk-free rate defaults to 0 | No stale hard-coded interest rate; callers can pass one | ~6.5% hard-coded (goes out of date) |
| Guard error messages written for an LLM | M4's repair loop feeds them back to the model | Generic "invalid query" |
| `generate_series()` allowed | Harmless and useful (e.g. building date ranges) | Blocking every function not on a list |

## Problems hit and fixes
- **RSI didn't match the textbook at first:** pandas' smoothing seeds from the first price change, while
  Wilder seeds from a 14-day average. I rewrote it as the explicit Wilder loop, and the tests now check two
  hand-computed values. (The widely copied StockCharts table shows 70.53 instead of our exact 70.46
  because it rounds intermediate averages.)
- **sqlglot is lenient:** `SELEC broken` parses without error (as an alias). Rule 3 ("must be a
  SELECT") catches it. `SELEC * FRM x` *does* fail to parse and is rejected as unparseable. Both are tested.
- **Two of my own tests were wrong:** one expected the wrong rejection message, and one computed correlation
  of two series whose daily returns never varied (correlation is meaningless then). The tests were fixed, not the code.

## Next
M4: the first agent. The analyst gets `run_readonly_query` and `compare` / `stock_summary` as tools,
with the SQL self-repair loop (an error goes back to the LLM, max 3 tries) and switchable LLMs
(Groq / Ollama / optional Claude), run from the terminal.
