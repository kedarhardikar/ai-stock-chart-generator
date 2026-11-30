# 14. The project on GitHub

**Milestone:** M10 (first part)   **Date:** 2026-11-30   **Status:** Done

## Goal
Put all the code on GitHub, without any keys or passwords.

Repository: https://github.com/kedarhardikar/ai-stock-chart-generator (branch `main`).

## What was done
- `.gitignore` tightened before the first commit:
  - `.venv` and `node_modules` without a trailing `/`. Both are **junctions** (links to folders outside
    OneDrive), and git may treat a link as a file, which a `folder/` pattern doesn't match.
  - `.env.*` ignored too (only `.env.example` is kept), and every `*.log` file.
- `.gitattributes`: text files are stored with LF line endings, so Windows and other systems agree.
- **Secret check before committing:** every key/password value in `.env` was searched for in every
  other file in the project; it appears nowhere else. `.env.example` has all secret lines empty.
- First commit: 115 files (code, tests, SQL, docs, lock files), then `git push -u origin main`.

What is **not** on GitHub: `.env` (keys, passwords), `.venv`, `web/node_modules`, `tmp/` (charts,
logs), the Postgres data folder (it lives in `C:\Users\<you>\.dalalbot`, outside the project anyway).

## How to run / verify
```powershell
git status                          # "nothing to commit" when everything is pushed
git log --oneline
git ls-remote origin main           # the commit id GitHub has; should equal: git rev-parse HEAD
```
Day to day, after a change:
```powershell
git add -A
git status                          # read the list: no .env, no logs, nothing from tmp/
git commit -m "Short description of the change"
git push
```

## Key concepts
- **`.gitignore`** lists what git must never pick up. It only affects files git doesn't track yet:
  once a file is committed, ignoring it later doesn't remove it from history. That's why the secret
  check happens *before* the first commit.
- **A secret pushed once is leaked**, even if you delete it in a later commit (it stays in history).
  The fix would be to rotate the key (create a new one, delete the old one), not just delete the file.

## Next
Rest of M10: README polish. M8 (Superset) and M9 (approvals, evals) are still to do.
