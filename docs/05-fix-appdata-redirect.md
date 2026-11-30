# 05. Fix: the database was invisible from your own terminal

**Milestone:** M1 (bug fix)   **Date:** 2026-11-19   **Status:** Done

## Goal
`uv run python scripts/db.py init`, run in your own PowerShell, failed with
`FATAL: pre-existing shared memory block is still in use`. The task was to find out why, recover
without losing data, and stop it from happening again.

## What happened

1. The server was first created by commands that Claude ran **from inside the Claude desktop app**.
2. The Claude desktop app is a *packaged* Windows app (MSIX). For packaged apps, Windows silently
   **redirects writes under `AppData`** into the app's private folder:
   ```
   what the code asked for:   C:\Users\<you>\AppData\Local\dalalbot\pgdata
   where Windows put it:      C:\Users\<you>\AppData\Local\Packages\Claude_<id>\LocalCache\Local\dalalbot\pgdata
   ```
   Inside the app everything looked normal, so the server ran and all the tests passed.
3. **Your** PowerShell isn't inside the app. It looked at the real `AppData\Local\dalalbot` and found
   nothing, so `init` thought there was no server and ran `initdb` to make a new one.
4. Postgres names its shared memory after the data folder's path. The new server used the *same
   path text* as the running one, so it collided with it and stopped. `initdb` then deleted only the
   empty folder it had just made.

**Nothing was lost.** The real server and its data were never touched.

## What was fixed
- **Moved the data** (server stopped first) to `C:\Users\<you>\.dalalbot\pgdata`. Your home folder is
  neither redirected by Windows nor synced by OneDrive. Logins, passwords and tables moved with it,
  so no re-setup was needed. The empty old folder was removed.
- `config.py`: the default data folder is now `Path.home() / ".dalalbot" / "pgdata"`, with a comment
  explaining both traps.
- `scripts/db.py init`: **refuses** to create a server if something already answers on the port,
  and explains why. Tested by pointing it at an empty folder while the server ran: it refused and
  created nothing.
- New unit test: the data folder must not be under `AppData`.
- README, ARCHITECTURE and [doc 03](03-private-postgres-server.md) now show the new path.

## How to verify (in your own terminal)
```bash
uv run python scripts/db.py status       # "server is running", data dir C:/Users/<you>/.dalalbot/pgdata
uv run python scripts/db.py init         # "Already initialized ... nothing to do."
uv run python scripts/check_setup.py     # Postgres + Databases OK
```

## Key concepts
- **MSIX / app-data virtualization:** Windows isolates packaged (Store-style) apps so that uninstalling
  them leaves no leftovers. Their `AppData` writes go to a private per-app folder. Programs started *by*
  such an app (terminals, scripts) inherit the redirection.
- **The same path can show different contents to different processes.** When "it works in one
  terminal but not another", compare what each process actually sees.
- **Defensive checks:** before creating something, check whether it already exists in a way that
  doesn't depend on the filesystem view. Here that means asking the network port.

## Problems hit and fixes
- My first `sed` command to update the docs silently changed nothing (backslashes in Windows paths
  need extra escaping). I re-checked with `grep` and redid the edits by hand. **Lesson:** verify
  every bulk edit.

## Next
M2: market data.
