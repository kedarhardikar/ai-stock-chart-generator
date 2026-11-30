# 01. Planning and architecture

**Milestone:** before M0   **Date:** 2026-11-19   **Status:** Done

## Goal
Pin down scope, stack and plan before writing code, so we don't build the wrong thing or
pick tools that cost money or don't run on this machine.

## What was built
- [`ARCHITECTURE.md`](../ARCHITECTURE.md): the blueprint. It covers decisions, the agent graph, folder
  layout, API endpoints, and milestones M0–M10.
- The project folder `Projects/dalalbot/`.

## How it was done
1. **Clarifying questions** in five areas: environment, data scope, agent design, UI, and
   quality. Each had a recommended default so answers could be short.
2. **Checked the machine** instead of guessing:

   | Found | Effect on the plan |
   |---|---|
   | Windows 11, 15.5 GB RAM, Intel integrated GPU (no NVIDIA) | Local LLMs would be slow, so Groq became primary and Ollama the fallback |
   | uv 0.11, Python 3.12 available | Python 3.12 in a project-local venv |
   | Node 22 | React frontend is possible |
   | No Docker (at first) | Superset moved to the end (M8) so M0–M7 don't need it |
   | WSL2 Ubuntu present | Kept as a backup option for Superset |

3. **Researched the moving parts** (web search, November 2026):
   - Apache Superset **6.1** (May 2026) ships a built-in MCP server: `superset mcp run`, port 5008.
     It doesn't run natively on Windows, so it runs in Docker.
   - Indian-market MCP servers on GitHub are all small community projects (0–6 stars). One will be
     picked in M2 **after reading its code**, with our own small server as the fallback.
   - The Groq free tier has no card requirement and supports tool calling, at about 30 requests/minute
     with daily token caps.

## Key concepts
- **MCP (Model Context Protocol):** a standard way for an AI app to discover and call tools on
  a separate server. Superset exposes "create chart", "run SQL" and so on as MCP tools. A market-data
  server exposes "get price history".
- **LangGraph:** a library for building agents as a graph of steps (nodes) with shared state.
  It supports loops (retry until the SQL works), pausing for a human (`interrupt`), and saving
  progress (checkpointing).
- **Multi-agent supervisor:** one "manager" LLM decides which specialist (data, analyst, viz) works
  next. Each specialist has only the tools it needs, which keeps prompts small and behaviour predictable.

## Decisions and why

| Decision | Why | Alternatives considered |
|---|---|---|
| NSE end-of-day data only for v1 | Free and enough for real analysis | Real-time ticks need paid feeds and streaming infra |
| Fetch on demand + cache in Postgres | A chatbot can't know in advance what you'll ask. The cache keeps it fast and spares Yahoo | Pre-loading everything means slow setup and stale data |
| Price rows never pass through the LLM | 10 years of bars is thousands of tokens and would burn the free quota | Letting the LLM read raw data |
| Python functions do all the maths | LLMs make arithmetic mistakes. Tested functions don't | LLM-written pandas code (maybe later, sandboxed) |
| Read-only SQL + guard + human approval for views | Safe by default. You see why the agent wants more power | Full DB access |
| React + FastAPI (changed from Streamlit at your request) | Industry-standard stack, a better learning outcome | Streamlit was simpler but less flexible |
| LangSmith for tracing | Free tier, works with LangGraph via 2 env vars | Langfuse (self-hosting is heavy), Arize Phoenix (local) |
| Superset last (M8) | Get a working chatbot with inline charts first and add the Superset link at the end | Superset first, which would block everything on Docker |

## Problems hit and fixes
- **Docker wasn't installed.** We reordered the milestones so it's only needed at M8. It has since been
  installed.
- **The scope was big.** We split it into 11 small milestones, each ending with tests and something
  runnable.

## Next
[02: Project skeleton](02-m0-project-skeleton.md).
