# 04. Databases, logins and tables

**Milestone:** M1   **Date:** 2026-11-19   **Status:** Done

## Goal
Give dalalbot somewhere to store prices and chat history, and make it **impossible** for
AI-written SQL to change or delete anything, even if the AI tries.

## What was built
- `src/dalalbot/db.py`: `connect("admin" | "app" | "reader", dbname=None)`. This is the only way the
  code opens database connections.
- `src/dalalbot/db_setup.py` + `scripts/init_db.py`: creates the logins, databases, tables and
  permissions. Safe to run again any time.
- `sql/market_schema.sql`: schemas, tables and views of the `market` database.
- `sql/market_grants.sql`: the read-only permissions.
- `config.py`: new settings for database names, login names and passwords, plus `update_env_file()`
  (moved here from `scripts/db.py` so both scripts can share it).
- `scripts/check_setup.py`: new **Databases** line.
- Tests: `tests/test_db.py` (5 unit tests) and `tests/test_db_permissions.py` (10 integration tests).
- Ollama fallback switched to `qwen2.5-coder:7b`, which was already on the laptop.

### What now exists on the server

```
server localhost:5433
├── login postgres          admin, used only by setup scripts
├── login dalalbot_app      read + write (ingestion, chat history)
├── login dalalbot_reader   read-only, 10 s time limit per query
│
├── database market         (owner: dalalbot_app)
│   ├── schema raw
│   │   ├── symbols         symbol master: RELIANCE → RELIANCE.NS, "Reliance Industries"
│   │   └── daily_prices    one row per stock per day (open/high/low/close/adj_close/volume)
│   ├── schema analytics
│   │   └── daily_prices    view: prices joined with company names
│   └── schema scratch      empty; for AI-proposed views you approve (M9)
│
└── database agent          (owner: dalalbot_app) chat checkpoints from M5; the reader can't connect
```

## How to run / verify
```bash
uv run python scripts/db.py start       # if the server isn't running
uv run python scripts/init_db.py        # creates everything (run it twice: the 2nd run changes nothing)
uv run pytest                           # 16 unit tests
uv run pytest -m integration            # 10 tests against the real server
uv run python scripts/check_setup.py    # "Databases  market ready (0 symbols, 0 price rows)"
```

## Key concepts
- **Login (role):** a database user. Each part of the app uses the weakest login that can do its job.
  This is the *principle of least privilege*.
- **Database vs. schema:** a server holds databases, and a database holds schemas (folders), which hold
  tables. You can't query across databases, which is why chat history is in its own `agent` database
  that the reader can't even open.
- **Primary key `(symbol, trade_date)`:** the database itself refuses a second row for the same stock
  on the same day, so re-running an import can't create duplicates.
- **Foreign key:** a price row must point to a known symbol, so there are no orphan prices for typos like `RELAINCE`.
- **`close` vs `adj_close`:** `close` is what actually traded that day. `adj_close` is corrected for
  splits, bonuses and dividends. Use `adj_close` for returns, or a 1:2 split looks like a 50% crash.
- **View:** a saved query that looks like a table. `analytics.daily_prices` saves everyone from
  writing the same JOIN.
- **Idempotent:** running it again gives the same result. Every setup step checks "exists already?"
  first (`IF NOT EXISTS`, `CREATE OR REPLACE`, role/database lookups).
- **Default privileges:** a normal `GRANT SELECT` only covers tables that exist *today*.
  `ALTER DEFAULT PRIVILEGES` makes future tables readable by the reader too.

## Decisions and why

| Decision | Why | Alternatives considered |
|---|---|---|
| Three logins (admin / app / reader) | AI-written SQL runs as a login that physically cannot write | One login for everything |
| Two layers of read-only on the reader: read-only mode **and** no write grants | If a query switches read-only mode off (`SET TRANSACTION READ WRITE`), it still has no permission. A test proves it | Only one of the two |
| 10 s `statement_timeout` on the reader | A bad AI query (e.g. a giant self-join) can't hang the app | No limit |
| Tables created *as the app login* | The app owns them, so later migrations work without admin | Creating as admin (the app couldn't alter its own tables) |
| `double precision` for prices | yfinance gives floats anyway, and the analytics library (pandas) wants floats | `numeric` (exact, but converts to Python `Decimal`, slower and awkward in maths) |
| SQL in `.sql` files, steps in Python | You can read the schema as plain SQL. Python handles the "exists already?" logic SQL can't express (e.g. `CREATE DATABASE` has no `IF NOT EXISTS`) | One big SQL script |
| `superset` database postponed to M8 | Created together with the Superset config that uses it | Creating it now, unused |
| Passwords generated into `.env` | Strong, and nothing to type or remember | Choosing them yourself |

## Problems hit and fixes
- No real problems this time. `CREATE DATABASE` can't run inside a transaction, so that step
  uses an `autocommit` connection. The integration tests insert test rows and then roll back, so the
  database stays empty: the checker still shows 0 symbols after the tests.

## Side notes from this session
- **Which Ollama models are installed?** Run `ollama list` in a terminal. This laptop has
  `qwen2.5-coder:7b` (4.7 GB) and `qwen2.5-coder:1.5b`. In the Ollama desktop app, models are in the
  model picker of a chat window. The "Apps" screen only lists tools that *use* Ollama.
- **Using Claude:** possible as a third LLM provider (planned for M4, off by default). The Claude API is
  billed per token and **is not included** in a Claude.ai or Claude Code subscription, so it would
  stop the project being free.

## Next
M2: market data. Pick and vet an existing Indian-market MCP server, load the NSE symbol master into
`raw.symbols`, and write `ensure_data(symbol)` to fill `raw.daily_prices`.
