# 11. Say "not available" instead of searching for missing data

**Milestone:** M5 follow-up   **Date:** 2026-11-27   **Status:** Done

## Goal
Asked *"In the last 2 months, equity mutual funds invested into which sectors by quantity?"*, the
analyst went looking for tables (`information_schema.tables`, `pg_tables`). The SQL guard rightly
blocked every attempt, and after 3 tries the user got "couldn't write a working query". We have
**no mutual fund data at all**, so the right answer is to say so at once.

## What was built
- `src/dalalbot/agents/prompts.py`: `DATA_SCOPE` lists exactly which tables and columns exist and
  what does **not** exist (mutual funds, FII/DII, sectors, financials, news, F&O, IPOs,
  shareholding). Both analyst prompts include it. A question outside it gets a reply starting with
  `NOT AVAILABLE:` and no tool calls.
- The supervisor finishes on a `NOT AVAILABLE` report; the responder explains it plainly and
  suggests a price-based question instead.
- `ARCHITECTURE.md`: new optional **M11, mutual fund holdings** (AMFI / fund house monthly portfolio
  files + a sector map), so this question can be answered for real later.
- Tests: `tests/test_prompts.py` (2 unit), plus one real-LLM test in `tests/test_analyst_llm.py`
  with the exact question above.

## How to run / verify
```bash
uv run python -m dalalbot.agents.chat "In the last 2 months, equity mutual funds invested into which sectors by quantity?"
```
```
[supervisor] -> analyst: ...
[analyst report] NOT AVAILABLE: The database only contains daily price data for NSE stocks and indices ...
[supervisor] -> finish
dalalbot> dalalbot doesn't have data on equity mutual-fund sector allocations ...
```
`uv run pytest` gives 132 passed; `uv run pytest -m llm tests/test_analyst_llm.py` gives 3 passed.

## Key concepts
- **Tell the agent its boundaries.** An LLM that doesn't know what data exists will go looking
  for it. Listing what exists *and what doesn't* is cheaper and more reliable than letting it explore.
- **The SQL guard did its job.** Blocking `information_schema` / `pg_*` is deliberate: the
  read-only login only touches our own schemas. The fix belongs in the prompt, not in loosening the guard.

## Decisions and why
| Decision | Why | Alternatives considered |
|---|---|---|
| Fixed list of data in the prompt | Our schema is tiny and changes rarely | Let the guard allow `information_schema` (wider access, more tokens, still no answer) |
| A fixed `NOT AVAILABLE:` marker | The supervisor and tests can recognise it | Free-form "sorry" text |
| Mutual fund data as a future M11 | Real work (many messy Excel formats + a sector map) | Squeeze it into M6–M10 |

## Next
Update `DATA_SCOPE` whenever a new table is added (e.g. in M11). Then back to M6.
