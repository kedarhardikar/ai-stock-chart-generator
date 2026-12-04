# 16. Superset in Docker, and "Save to Superset" on every chart

**Milestone:** M8 (Part B)   **Date:** 2026-12-04   **Status:** Done

## Goal
Run Apache Superset 6.1 and its MCP server in Docker, and give each chart in the chat a
**Save to Superset** button. The button creates the same chart in Superset from the chart's stored
spec (docs/15) and returns a link to it. With Docker or Superset off, everything else keeps working
and Save shows a clear message.

## What was built
- **Superset in Docker** (`superset/`):
  - `Dockerfile`: `apache/superset:6.1.0` plus the two packages the lean image lacks. These are
    `fastmcp` (the MCP server) and `psycopg2-binary` (to reach Postgres).
  - `superset_config.py`: secret key from `.env`. Superset's own records (users, charts) go in
    SQLite inside a Docker volume. The MCP server runs without JWT, acting as the `admin` user.
    Links point at `http://localhost:8088`.
  - `docker-compose.yml`: three containers.
    - `superset-init` runs once. It upgrades the tables, creates or updates the admin login, and
      connects Superset to the market database as the **read-only** login.
    - `superset` is the web app on 8088.
    - `superset-mcp` is the MCP server on 5008, with its own healthcheck.
    - Both ports are bound to `127.0.0.1` only.
- `scripts/superset.py`: `setup`, `up`, `down`, `status` and `logs`. On first use it generates
  `SUPERSET_SECRET_KEY` and `SUPERSET_ADMIN_PASSWORD` into `.env`.
- `src/dalalbot/superset_export.py` (pure functions, no database or Superset): turns a chart spec into
  what Superset needs.
  - `recipe_export(spec, frames)` rebuilds the figure with the same recipe code the chat uses and
    reads the rows out of it, so Superset shows the same numbers.
  - `sql_export(spec)` uses the stored SQL, checked by `sql_guard` again.
  - Both return a chart config for the MCP tool `generate_chart`.
- `src/dalalbot/superset.py`:
  - `prepare(chart)`: for SQL charts, the dataset is the stored query. For recipe charts, the rows
    are written to `scratch.superset_<chart id>` as the app login.
  - `save_to_superset(chart)`: checks that Superset is up, then calls `list_databases`,
    `create_virtual_dataset` and `generate_chart(save_chart=True)` over MCP, and returns the link.
  - `SupersetError`: every failure becomes one plain sentence.
- API: `POST /charts/save` takes `{id, title, spec}` and returns `{url, note}`. If Superset is off or
  refuses, it returns **503** with the message as `detail`.
- Web: `ChartCard` has a **Save to Superset** button for charts that have a spec. When the save works,
  it shows "Saved in Superset: open it there ↗" plus a note if the Superset version differs. When it
  fails, it shows the message, and the button stays so you can retry.
- `schema_doc.py` hides `scratch.superset_*` tables from the AI's schema text, because they are
  copies of chart data, not data to ask about.
- Tests: `tests/test_superset.py` (37 unit tests and 3 integration tests) and 3 new web tests in
  `components.test.tsx`.

## How to run / verify
```bash
uv run python scripts/db.py start          # Postgres (after a reboot)
# start Docker Desktop, then:
uv run python scripts/superset.py up       # first time builds the image (~2 GB download)
uv run python scripts/superset.py status   # both "running"; docker shows both containers (healthy)
uv run python -m dalalbot.api              # terminal 1
cd web && npm run dev                      # terminal 2, open http://localhost:5173
```
1. Ask for a chart, for example "Show a correlation heatmap of TCS, INFY and WIPRO for 2024".
2. Click **Save to Superset**. A link appears.
3. Open it and sign in as `admin`, with the password `SUPERSET_ADMIN_PASSWORD` from `.env`.
4. Run `uv run python scripts/superset.py down` and click Save on another chart. You should see:
   *"Superset is not running, so the chart was not saved there. Start Docker Desktop, then run:
   uv run python scripts/superset.py up"*. The chat, charts and API keep working.

Tests: `uv run pytest`, `uv run pytest -m integration` (the Superset ones skip themselves when
Superset is off), and `cd web && npm test`.

## Key concepts
- **Superset's MCP server (6.1)** is part of Superset itself: `superset mcp run`. We read its code
  inside the image (`superset/mcp_service`) before writing ours. By default it lists only four meta
  tools: `get_instance_info`, `health_check`, `search_tools` and `call_tool`. Real tools are run
  through `call_tool` as `{"name": "generate_chart", "arguments": {"request": {...}}}`.
- **Virtual dataset**: a Superset dataset defined by a SQL query instead of a table. Every saved
  chart gets its own, named `dalalbot <chart id> <time>`.
- **Why recipe charts need a table**: indicators such as RSI and MACD are computed in Python, not
  in SQL. The rows are written once to `scratch`, and Superset reads them with a plain `SELECT`.
- **No new access was needed**:
  - The app login already owns `scratch`.
  - The reader login already gets SELECT on new `scratch` tables through the default privileges in
    `sql/market_grants.sql`.
  - Superset connects as the reader login, so it cannot write anything, and its connection was
    tested: writes are refused.
  - `pg_hba.conf` already accepted the Docker connection.

## How each chart looks in Superset
Superset 6.1's MCP chart types are `xy` (line/bar/area/scatter), `mixed_timeseries` (two y axes),
`pivot_table`, `table`, `pie`, `big_number` and `handlebars`. There is no candlestick, heatmap or
histogram, so those become the nearest equivalent, and the note under the link says which:

| dalalbot chart | In Superset |
|---|---|
| growth, price, drawdown, moving averages, Bollinger, rolling volatility, multi-stock RSI | line chart, one line per series |
| candlestick (+ volume) | close-price line, volume bars on the right axis |
| RSI (one stock) | price line, RSI on the right axis (one panel instead of two) |
| MACD | MACD + signal lines, histogram bars on the right axis |
| return histogram | bar chart of the same bins |
| monthly returns (one stock) / correlation heatmap / SQL heatmap | pivot table |
| monthly returns (several stocks) | bar chart by month |
| risk vs return | scatter |
| volume | volume bars, average line on the right axis |
| SQL line/bar/area/scatter | the same kind |
| SQL histogram | bar chart of 30 equal bins (binned in SQL with `width_bucket`) |

## Decisions and why
| Decision | Why | Alternatives considered |
|---|---|---|
| Save is plain code from the stored spec, with no LLM | The spec already says exactly what to draw, so the result is the same every time, costs no LLM quota, and has nothing to "repair". | A viz agent that writes the Superset payload and retries on errors (the original plan) |
| Superset's records in SQLite in a Docker volume | One user. No new database, login or `pg_hba` change on our Postgres. | A `superset` database on dalalbot's Postgres (the original plan) |
| Recipe rows in `scratch.superset_*`, written by the app login | Needs no new permissions. One table per chart, replaced if saved again. | A new schema (needs new grants), or sending rows inside the SQL (too big) |
| Plain `mcp` client in `superset.py` | Only this code talks to Superset, not an agent | `langchain-mcp-adapters` |
| MCP without JWT auth, ports on `127.0.0.1` | The documented local-development setup. Nothing outside this PC can reach it. | JWT keys (more setup for one user) |
| The browser sends the spec it already has | The API stays stateless; the spec is checked again on the server (recipe validation, `sql_guard`) | Looking the chart up in the saved chat |

## Problems hit and fixes
- **C: filled up during the image download** (I/O error, corrupted image layers). Docker's data was
  moved to `D:\DockerData`. This took `wsl --unregister docker-desktop`, because WSL kept the old path.
  The broken image was removed and pulled again.
- **The lean 6.1 image has no `fastmcp` or Postgres driver**, so `superset mcp run` failed. Fixed
  with our small `Dockerfile`.
- **Compose could not parse `${VAR:?hint: text}`**: the `:` in the hint broke the YAML. The values are
  now quoted and the hint has no colon.
- **The MCP container showed "unhealthy"**, because the image's healthcheck checks port 8088 (the web
  app). The MCP service now has its own check, on port 5008.
- **Charts made through MCP have no saved "query context"**, so Superset's
  `GET /api/v1/chart/{id}/data` refuses them. Opening them in Explore or on a dashboard works,
  because those build the query from the chart's settings. The data was checked with the MCP tool
  `get_chart_data` for all 17 chart types.
- The `streamablehttp_client` name is deprecated in the installed `mcp`; we use `streamable_http_client`.

## Next
- M9: HITL approve/reject cards (also for Save), and `scratch` views proposed by the AI.
- Test charts from development (`pytest: ...`, `test ...`) remain in Superset. 6.1's MCP has no
  delete tool, so remove them in Superset's Charts and Datasets pages if you like.
