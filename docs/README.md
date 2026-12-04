# dalalbot task log

One Markdown file per task, numbered in the order the work was done. Each one says what was
built, why it was built that way, how to check it works, and what went wrong along the way.
Read them in order to follow how the project grew.

The big picture (stack, agent graph, milestones) lives in [../ARCHITECTURE.md](../ARCHITECTURE.md).
These files are the "how we got here" diary.

| # | Task | Milestone | Status |
|---|---|---|---|
| 01 | [Planning and architecture](01-planning-and-architecture.md) | before M0 | Done |
| 02 | [Project skeleton: config, setup checker, tests](02-m0-project-skeleton.md) | M0 | Done |
| 03 | [dalalbot's own private Postgres server](03-private-postgres-server.md) | M0 | Done |
| 04 | [Databases, logins and tables](04-m1-databases.md) | M1 | Done |
| 05 | [Fix: database invisible from your own terminal](05-fix-appdata-redirect.md) | M1 | Done |
| 06 | [Market data: stock list, own MCP server, `ensure_data`](06-m2-market-data.md) | M2 | Done |
| 07 | [Analytics maths and the SQL guard](07-m3-analytics-and-sql-guard.md) | M3 | Done |
| 08 | [The first AI agent: the analyst](08-m4-analyst-agent.md) | M4 | Done |
| 09 | [The agent team: supervisor, workers, saved chats](09-m5-agent-team.md) | M5 | Done |
| 10 | [`analyze.py`: say what was actually adjusted](10-analyze-adjustment-footer.md) | M3 follow-up | Done |
| 11 | [Say "not available" instead of searching for missing data](11-say-when-data-is-missing.md) | M5 follow-up | Done |
| 12 | [The web API: FastAPI, streaming chat, conversation summaries](12-m6-fastapi-backend.md) | M6 | Done |
| 13 | [The React UI](13-m7-react-ui.md) | M7 | Done |
| 14 | [The project on GitHub](14-github-repo.md) | M10 (part) | Done |
| 15 | [Full data access, indicator tool, any chart our data supports](15-full-data-access-and-charts.md) | M8 Part A | Done |
| 16 | [Superset in Docker, and "Save to Superset" on every chart](16-m8-superset-save.md) | M8 | Done |

## Template for new task files

```markdown
# NN. Task title

**Milestone:** Mx   **Date:** YYYY-MM-DD   **Status:** Done / In progress

## Goal
One or two sentences: what problem this task solves.

## What was built
- `path/to/file.py`: what it does

## How to run / verify
Copy-paste commands and what you should see.

## Key concepts
Short explanations of the ideas used, written for a junior developer.

## Decisions and why
| Decision | Why | Alternatives considered |

## Problems hit and fixes
What broke, why, and how it was fixed.

## Next
What the following task picks up.
```
