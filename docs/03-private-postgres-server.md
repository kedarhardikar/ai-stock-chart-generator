# 03. dalalbot's own private Postgres server

**Milestone:** M0   **Date:** 2026-11-19   **Status:** Done

## Goal
Give dalalbot a PostgreSQL server we fully control (with a known password), without touching
the PostgreSQL 18 that was already on the machine and whose admin password was lost.

## What was built
- `scripts/db.py`, with four commands:
  - `init`: creates the server, generates a random password, writes it into `.env`, starts it
  - `start` / `stop` / `status`
- `src/dalalbot/config.py`: new `DbSettings` class (database settings only), which `Settings` extends.
  New fields: `PG_BIN_DIR`, `PG_DATA_DIR`. The default port changed to **5433**.
- `scripts/check_setup.py`: the Postgres check now runs even when LLM keys are missing, and prints
  the start command if the server is down.
- Two new tests: the DB settings work without LLM keys, and the data folder is outside OneDrive.

| Thing | Value |
|---|---|
| Port | 5433 (the old server keeps 5432) |
| Data folder | `C:\Users\<you>\.dalalbot\pgdata` (moved here from AppData, see [05](05-fix-appdata-redirect.md)) |
| Log file | `C:\Users\<you>\.dalalbot\postgres.log` |
| Admin user / password | `postgres` / generated, stored only in `.env` |
| Accepts connections from | this computer only (`listen_addresses = 'localhost'`) |

## How to run / verify
```bash
uv run python scripts/db.py init      # one time only
uv run python scripts/db.py status    # "server is running"
uv run python scripts/check_setup.py  # Postgres line shows OK ... localhost:5433
```
**After every reboot:** `uv run python scripts/db.py start`. It isn't a Windows service, so
it doesn't start by itself.

To browse it in pgAdmin, add a new server at host `localhost`, port `5433`, user `postgres`, with
the password from `.env`.

## Key concepts
- **Server vs. programs:** "installing PostgreSQL" gives you programs (`initdb`, `pg_ctl`, `postgres`) and
  usually one server (a *data folder* plus a running process on a port). The same programs can run
  any number of servers, each with its own folder, port and passwords. We added a second one.
- **`initdb`:** creates a new, empty data folder (a "cluster") and its admin user.
- **`pg_ctl`:** starts, stops and reports on the server for a given data folder.
- **`scram-sha-256`:** the modern password check. Every login needs the password, even from
  this PC.
- **Why the data lives outside OneDrive:** the database writes to its files constantly. If OneDrive
  syncs or locks them mid-write, the database can be corrupted.

## Decisions and why

| Decision | Why | Alternatives considered |
|---|---|---|
| A new server instead of resetting the old password | Leaves the old server and any app using it untouched | Editing `pg_hba.conf` as admin to reset the password |
| No Docker for Postgres | Docker wasn't installed then. The installed programs work fine | Postgres container |
| Port 5433 | Never clashes with the existing server | Stopping the old one |
| Random generated password written into `.env` | Strong, and nothing to remember or retype | Asking you to choose one |
| Runs as you, not as a service | No admin rights needed. Easy to delete (stop it, delete the folder) | Registering a Windows service (needs admin) |
| A separate `DbSettings` class | `db.py` must work before the Groq/LangSmith keys exist | One class, which would fail on missing LLM keys |

## Problems hit and fixes
- **The `init` command "hung" after the server had started.** The server process inherited the
  script's output stream. Anything reading that output (here, a pipe into `tail`) waited for the
  stream to close, and it only closes when the database shuts down. **Fix:** `pg_ctl start` now runs
  with its output sent to `DEVNULL`, and the database writes to its own log file instead.
  **Lesson:** when a script launches a long-running background process, don't let it share the
  script's stdout/stderr.
- **`.env` still said `PG_PORT=5432`.** It was copied from the old template, and `.env` values beat
  code defaults. We updated `.env` and `.env.example` to 5433 before running `init`.

## Removing it (if ever needed)
```bash
uv run python scripts/db.py stop
```
Then delete the folder `C:\Users\<you>\.dalalbot`.

## Next
M1: create the `market`, `agent` and `superset` databases, a read-only role for the agent, and schemas.
