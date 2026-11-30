# 12. The web API: FastAPI, streaming chat, conversation summaries

**Milestone:** M6   **Date:** 2026-11-27   **Status:** Done

## Goal
Put the agent team behind a **web API** so the React UI (M7) can use it: ask a question and watch every
step arrive live (Server-Sent Events), list and reload saved chats, open charts by URL. Also: long chats
are **folded into a running summary** automatically, and a **Summarize now** endpoint does it on request.

## What was built
- `src/dalalbot/api/main.py`: the FastAPI app. On startup it opens the Postgres checkpointer and builds
  the team once. `create_app(graph=...)` lets tests pass a fake team. Serves chart files, allows the
  React dev server (CORS).
- `src/dalalbot/api/routes.py`: the endpoints (table below).
- `src/dalalbot/api/schemas.py`: request/response shapes (shown at `/docs`).
- `src/dalalbot/api/__main__.py`: `python -m dalalbot.api` starts the server.
- `src/dalalbot/agents/events.py`: translates LangGraph's raw stream into simple events, **used by both
  the API and the terminal chat** (chat.py got shorter).
- `src/dalalbot/agents/memory.py`: when to fold turns into the summary, the summary LLM call, and
  `summarize_thread` for the button.
- `agents/team.py`: a new `memory` node before the supervisor; `summary` + `summarized_upto` in the state;
  the transcript shows the summary instead of the folded turns.
- `agents/prompts.py`: `SUMMARY_PROMPT`; the responder now describes what dalalbot can do when asked.
- Tests: `test_api.py` (14), `test_memory.py` (10). New packages: `fastapi`, `uvicorn`.

| Method | Path | What it does |
|---|---|---|
| `GET` | `/health` | `{"status": "ok", "llm": "groq / openai/gpt-oss-120b"}` |
| `POST` | `/threads` | a new chat id (nothing is saved until the first question) |
| `GET` | `/threads` | saved chats, newest first, titled by their first question |
| `GET` | `/threads/{id}/messages` | a saved chat: questions, answers (with their charts) and the summary |
| `POST` | `/threads/{id}/chat` | body `{"message": "..."}`; the reply is an **SSE stream** (below) |
| `POST` | `/threads/{id}/summarize` | **Summarize now**: fold every finished turn into the summary |
| `GET` | `/charts/files/<name>` | the chart `.html` (open it) and `.json` (the UI draws it) |

Not yet: `/threads/{id}/resume` (human-in-the-loop, **M9**) and `/charts/save` (Superset, **M8**).

### The events of one answer
```
thread       {"thread_id": "m6-demo"}
route        {"next": "data", "task": "Load daily prices for IRCTC and NIFTY 50 ..."}
tool_call    {"worker": "data", "tool": "load_stock_data", "args": {"symbols": ["IRCTC", "NIFTY50"]}}
tool_result  {"worker": "data", "tool": "load_stock_data", "text": "IRCTC: 1763 trading days stored ..."}
report       {"worker": "data", "text": "..."}
route        {"next": "analyst", ...}   ... tool_call / tool_result / report ...
route        {"next": "viz", ...}       ... report
chart        {"title": "IRCTC, NIFTY50: growth", "html_url": "/charts/files/...html", "json_url": "...json"}
route        {"next": "finish", "task": ""}
token        {"text": "IRCTC"}   token {"text": " fell"} ...   (the answer, as it is written)
answer       {"text": "...final, cleaned-up answer...", "charts": [...]}
done         {}
```
If something breaks mid-way: `error {"message": "..."}` then `done`. A `summary` event appears when
older turns were just folded.

## How to run / verify
```bash
uv run python scripts/db.py start      # after a reboot
uv run python -m dalalbot.api          # then open http://localhost:8000/docs
```
At `/docs` every endpoint has a **Try it out** button. Or from a second PowerShell window (`curl.exe`, because plain `curl` in Windows PowerShell is a
different command; `-N` = show the stream live; the question is piped in because Windows PowerShell
mangles quotes inside command arguments):
```powershell
'{"message":"How did TCS do over the last year?"}' | curl.exe -N -X POST localhost:8000/threads/my-test/chat -H "Content-Type: application/json" --data-binary '@-'
curl.exe localhost:8000/threads
curl.exe localhost:8000/threads/my-test/messages
curl.exe -X POST localhost:8000/threads/my-test/summarize
```
Tests: `uv run pytest` gives 156 passed; `-m integration` 33; `-m llm` 4.

**Checked for real** (thread `m6-demo`): "How did IRCTC do against NIFTY 50 over the last year? Show a chart."
IRCTC wasn't stored yet, so 1,763 days were downloaded through the MCP server, then analysed and charted.
378 answer tokens streamed; the chart URL returned the page; Summarize now produced an accurate
summary (IRCTC −33.53% vs NIFTY 50 −1.26%).

## Key concepts
- **Server-Sent Events (SSE):** one HTTP response that stays open; the server writes
  `event: <name>` + `data: <json>` blocks as things happen. One-way (server → browser), which is all a
  chat needs, and simpler than WebSockets. FastAPI 0.165 supports it directly (`EventSourceResponse`).
- **Two stream modes at once:** `updates` (what each node returned: decisions, reports, charts) and
  `messages` (LLM text token by token; we keep only the responder's).
- **`token` vs `answer`:** tokens are the raw text as it's written; `answer` is the final text after the
  code removed invented file paths and added real chart links. The UI shows tokens live, then swaps in `answer`.
- **Running summary:** nothing is deleted. All messages stay saved (the UI can show the whole chat), but
  the LLMs see `summary` + the turns after `summarized_upto`. When 4 earlier turns aren't summarised yet,
  the oldest are folded so that 2 stay word for word.
- **Dependency injection for tests:** the app reads the team from `app.state`; tests put a fake team
  there, so API tests need no LLM, database or internet.

## Decisions and why
| Decision | Why | Alternatives considered |
|---|---|---|
| Start with `python -m dalalbot.api`, never `uvicorn --reload` | With `--reload`, uvicorn uses the Windows event loop that can't start subprocesses, and the MCP market server is one | `--reload` (loading prices would fail); a custom loop setting |
| One `events.py` translator for API **and** terminal chat | The tricky stream-reading code lives in one tested place | Two copies that drift apart |
| Keep every message, summarise only what the LLM sees | The UI can still show the full chat; a bad summary loses nothing | Deleting old messages (`RemoveMessage`) |
| Fold at 4 unsummarised turns, keep 2 | Small prompts on the free tier; one summary call every 2 turns in a long chat | Summarise every turn (more calls); token counting (more code) |
| Fast model writes summaries | Easy job, saves quota | Main model |
| A failed summary is skipped | Not worth failing the user's question over | Raising an error |
| One question at a time per chat (409 if busy) | Two parallel answers would mix up one saved conversation | A queue |
| Chart files served by the API at `/charts/files/` | The browser can't open `D:\...` paths from a web page | Copying them into the React app |

## Problems hit and fixes
1. **uvicorn `--reload` breaks MCP on Windows.** uvicorn's code picks `SelectorEventLoop` whenever it runs
   in a subprocess (which `--reload` does), and that loop can't start subprocesses. **Fix:** our own start
   command without reload, plus a startup warning if the loop is wrong.
2. **An error in a stream comes too late for an HTTP error code.** Once the stream starts, the status is
   already 200. **Fix:** the "is this chat busy?" check runs as a FastAPI dependency *before* streaming
   (so it can still return 409); failures during the answer become an `error` event.
3. **Duplicate chat ids.** Two quick `POST /threads` calls got the same timestamp-based id (Windows' clock
   is coarse). **Fix:** 4 random characters appended.
4. **The fake LLM lost its tool calls when streamed.** Test-only: LangChain's fake chat model drops tool
   calls when it streams token by token (real providers don't). **Fix:** the test's fake model doesn't stream.
5. **Chart file paths in the summary.** The summary repeated the chart's local file path. **Fix:** chart
   link lines are left out of what the summariser reads.
6. **The curl example failed in PowerShell** (exit code 3): Windows PowerShell 5.1 splits a JSON
   argument with `\"` quotes into pieces. **Fix:** the JSON is piped into `curl.exe` (`--data-binary '@-'`).
7. **"What can you do?" undersold dalalbot.** The answer said "only daily prices". **Fix:** the responder
   prompt lists the real capabilities.

## Next
M7: the React UI (Vite + TypeScript): chat window that reads this event stream, threads sidebar,
inline Plotly charts from `json_url`, and New chat / Summarize now buttons.
