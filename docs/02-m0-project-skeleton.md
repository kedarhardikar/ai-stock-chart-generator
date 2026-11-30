# 02. Project skeleton: config, setup checker, tests

**Milestone:** M0   **Date:** 2026-11-19   **Status:** Done

## Goal
A Python project that installs with one command, reads all its settings from one file, tells
you exactly what is missing, and has a test setup that is fast by default.

## What was built
- `pyproject.toml`: project definition, dependencies, and pytest settings (test markers).
- `.python-version`: pins Python 3.12 for `uv`.
- `.env.example`: template of every setting, with comments. Copied to `.env`, which is git-ignored.
- `.gitignore`: keeps secrets, `.venv`, `node_modules` and `tmp/` out of git.
- `src/dalalbot/config.py`: the single place settings are read from.
- `scripts/check_setup.py`: health check that prints OK / WARN / FAIL per dependency.
- `tests/test_config.py`: offline unit tests for the config.
- `tmp/`: scratch folder (git-ignored).

## How to run / verify
```bash
uv sync                                   # creates .venv and installs everything
uv run pytest                             # 11 passed
uv run python scripts/check_setup.py      # "All required checks passed."
```

## Key concepts
- **`uv`:** a fast Python package manager. `uv sync` creates `.venv/` *inside the project* and
  installs exactly what `pyproject.toml` lists, so nothing is installed globally. `uv run <cmd>` runs a
  command inside that venv without "activating" it.
- **`src/` layout:** the code lives in `src/dalalbot/`, not the project root. Tests then import
  the *installed* package, the way real users would, which catches packaging mistakes early.
- **pydantic-settings:** you declare settings as a typed class. Values come from environment
  variables or `.env`, and are converted and validated (`PG_PORT="5433"` becomes the int `5433`, and an
  unknown provider is rejected).
- **`SecretStr`:** wraps keys and passwords so `print(settings)` shows `**********` and
  secrets don't leak into logs.
- **`@lru_cache` on `get_settings()`:** reads `.env` once and reuses the result.
- **pytest markers:** tests are tagged `integration` (needs real services) or `llm` (spends
  quota). Plain `uv run pytest` skips both, so the default run is offline and takes about a second.
- **monkeypatch fixture:** the tests clear every relevant environment variable first, so your
  real `.env` and environment can't change the test results.

## Decisions and why

| Decision | Why | Alternatives considered |
|---|---|---|
| All settings in one `config.py` | One place to look, typed, validated | `os.environ.get(...)` scattered around the code |
| Missing keys raise one combined, plain-English error | You fix everything in one go instead of one error at a time | Pydantic's default error dump |
| A blank value (`GROQ_API_KEY=`) counts as missing | `.env.example` ships blank lines, which shouldn't count as "set" | Only checking for `None` |
| Health-check script instead of README instructions | It proves the machine works rather than just describing it | Manual checking |
| Model names live in `.env`, not code | Groq retires models (this happened, see below) | Hard-coding the model |

## Problems hit and fixes
- **Groq retired `llama-3.3-70b-versatile`.** The checker asks Groq which models your key can use,
  so it caught this and printed the list. The default is now `openai/gpt-oss-120b`, the strongest
  tool-calling model on that list. **Lesson:** never trust a model name you remember. Ask the API.

## Next
[03: dalalbot's own Postgres server](03-private-postgres-server.md), then M1 (databases, roles, schemas).
