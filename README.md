# dalalbot

Chat with Indian stock market data. Ask a question in plain English, get correct numbers
and a chart. See [ARCHITECTURE.md](ARCHITECTURE.md) for the full design and milestone plan,
and [docs/](docs/README.md) for a step-by-step log of every task: what was built, why, and how to verify it.

**Status:** M0–M8 done: skeleton, databases, market data, analytics + SQL guard, the first AI agent,
the agent team with saved chats and charts, the web API (streaming chat, summaries), the React UI,
full data access with technical indicators and 14 chart types (candlestick, RSI, MACD, heatmaps...),
and M8: Superset in Docker with a **Save to Superset** button on every chart (docs/16).
Next: M9, approve/reject cards. Code: https://github.com/kedarhardikar/ai-stock-chart-generator

## Setup (once)

You need: [uv](https://docs.astral.sh/uv/), the PostgreSQL 18 programs installed (we only use
them, see step 3), Node 20+ (from M7), and Docker Desktop (from M8, for Superset).

1. **Project inside OneDrive?** Keep the virtual environment out of it first, or OneDrive locks its
   files and `uv` fails with "Access is denied". In PowerShell, from the project folder:
   ```powershell
   New-Item -ItemType Directory "$HOME\.dalalbot\venv" -Force; New-Item -ItemType Junction -Path .venv -Target "$HOME\.dalalbot\venv"
   ```
   Then install the Python dependencies (nothing is installed globally):
   ```bash
   uv sync
   ```
2. If `.env` is missing, copy `.env.example` to `.env`. Fill in `GROQ_API_KEY` and `LANGSMITH_API_KEY`.
3. Create dalalbot's **own private Postgres server**. It runs on port 5433, keeps its data in
   `C:\Users\<you>\.dalalbot\pgdata` (outside OneDrive and AppData), and writes its generated password into `.env`:
   ```bash
   uv run python scripts/db.py init
   ```
   After a reboot, start it again with `uv run python scripts/db.py start`
   (`stop` and `status` also exist). Any other Postgres on this machine is not touched.
4. Create the databases, logins and tables (safe to run again any time):
   ```bash
   uv run python scripts/init_db.py
   ```
5. Load the NSE stock list and the NIFTY 50 price history (~2 minutes, safe to re-run):
   ```bash
   uv run python scripts/seed.py
   ```
   Any other stock loads on demand: `uv run python -m dalalbot.data.ingest WIPRO`
6. Install the web UI's packages (Node 20+; about 30 seconds). This installs them outside OneDrive and
   links them in; never run `npm install` inside `web\` (see [docs/13](docs/13-m7-react-ui.md)):
   ```powershell
   cd web; node install-deps.mjs; cd ..
   ```
7. Check that everything is reachable:
   ```bash
   uv run python scripts/check_setup.py
   ```
   Every line should be `OK`. `WARN` lines are things needed only by later milestones.

## Try it

**The web app** (two terminals: the API, then the UI). Then open **http://localhost:5173**:
```bash
uv run python -m dalalbot.api
```
```bash
cd web
npm run dev
```
Ask a question and watch each agent's step arrive live; charts are drawn inside the chat; old chats are
in the sidebar; **Summarize now** folds a long chat into a short summary.

**Chat with the dalalbot team** (supervisor + data, analyst and chart agents; conversations are
saved in Postgres; you see every step; type `exit` to quit):
```bash
uv run python -m dalalbot.agents.chat
uv run python -m dalalbot.agents.chat "Compare HDFC Bank and ICICI Bank over 2 years with a chart"
uv run python -m dalalbot.agents.chat --list                 # saved conversations
uv run python -m dalalbot.agents.chat --thread <id>          # continue one
```
Charts are saved in `tmp/charts/` (open the `.html` file in a browser).
Switch the LLM with `LLM_PROVIDER` in `.env`: `groq` (default, free), `ollama` (offline) or `anthropic` (Claude, paid).

The simpler single analyst from M4 is still there: `uv run python -m dalalbot.agents.cli`.

**The web API** (what the React UI will use). Start it, then open http://localhost:8000/docs and
use **Try it out** on any endpoint:
```bash
uv run python -m dalalbot.api
```
Watch an answer stream live from a second terminal:
```powershell
'{"message":"How did TCS do over the last year?"}' | curl.exe -N -X POST localhost:8000/threads/my-test/chat -H "Content-Type: application/json" --data-binary '@-'
```
On Windows, start it this way and not with `uvicorn --reload` (see [docs/12](docs/12-m6-fastapi-backend.md)).

**Or the plain maths, no AI.** Names or symbols work, and missing prices load automatically:
```bash
uv run python scripts/analyze.py TCS infosys wipro
uv run python scripts/analyze.py RELIANCE --years 5
uv run python scripts/analyze.py HDFCBANK ICICIBANK --since 2020-01-01
```

## Tests

```bash
uv run pytest                  # fast offline unit tests (default)
uv run pytest -m integration   # needs Postgres running
uv run pytest -m llm           # real LLM calls (uses free quota)
cd web; npm test               # web UI tests (Vitest)
```

## Project layout

```
src/dalalbot/     the Python package (config, agents, API ...)
scripts/          helper scripts you run by hand (check_setup, db, init_db, seed)
sql/              database tables and permissions, as plain SQL
tests/            pytest tests, one file per module
web/              the React UI (Vite + TypeScript); its tests sit next to the code (*.test.ts)
docs/             one Markdown file per task (the project diary)
tmp/              scratch files, git-ignored
```
