# 06. Market data: stock list, our own MCP server, `ensure_data`

**Milestone:** M2   **Date:** 2026-11-20   **Status:** Done

## Goal
Fill the `market` database with real NSE data. That means a list of every stock (so names
resolve to symbols) and full daily price history, loaded on demand and kept up to date,
**without the price rows ever passing through the LLM**.

## What was built
- `src/dalalbot/data/symbols.py`: downloads and parses NSE's official stock list; `find_symbols()` /
  `resolve_symbol()` turn "infosys" into `INFY`.
- `src/dalalbot/market_server.py`: **dalalbot's own MCP server** (FastMCP, stdio) with one tool,
  `get_daily_history(yahoo_symbol, start)`, which returns full history with raw **and** adjusted close.
- `src/dalalbot/mcp_clients.py`: `market_session()` + `call_tool()`. Our code talks to the MCP server
  through these.
- `src/dalalbot/data/ingest.py`: `ensure_data("TCS")`, the smart loader (see the flow below). Also usable
  from the command line.
- `scripts/seed.py`: loads the stock list plus full history for the NIFTY 50 stocks and 4 indices.
- `sql/market_schema.sql`: new `raw.fetch_log` table (when each symbol was last checked).
- Tests: `test_symbols.py`, `test_market_server.py`, `test_ingest.py` (18 unit tests) and
  `test_market_data_integration.py` (7 integration tests).
- New dependencies: `mcp` 1.30, `yfinance` 1.8, `langchain-mcp-adapters` (for M4), `pytest-asyncio`.

**Now in the database:** 2,635 symbols (2,631 NSE securities + NIFTY 50, NIFTY Bank, NIFTY IT,
SENSEX) and about 319,000 daily price rows. That's the full history of the NIFTY 50 stocks and the indices,
some going back to 1991. Loading took about 2 minutes.

## How `ensure_data` decides

```
ensure_data("TCS")
 ├─ not in raw.symbols?               → UnknownSymbolError (resolve the name first)
 ├─ checked < 6 hours ago?            → "up_to_date": no Yahoo call at all
 ├─ nothing stored yet?               → "full": fetch the entire history
 └─ some stored?                      → fetch from (last stored day − 7 days)
       ├─ adj_close of overlap days unchanged → "new_days": just add the new rows
       └─ adj_close changed (split/dividend)  → "readjusted": fetch everything again
 then: write rows + update fetch_log in ONE transaction; return a one-line summary
```

The agent only ever sees the summary line, e.g.
`TCS: 6025 trading days stored (2002-08-12 to 2026-11-20); this run: new_days, 6 rows written`.

## How to run / verify
```bash
uv run python scripts/db.py start                      # after a reboot
uv run python scripts/init_db.py                       # adds the new fetch_log table
uv run python scripts/seed.py                          # stock list + NIFTY 50 history (~2 min)
uv run python -m dalalbot.data.ingest WIPRO ZOMATO     # load any other stock on demand
uv run pytest                                          # 35 unit tests
uv run pytest -m integration                           # 17 integration tests (one needs internet)
```
To try the MCP server by hand, the official MCP Inspector opens it in a browser:
`npx @modelcontextprotocol/inspector uv run python -m dalalbot.market_server`

## Key concepts
- **MCP server over stdio:** our code starts the server as a child process, and they exchange JSON
  messages through stdin/stdout. Anything else the server prints to stdout would corrupt the messages,
  which is why logging goes to stderr (and is set to WARNING).
- **Why our own server instead of an existing one:** we read the code of the two best Indian-market
  MCP servers. Both are built to feed data *to an LLM*, so they cap history (bahi-mcp: 1,000 rows,
  india-stock-mcp: 250) and keep only one kind of close price. We need full history with both, sent to
  *code*. bahi-mcp will still be plugged into the agents later (M4/M5) for live quotes.
- **Raw vs adjusted close, and why old rows change:** after a split or dividend, Yahoo re-scales the
  adjusted close of **every past day**. A loader that only appends new days would keep stale old values
  and silently corrupt return calculations. That's why we re-fetch a 7-day overlap and compare it: any
  difference means re-fetch everything. A test simulates a 1:2 split and checks the old rows were corrected.
- **Unfinished trading day:** NSE closes at 15:30 IST. Before 16:00 today's candle is still moving,
  so the server leaves it out. A row stored at 14:00 would be wrong forever.
- **Upsert (`INSERT ... ON CONFLICT DO UPDATE`):** insert new rows and overwrite existing ones in one
  statement, so re-runs never create duplicates.
- **Faking a dependency in tests (monkeypatch):** the integration tests swap the MCP call for a
  `FakeYahoo` object, so the logic can be checked against the real database with exact,
  repeatable data and no internet.

## Decisions and why

| Decision | Why | Alternatives considered |
|---|---|---|
| Own FastMCP server for loading, bahi-mcp later for live quotes (your choice) | Full history with both closes, and you learn to build *and* use MCP servers | Existing server only (can't fill the DB); plain yfinance (no MCP learning) |
| `mcp` 1.30, not 2.x | `langchain-mcp-adapters` (needed in M4) requires 1.x; uv picked compatible versions | mcp 2.x (renames `FastMCP` to `MCPServer`, would break the adapters) |
| Re-check a symbol at most every 6 hours | EOD data changes once a day; saves time and Yahoo goodwill | Fetching on every mention |
| 7-day overlap + compare | Cheap way to catch splits/dividends | Always re-fetching full history (slow) |
| Exact symbol beats name match ("reliance" → RELIANCE) | What users mean almost every time | Always listing all "Reliance…" companies |
| Name matches: normal equity (EQ) first, then shorter names | The main listing of a company ranks above odd series | Alphabetical |
| Seed only NIFTY 50 + indices | Fast demos and tests; everything else loads on demand | Seeding all 2,600 stocks (about 1.5 hours) |

## Problems hit and fixes
- **The database was down:** the laptop restarted overnight, which took the server down with it.
  `scripts/db.py start` fixed it. Expected; it's the reboot step in the README.
- **OneDrive locked `.venv`:** `uv add` failed twice with "Access is denied". OneDrive was syncing the
  thousands of files in the virtual environment. **Fix:** the real venv now lives in
  `C:\Users\<you>\.dalalbot\venv`, and the project's `.venv` is a **junction** (a folder shortcut) to it.
  OneDrive doesn't sync junctions, and uv works through them normally. If it ever breaks, delete
  `.venv` and run `uv sync`.
- **A test expected the wrong thing:** "reliance" is also an exact NSE symbol, so it correctly returns
  only Reliance Industries. The test was split into "exact symbol wins" and an ambiguity test using "tata".
- **The `sed` edit to `pyproject.toml` silently didn't apply** (quote characters in the pattern). Caught it
  by checking the file, then edited it directly.

## Next
M3: maths functions (returns, volatility, drawdown, CAGR, RSI, …) with hand-checked tests, and the SQL
safety guard (SELECT-only, single statement, enforced LIMIT).
