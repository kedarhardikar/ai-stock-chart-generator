# dalalbot: Architecture Blueprint (v1 draft)

A chatbot for Indian stock analytics. You ask in plain English ("How did TCS do against
Infosys over 3 years?"). It fetches NSE end-of-day data, analyses it correctly, draws a
chart in the chat and, when you click **Save**, creates a real chart in Apache Superset
and hands you a link you can open and check.

Everything runs locally and costs nothing.

---

## 1. Decisions at a glance

| Topic | Decision | Why |
|---|---|---|
| Containers | **Docker Desktop (WSL2 backend)** runs only Superset and the Superset MCP server | Superset does not run natively on Windows |
| Python app | Runs on Windows in a project-local `uv` venv (`.venv/`), Python 3.12 | Nothing is installed globally |
| Database (A5) | **dalalbot's own private PostgreSQL 18 server** (`scripts/db.py`: the installed Postgres programs, but its own data folder in `C:\Users\<you>\.dalalbot`, its own port 5433 and its own password). **Two databases**: `market` (prices) and `agent` (chat checkpoints). Superset keeps its own metadata in SQLite inside its Docker volume (M8 decision, docs/16). The Superset container reads `market` as the read-only login via `host.docker.internal` (no `pg_hba` change was needed) | DuckDB allows only one writer, so it would lock while Superset reads. TimescaleDB adds nothing for daily bars |
| Market data | **NSE EOD via yfinance** (`RELIANCE.NS`) through an **existing community MCP server** (chosen in M2 after reading its code), plus our own symbol master | Free, no API key. Swappable later |
| Indicators (B6) | **Computed by us** in plain Python (pandas) and unit-tested | Saves API calls, gives correct and testable numbers |
| LLM (C1) | **Groq free tier as primary**, **Ollama as offline fallback**. Switched with one line in `.env` | See §4 |
| Orchestration | **LangGraph `StateGraph`, hand-built supervisor + 3 specialist agents** | Multi-agent, as requested |
| Superset access | **Superset 6.1's built-in MCP server** (`superset mcp run`, port 5008), called with the plain `mcp` client from `superset.py` (docs/16) | Official, maintained |
| Persistence | Postgres checkpointer (`ThreadedPostgresSaver`: the sync saver run in a thread, because async psycopg and MCP subprocesses need different event loops on Windows), one thread per conversation | Resume chats and time-travel |
| Observability | **LangSmith free tier** (2 env vars) | Zero-code tracing for LangGraph. Fully local alternative: Arize Phoenix container |
| Serving (C4) | **FastAPI backend** (port 8000) runs the graph and streams to the browser over **Server-Sent Events (SSE)**. `langgraph dev` + Studio stays available for visual debugging | React needs an API to talk to. SSE is one-way streaming, simpler than WebSockets |
| UI | **React + TypeScript (Vite)**, Tailwind CSS, `react-plotly.js` for inline charts. Chat with streaming tokens and agent-step badges, threads sidebar, Save → Superset link, approve/reject cards for HITL | The industry-standard frontend stack, still small enough to follow |
| Tests | Python: `pytest` with three tiers: `unit` (default, offline), `integration` (needs Postgres/Superset), `llm` (spends free LLM quota). Frontend: **Vitest + React Testing Library** | Fast by default, real when asked |

---

## 2. Your open questions, answered

**B2/B4: Is "on-demand" right?** Yes, a chatbot should fetch what you ask about. But
pure on-demand misses four things, which v1 adds:

1. **Symbol master.** "Reliance" or "HDFC bank" must resolve to `RELIANCE.NS` / `HDFCBANK.NS`.
   We load NSE's official equity list (free CSV) into Postgres once. Without it the LLM guesses
   tickers.
2. **Cache-then-top-up.** The first ask for a ticker backfills its full daily history into
   Postgres, once. Later asks only fetch the missing days. That is fast and kind to Yahoo.
3. **Adjusted prices.** Splits and bonuses distort long charts. We store both `close` and
   `adj_close`, and analysis uses `adj_close`.
4. **Benchmarks.** "Did it beat the market?" needs NIFTY 50 (`^NSEI`). We pre-seed the index
   plus a small NIFTY 50 watchlist so demos and tests are instant.

**B8: Ingestion.** It's a hybrid: on-demand fill plus an optional `scripts/seed.py`. No scheduler in v1.

> **Important design point:** price rows must **never pass through the LLM**. Ten years of bars
> is thousands of tokens and would burn the Groq quota in one question. The data agent calls an
> `ensure_data(symbol)` tool. Our Python code calls the market MCP server, writes rows to Postgres
> and returns only a one-line summary to the LLM.

**C5: SQL safety.** The design follows what you asked for ("ask me, and explain why"):
- The agent's DB user is **read-only** on the `market` DB.
- Every SQL statement passes a **guard** (`sqlglot`): SELECT-only, a single statement, a
  `LIMIT` enforced, and a 10 s timeout.
- If the agent wants a **derived view** (e.g. a "monthly returns" dataset for Superset), it calls
  `propose_view(sql, reason)`. That **pauses the graph (HITL `interrupt`)** and shows you the SQL
  and its reason. You can approve, reject, or reply with a question. Approved views live only in a
  `scratch` schema.

**C6: Correct analysis.** The LLM **never does arithmetic**. SQL fetches data, and returns,
volatility, drawdown, CAGR, correlation, SMA/EMA/RSI, beta and so on are **pre-written, unit-tested
Python functions** the agent calls as tools. Free-form code execution can come later.

---

## 3. The agent graph

```
                 ┌────────────────────────────┐
  user ─────────▶│ summarize_if_long (memory) │
                 └─────────────┬──────────────┘
                               ▼
                       ┌──────────────┐  structured output: next = data | analyst | viz | respond
             ┌────────▶│  supervisor  │──────────────────────────────────────────┐
             │         └──────┬───────┘                                          │
             │       ┌────────┼─────────────┐                                    ▼
             │       ▼        ▼             ▼                              ┌───────────┐
             │  ┌────────┐ ┌─────────┐ ┌─────────┐                         │ responder │──▶ user
             │  │ data   │ │ analyst │ │  viz    │                         └───────────┘
             │  │ agent  │ │ agent   │ │ agent   │
             │  └───┬────┘ └───┬─────┘ └───┬─────┘
             │      │          │ ↺ SQL     │ ↺ chart-spec
             │      │          │  repair   │  repair
             └──────┴──────────┴───────────┘
```

| Agent | Tools | Self-correction loop |
|---|---|---|
| **data** | `resolve_symbol`, `ensure_data` (market MCP → Postgres), `data_status` | Unknown symbol → fuzzy-search the symbol master → ask the user to pick |
| **analyst** | `run_sql` (guarded, read-only), analytics functions, `propose_view` (HITL) | SQL error or guard rejection → error fed back → retry (max 3) |
| **viz** | `make_chart` (14 recipes: candlestick, RSI, MACD, Bollinger, heatmaps...) and `make_sql_chart` (guarded SELECT + chart spec); each chart stores its `spec` (docs/15). **Save to Superset** is plain code, not this agent: the stored spec → Superset MCP (dataset → chart) → link (docs/16) | Superset off or refusing → one clear message, no retry |
| **supervisor** | none (routing only, Pydantic structured output) | Hard cap of 8 hops per question |

**Shared state:** messages, resolved symbols, last query result (stored as a reference, not raw rows), chart spec,
Superset link, error counters and a running summary.

**Nice-to-haves, added in M8:** `Send` fan-out (5 tickers fetched in parallel), HITL on Save and on
large backfills, a golden-question eval suite.

**Memory (your item 6):** checkpoints are kept per conversation thread. When a thread passes a
token threshold, older turns are folded into a running summary. The UI has **New chat** and
**Summarize now** buttons, plus a sidebar for reopening old threads.

---

## 4. LLM choice

Your machine has 15.5 GB RAM, integrated graphics and no GPU. The smallest Ollama models
(3–4B) run on CPU, but slowly, and they are unreliable at multi-agent tool calling and SQL.
So:

- **Primary: Groq free tier** (no card needed). It is fast and strong at tool calling (e.g. a 70B-class or
  `gpt-oss` model). Limits are roughly 30 requests/min with daily token caps, which is fine for a single user if
  rows never reach the LLM (see above).
- **Optional: Claude** via the Anthropic API (`claude-opus-5-5`), added as a third provider in M4.
  It's the strongest option, but **API usage is pay-per-token and separate from a Claude.ai / Claude Code
  subscription**, so it stays off by default to keep the project free.
- **Fallback: Ollama `qwen2.5-coder:7b`** (already on this laptop) for offline work and for running the `llm` test tier without
  using quota.
- **Switching:** `init_chat_model` reads `LLM_PROVIDER` and `LLM_MODEL` from `.env`. Each agent can
  use its own model (e.g. a small one for the supervisor, a big one for the analyst). Groq rotates
  models, so model names live in `.env`, never in code.

---

## 5. Folder structure

```
dalalbot/
├── README.md                 how to run everything (copy-paste commands)
├── ARCHITECTURE.md           this file
├── pyproject.toml            dependencies (uv)
├── .env.example              copy to .env, fill in keys
├── superset/              (M8, docs/16)
│   ├── docker-compose.yml    superset + superset-mcp (Postgres runs outside Docker)
│   ├── Dockerfile            superset 6.1 + fastmcp + psycopg2
│   └── superset_config.py
├── sql/
│   ├── market_schema.sql     tables + views of the market DB
│   └── market_grants.sql     read-only permissions (run by scripts/init_db.py)
├── src/dalalbot/
│   ├── config.py             reads .env (pydantic-settings)
│   ├── llm.py                get_llm("analyst") → switchable model
│   ├── db.py                 Postgres connections
│   ├── sql_guard.py          SELECT-only / LIMIT / timeout checks
│   ├── market_server.py      our own market-data MCP server (FastMCP, stdio)
│   ├── mcp_clients.py        market MCP connection
│   ├── superset.py           Save to Superset: data → MCP create_virtual_dataset → generate_chart
│   ├── superset_export.py    chart spec → Superset rows + chart config
│   ├── data/                 symbols.py, ingest.py
│   ├── analytics/            prices, returns, risk, indicators, summary (pure functions)
│   ├── agents/               team.py (supervisor graph), worker.py, tools.py, prompts.py,
│   │                         memory.py (summaries), events.py (stream → events), chat.py, cli.py
│   └── api/                  main.py (FastAPI app), routes.py, schemas.py
├── web/                      React frontend (Vite + TypeScript)
│   ├── package.json
│   ├── install-deps.mjs      installs npm packages outside OneDrive, links node_modules
│   └── src/
│       ├── App.tsx
│       ├── api.ts            all calls to the backend in one place
│       ├── sse.ts            reads the SSE stream of a POST
│       ├── chatState.ts      the chat state reducer (one pure function)
│       ├── useChat.ts        the hook that connects screen and backend
│       └── components/       ChatWindow, MessageView, StepList, ChartCard,
│                             ThreadSidebar (ApprovalCard comes in M9)
├── scripts/
│   ├── check_setup.py        "is everything running?" with green/red output
│   └── seed.py               load symbol master + NIFTY 50
├── tests/                    mirrors src/: test_sql_guard.py, test_returns.py, ...
│   └── evals/golden.yaml     golden questions (M8)
└── tmp/                      scratch files (git-ignored)
```

Test commands:
```bash
uv run pytest                      # unit tests: offline, seconds
uv run pytest -m integration       # needs Postgres (and Superset from M8)
uv run pytest -m llm               # real LLM calls (uses free quota)
cd web && npm test                 # frontend tests (Vitest, happy-dom)
```

Running the app (two terminals):
```bash
uv run python -m dalalbot.api                     # backend  → localhost:8000 (not uvicorn --reload: breaks MCP on Windows)
cd web && npm run dev                             # frontend → localhost:5173
```

API endpoints (v1):

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/threads` | start a new chat |
| `GET` | `/threads` | list chats for the sidebar |
| `GET` | `/threads/{id}/messages` | reload an old chat |
| `POST` | `/threads/{id}/chat` | send a message; the response is an SSE stream of tokens, agent steps and chart specs |
| `POST` | `/threads/{id}/resume` | answer a HITL pause (approve / reject / question). **M9** |
| `POST` | `/threads/{id}/summarize` | the **Summarize now** button |
| `POST` | `/charts/save` | re-create a chart in Superset from its spec and return the link; 503 + message if Superset is off. **M8** |
| `GET` | `/charts/files/<name>` | chart `.html` / `.json` files (added in M6) |
| `GET` | `/health` | status + which LLM is in use (added in M6) |

---

## 6. Milestones

Each milestone is small, ends with passing tests, and leaves something you can run.

| # | Milestone | You can run | Tests |
|---|---|---|---|
| **M0** ✅ | Project skeleton: uv, config, `.env`, `check_setup.py` | `uv run python scripts/check_setup.py` | config loads; missing key gives a clear error |
| **M1** ✅ | Database: `scripts/init_db.py` creates the `market` + `agent` DBs, app + read-only logins, schemas and tables (Superset uses its own SQLite, see M8) | `check_setup.py` shows Databases green | integration: app can write, reader can't write/create/drop, time limit, no access to chat DB |
| **M2** ✅ | Market data: vetted existing MCP servers (too limited for loading), built our own FastMCP `market_server.py`, symbol master, `ensure_data`, NIFTY 50 seed | `uv run python -m dalalbot.data.ingest TCS` | unit: symbol resolution, idempotent upsert with fake rows. integration: real fetch of one ticker |
| **M3** ✅ | Analytics + SQL guard (no LLM yet) | functions in a REPL | unit: hand-calculated returns/drawdown/RSI; guard blocks DROP/UPDATE/multi-statement |
| **M4** ✅ | First agent: analyst alone in the terminal, SQL repair loop, LLM switching | `uv run python -m dalalbot.agents.cli` | unit: a fake LLM emits bad SQL, the graph repairs it in ≤3 tries. llm: one smoke question |
| **M5** ✅ | Multi-agent supervisor (data / analyst / viz) + Postgres-saved chats + charts to `tmp/charts` + live quotes (own `get_quote`; bahi-mcp dropped: it hangs as an MCP server here) | `uv run python -m dalalbot.agents.chat --thread …` | unit: routing with a scripted router, resume, hop cap, invented chart paths removed |
| **M6** ✅ | FastAPI backend: the endpoints above (except `resume` → M9 and `charts/save` → M8), SSE streaming, **conversation summarising** (moved from M5) | `uv run python -m dalalbot.api` then open `localhost:8000/docs` | pytest + httpx: each endpoint with a fake graph, SSE events arrive in order |
| **M7** ✅ | React UI: chat streaming, threads sidebar, inline Plotly, New chat / Summarize (packages installed outside OneDrive by `web/install-deps.mjs`) | `npm run dev` → `localhost:5173` | Vitest: components render, the stream parser handles tokens/steps/charts |
| **M8 Part A** ✅ | Generated DATA_SCOPE (all tables/columns), `technical_indicators` tool, 14 chart recipes + SQL charts with stored specs, multi-panel charts in the UI (docs/15) | ask for a candlestick / MACD / heatmap in the app | unit: recipes, spec checks, guard on the SQL chart path; llm: RSI+MACD question, NOT AVAILABLE |
| **M8** ✅ | Superset 6.1 in Docker + its MCP server; **Save to Superset** on each chart rebuilds it from its stored spec (no LLM) and returns the link; Superset off → clear message (docs/16) | `scripts/superset.py up`, click **Save to Superset**, open the link | unit: spec → rows + config for every chart type, fake MCP, Superset off → 503; integration: real save of a recipe and a SQL chart |
| **M9** | Nice-to-haves: HITL interrupts (ApprovalCard in the UI), `Send` fan-out, golden evals | | eval score report |
| **M10** (part ✅) | README polish, `git init`, push to a new GitHub repo (pushed 2026-11-30: github.com/kedarhardikar/ai-stock-chart-generator) | | |

**Future milestones (optional, after M10):**

| # | Milestone | You can run | Tests |
|---|---|---|---|
| **M11** | **Mutual fund holdings:** load the free monthly portfolio disclosures (AMFI and each fund house's Excel files), a stock → sector map, new `raw.mf_holdings` + `analytics.mf_sector_flows` tables, a `load_mf_data` tool. Answers "which sectors did equity funds buy in the last 2 months". | `uv run python -m dalalbot.data.mf_ingest 2026-10` | unit: parse sample Excel files from 2–3 fund houses, month-on-month change maths. integration: one real month loads |

Superset moved to M8, so **M0–M7 don't need Docker at all**: you get a working React chatbot
with inline charts first, and Superset is added at the end.

---

## 7. What you need to do (I can't do these for you)

1. ~~PostgreSQL~~ Done: dalalbot's own server, created by `scripts/db.py init`. **Before M8:** install Docker Desktop (free for personal
   use, WSL2 backend), capped at about 4 GB RAM in Settings → Resources. It's only needed for Superset.
2. **Create a free Groq API key** at console.groq.com.
3. **Create a free LangSmith account** and API key (or choose local Phoenix instead).
4. Keys go only in `dalalbot/.env`, which is git-ignored and never committed.

## 8. Caveats

- yfinance is **unofficial**, meant for personal and research use, and can break or rate-limit. BSE history
  is thin, so v1 is NSE-only.
- This tool gives analysis, **not investment advice**.
