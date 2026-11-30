# 09. The agent team: supervisor, workers, saved chats

**Milestone:** M5   **Date:** 2026-11-23   **Status:** Done

## Goal
Turn the single analyst into a **team**: a supervisor that routes each question to specialist
workers (data, analyst, viz). Chats are **saved in Postgres** so they can be resumed later, charts
are saved as files, and live quotes are available. It should stay robust on a free LLM tier.

## What was built
- `src/dalalbot/agents/worker.py`: M4's agent loop made reusable (every worker uses it). New: it recovers
  when the LLM calls a tool it doesn't have.
- `src/dalalbot/agents/team.py`: the supervisor graph (`build_team_graph`, `build_default_team`), the
  `Route` decision, the conversation transcript, and the chart-link helpers.
- `src/dalalbot/agents/chat.py`: terminal chat for the team, with saved conversations (`--thread`, `--list`,
  `/new`, `/threads`, `/resume`).
- `src/dalalbot/checkpoint.py`: `ThreadedPostgresSaver` + `open_checkpointer()` + `list_threads()`.
- `src/dalalbot/charts.py`: growth-of-₹100 / price / drawdown charts (Plotly), saved as `.html` + `.json`
  in `tmp/charts/`.
- `market_server.py`: a new `get_quote` tool (live, ~15-minute-delayed price).
- `agents/tools.py`: new `get_live_quote` and `make_chart` tools; tool sets per worker.
- `agents/prompts.py`: prompts for the supervisor, data, analyst, viz and responder.
- `llm.py` / `config.py`: `get_llm(fast=True)` (Groq `gpt-oss-20b`, Claude Haiku 5.5) for routing;
  Groq retries rate limits up to 6 times.
- Tests: `test_team.py` (13), `test_charts.py` (4), `test_team_integration.py` (4), `test_team_llm.py` (1).
- New packages: `langgraph-checkpoint-postgres`, `plotly`.

## The graph

```
                         ┌────────────────────┐
              ┌────────▶ │     supervisor     │ ──── finish ────┐
              │          │ (fast LLM, decides │                 ▼
              │          │  who works next)   │           ┌───────────┐
              │          └──┬───────┬───────┬─┘           │ responder │──▶ END
              │        data │analyst│   viz │             │ (writes   │
              │             ▼       ▼       ▼             │  answer)  │
              │         ┌──────┐┌───────┐┌─────┐          └───────────┘
              └──────── │ data ││analyst││ viz │   each worker = its own small agent
                        └──────┘└───────┘└─────┘   (worker.py) with only its own tools
```

| Worker | Tools | Job |
|---|---|---|
| data | `find_stock`, `load_stock_data`, `get_live_quote` | names → symbols, make sure prices are stored, live quotes |
| analyst | `analyze_stocks`, `run_sql` | every number (with the SQL repair loop from M4) |
| viz | `make_chart` | one chart file per request |

## How to run / verify
```bash
uv run python scripts/db.py start                         # after a reboot
uv run python -m dalalbot.agents.chat                     # new saved conversation
uv run python -m dalalbot.agents.chat --list              # saved conversations
uv run python -m dalalbot.agents.chat --thread demo-m5    # continue one (demo-m5 exists already)
uv run pytest                                             # 126 unit tests
uv run pytest -m integration                              # 33 tests (database + internet)
uv run pytest -m llm                                      # 3 real conversations (free quota)
```

### A real two-turn conversation (thread `demo-m5`)
**Turn 1**: "Compare HDFC Bank and ICICI Bank over the last 2 years and show me a chart"
```
[supervisor] -> data: ...       data -> find_stock, load_stock_data
[supervisor] -> analyst: ...    analyst -> analyze_stocks(2024-11-23 .. 2026-11-20)
[supervisor] -> viz: ...        viz -> make_chart  →  tmp/charts/...-HDFCBANK-ICICIBANK-....html
[supervisor] -> finish
dalalbot> ICICI +28.11% vs HDFC Bank −2.37% ... (table of numbers)
```
**Turn 2, after restarting the program**: "How did Axis Bank do over the same period, compared with those two?"
The saved history was loaded, "the same period" was resolved to the same dates, and the answer compared all three
(Axis +25.30%).

## Key concepts
- **Supervisor pattern:** one LLM only *decides* (who next + what task); workers *do*. Each worker gets
  only the tools for its job, so it has fewer ways to go wrong.
- **Private scratchpads:** a worker's tool calls stay inside it; only its short report joins the
  shared conversation. The supervisor reads a compact transcript, not pages of raw tool output.
- **Structured output:** the router must return a `Route` object (`question_needs_numbers`, `next`, `task`).
  We use **JSON-schema mode**, where the provider constrains the reply to that JSON.
- **"The LLM judges, the code enforces":** the router *says* whether the question needs numbers;
  *code* refuses to finish such a question without an analyst report.
- **Checkpointing:** after every step, the whole state is saved in Postgres under a `thread_id`.
  Same thread id later = conversation continues, even after a restart.
- **Graceful degradation:** a failing worker becomes a "FAILED" report, a broken routing decision becomes
  "finish", and loops are capped (6 supervisor hops, 30 steps per worker). The user always gets an answer.

## Decisions and why

| Decision | Why | Alternatives considered |
|---|---|---|
| Hand-built supervisor graph | Every routing rule is visible and testable | `langgraph-supervisor` package (less code, more magic) |
| Fast model (`gpt-oss-20b`) routes, big model (`120b`) works and answers | Routing is easy; saves quota and time | One model everywhere |
| Workers report to a shared transcript; tool calls stay private | Small supervisor inputs (free-tier token limits) | Sharing every message |
| Earlier turns: question + final answer only | Context for follow-ups without re-sending old reports | Full history (grows fast) |
| Separate responder writes the final answer | One clear voice, and it is told to use only the reports | Supervisor answering itself |
| **Chart links added by code, never by the LLM** | The LLM invented a chart path once (see below) | Trusting the model to copy paths |
| `ThreadedPostgresSaver` (sync saver in a thread) | Windows: async psycopg and subprocess-based MCP need different event loops | `AsyncPostgresSaver` (fails on Windows here); SQLite (we already have Postgres) |
| Own `get_quote` instead of bahi-mcp | bahi-mcp 0.3.0 hangs on quotes as an MCP server here (works when called directly) | Keep debugging a third-party server |
| Plotly charts saved as HTML + JSON | HTML = a link you can open now; JSON = what the React UI (M7) will render | PNG images (not interactive) |

## Problems hit and fixes
1. **Windows event-loop conflict.** psycopg's async mode refuses Windows' default loop, while MCP
   stdio servers (subprocesses) need it. **Fix:** the sync `PostgresSaver`, with its calls run in a
   background thread (`asyncio.to_thread`).
2. **bahi-mcp hangs.** It installs and lists its 22 tools in 3 seconds, but its quote tool never answers
   over MCP here. The same yfinance call works directly and inside our own MCP server, so the problem is
   specific to bahi. **Fix:** a small `get_quote` tool in our own server. (Also learned: on Windows, pass
   the **full path** to `uvx`, or the subprocess may not start.)
3. **Tool the worker doesn't have.** The data agent's LLM tried to call `run_sql`; Groq rejected the reply
   (400 `tool_use_failed`) and the whole chat crashed. **Fix:** the worker tells the LLM its real tools and
   retries (max 2), and a still-failing worker becomes a "FAILED" report instead of a crash.
4. **A made-up chart path.** In a turn with no chart, the final answer contained a plausible but
   non-existent `.html` path, adapted from the previous turn's chart. **Fix:** the responder may not write
   paths; any `.html` line it writes is removed; real links for charts made *this turn* are appended by code.
   Unit test: `test_invented_chart_path_is_removed`.
5. **Routing stopped too early.** 1 in 3 runs finished after the chart, without numbers. A prompt checklist
   alone wasn't enough. **Fix:** `question_needs_numbers` in `Route` + a code rule.
6. **Routing answered in prose.** The routing model sometimes wrote the whole answer instead of filling
   in `Route`, and Groq rejected that (400). **Fix:** JSON-schema mode + one retry + a fallback to "finish".
   The real-LLM team test then passed 3 out of 3, about 2–3x faster.
7. **Unnecessary live quotes, and a "price" chart for a comparison.** Fixed in the prompts: quotes only when
   asked; "growth" charts for comparisons.

## Not in M5 (moved)
- **Summarising long chats** (your "summarise history after a limit" + button) moves to **M6**, together
  with the `/summarize` API endpoint and the UI button that triggers it.

## Next
M6: the FastAPI backend: chat over Server-Sent Events (streaming each step), thread list/history
endpoints, chart files, and conversation summarising.
