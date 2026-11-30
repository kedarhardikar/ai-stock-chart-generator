# 08. The first AI agent: the analyst

**Milestone:** M4   **Date:** 2026-11-21   **Status:** Done

## Goal
A chat agent that answers stock questions in plain English, using the tested code from M2/M3 as
tools. It **fixes its own SQL mistakes** (up to 3 tries), never invents numbers, and runs on
Groq, Ollama or Claude by changing one line in `.env`.

## What was built
- `src/dalalbot/llm.py`: `get_llm()` builds the chat model for the configured provider and switches on
  LangSmith tracing.
- `src/dalalbot/agents/tools.py`: 4 tools the agent can call:

  | Tool | Wraps | Used for |
  |---|---|---|
  | `find_stock(name)` | `resolve_symbol` (M2) | "infosys" → INFY |
  | `load_stock_data(symbols)` | `ensure_data` via our MCP server (M2) | makes sure prices are stored |
  | `analyze_stocks(symbols, start, end)` | `stock_summary` / `compare` (M3) | returns, risk, RSI, beta, correlation |
  | `run_sql(query)` | `run_readonly_query` (M3 guard) | everything else (highs, volumes, dates, monthly figures, …) |
- `src/dalalbot/agents/prompts.py`: the system prompt (short; the tool descriptions do most of the work).
- `src/dalalbot/agents/analyst.py`: the LangGraph graph with the repair loop and the give-up rule.
- `src/dalalbot/agents/cli.py`: terminal chat that prints every step the agent takes.
- `config.py`: a third provider `anthropic` (optional, paid). `.env.example` documents it.
- Tests: `test_analyst.py` (5 graph tests with a scripted fake LLM), `test_llm.py` (4),
  `test_agent_tools.py` (2 unit + 4 integration), `test_analyst_llm.py` (2 real-LLM tests).
- New packages: `langgraph` 1.2, `langchain` 1.5, `langchain-groq`, `langchain-ollama`, `langchain-anthropic`.

## The graph

```
                 ┌──────────┐  tool calls   ┌────────────┐
     START ────▶ │  agent   │ ────────────▶ │   tools    │
                 │  (LLM)   │ ◀──────────── │ (run them) │
                 └────┬─────┘   < 3 SQL     └─────┬──────┘
                      │ no tool calls   failures  │ 3 SQL failures in a row
                      ▼                           ▼
                     END ◀──────────────────  give_up
```
State = the conversation (`messages`) + `sql_failures` (consecutive failed `run_sql` calls; reset by
any successful query and by each new question).

## How to run / verify
```bash
uv run python scripts/db.py start                        # after a reboot
uv run python -m dalalbot.agents.cli                     # chat; type 'exit' to quit
uv run python -m dalalbot.agents.cli "Compare TCS and Infosys over the last 3 years"
uv run pytest                                            # 109 unit tests (no API calls)
uv run pytest -m integration                             # 29 tests (database)
uv run pytest -m llm                                     # 2 real Groq conversations (uses free quota)
```
Every run also appears in **LangSmith** (smith.langchain.com → project `dalalbot`), with each LLM call,
tool call, input and output.

### Two real conversations (Groq, gpt-oss-120b)

**"Compare TCS and Infosys over the last 3 years. Which one held up better?"**
```
  -> find_stock({'name': 'TCS'})
  -> find_stock({'name': 'Infosys'})
  -> load_stock_data({'symbols': ['TCS', 'INFY']})
  -> analyze_stocks({'symbols': ['TCS', 'INFY'], 'start_date': '2023-11-21', 'end_date': '2026-11-20'})
```
The answer table matched M3's tested numbers exactly (TCS −25.53%, INFY −15.30%, …).

**"What were Reliance's 3 biggest single-day percentage falls since 2015?"**: the repair loop, live:
```
  -> run_sql(SELECT ... LAG(adj_close) OVER (...) ... HAVING ...)
  <- run_sql: SQL ERROR: the database rejected the query: window functions are not allowed in HAVING...
  -> run_sql(WITH price_lag AS (SELECT ... LAG(adj_close) OVER ...) SELECT ...)
  <- run_sql: 3 rows: 2020-03-23 | 13.15, 2020-03-09 | 12.34, 2015-08-24 | 8.63
```
(March 2020 = the COVID crash; 24 Aug 2015 = the global "Black Monday" sell-off.)

## Switching the LLM
In `.env`, set `LLM_PROVIDER` to:

| Value | Model (change with `*_MODEL`) | Cost | Notes |
|---|---|---|---|
| `groq` (default) | `openai/gpt-oss-120b` | free tier | fast, good at tools and SQL |
| `ollama` | `qwen2.5-coder:7b` (already on this laptop) | free, offline | slower on CPU, weaker at multi-step tool use |
| `anthropic` | `claude-opus-5-5` | **paid per token** | strongest. Set to effort `medium`, with server-side refusal fallback on |

## Key concepts
- **Tool calling:** the LLM doesn't run anything. It replies "please call `run_sql` with this query",
  our graph runs it, and the result goes back as a `ToolMessage`. The LLM decides *what* to do;
  our code decides *how* and keeps it safe.
- **StateGraph:** nodes (functions) + edges (what runs next) + shared state. *Conditional* edges
  (`after_agent`, `after_tools`) look at the state to choose the next node. That's how the loop and
  the give-up rule work.
- **Cycles = self-correction:** agent → tools → agent is a loop. An error result is just more
  information the LLM reads on the next turn.
- **Bounded loops:** the cycle stops after 3 SQL failures in a row (give_up) and after 30 steps in
  total (`recursion_limit`), so a confused LLM can't burn your quota forever.
- **Testing an LLM app without an LLM:** `ScriptedLLM` replays fixed replies, so the graph's routing
  is tested exactly, offline and free. Real-LLM tests check *behaviour* (which tools were used, numbers
  match tool output), never exact wording.
- **Checkpointer:** saves the state after every step under a `thread_id`, which gives the agent memory
  between questions. M4 uses `InMemorySaver` (lost when you quit); M5 switches to Postgres.

## Decisions and why

| Decision | Why | Alternatives considered |
|---|---|---|
| Hand-built `StateGraph` (not `create_react_agent`) | You see every node and edge, and we can add the SQL-failure counter and give-up node | Prebuilt agent: less code, hides the loop |
| Tools return error *text* instead of raising | The LLM can read it and retry, which is what makes self-repair possible | Exceptions (would end the run) |
| Separate `analyze_stocks` and `run_sql` tools | Financial maths always comes from tested code; SQL handles open-ended questions | SQL only: the LLM would compute returns in SQL, error-prone |
| At most 40 SQL rows shown to the LLM | Protects the free token quota; the prompt says "aggregate in SQL" | Showing everything |
| temperature 0 (Groq, Ollama) | Same question → nearly the same answer; best for SQL and numbers | Default sampling |
| Today's date in the system prompt | So "last 3 years" becomes correct dates | Letting the LLM guess the date |
| Claude: no temperature, `effort: medium`, refusal fallback on | Opus 5.5 rejects sampling settings and uses effort instead; the fallback retries a safety refusal on another model rather than failing | — |

## Problems hit and fixes
- **LangChain's fake model can't use tools** (`bind_tools` isn't implemented), so the tests add a
  tiny `ScriptedLLM` subclass whose `bind_tools` returns itself.
- **`ChatAnthropic` has no `effort` argument.** Found by inspecting the class: it goes inside
  `output_config`. Checked before writing, not guessed.
- **Groq stores temperature 0 as 1e-08** (its API requires a positive value). The test was adjusted.
- **The LLM writes dates with non-breaking hyphens** (`2003‑04‑11`), so a test's date pattern didn't match.
  The real-LLM tests now normalise typographic dashes before checking. The answer itself was right
  (checked in the database: 276,615,040 shares on 2003-04-11).
- **Windows console encoding:** when output is piped, Python may not use UTF-8, so the CLI prints
  ASCII arrows (`->`, `<-`). In a normal PowerShell window, ₹ and other characters display fine.

## Next
M5: a multi-agent supervisor (data agent + analyst + viz agent), chat history saved in Postgres
(resume any conversation), and bahi-mcp plugged in for live quotes.
