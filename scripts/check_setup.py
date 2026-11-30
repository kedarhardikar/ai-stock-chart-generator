"""Checks that everything dalalbot needs is installed and reachable.

Run it:   uv run python scripts/check_setup.py

OK   = good
WARN = not needed yet (a later milestone needs it)
FAIL = fix this before continuing (the script exits with code 1)
"""

import shutil
import subprocess
import sys

import httpx
import psycopg
from pydantic import ValidationError

from dalalbot.config import ENV_FILE, DbSettings, Settings, get_settings, has_value
from dalalbot.db import connect

OK, WARN, FAIL = "OK", "WARN", "FAIL"
COLORS = {OK: "\033[32m", WARN: "\033[33m", FAIL: "\033[31m"}
RESET = "\033[0m"

results: list[tuple[str, str, str]] = []  # (status, name, message)


def report(status: str, name: str, message: str) -> None:
    results.append((status, name, message))
    print(f"{COLORS[status]}{status:<4}{RESET}  {name:<12} {message}")


# ---------------------------------------------------------------- checks


def check_python() -> None:
    v = sys.version_info
    if v >= (3, 12):
        report(OK, "Python", f"{v.major}.{v.minor}.{v.micro}")
    else:
        report(FAIL, "Python", f"{v.major}.{v.minor} found, need 3.12+ (run via `uv run`)")


def check_settings() -> Settings | None:
    if not ENV_FILE.exists():
        report(FAIL, ".env", f"not found at {ENV_FILE} - copy .env.example to .env")
        return None
    try:
        settings = get_settings()
    except ValidationError as e:
        # Show only our readable messages, not pydantic's full dump.
        for err in e.errors():
            report(FAIL, ".env", err["msg"].removeprefix("Value error, "))
        return None
    report(OK, ".env", f"loaded (LLM: {settings.llm_provider} / {settings.llm_model})")
    return settings


def check_postgres(s: DbSettings) -> None:
    if not has_value(s.pg_admin_password):
        report(FAIL, "Postgres", "PG_ADMIN_PASSWORD is empty - run: uv run python scripts/db.py init")
        return
    try:
        with psycopg.connect(
            host=s.pg_host,
            port=s.pg_port,
            user=s.pg_admin_user,
            password=s.pg_admin_password.get_secret_value(),
            dbname="postgres",
            connect_timeout=5,
        ) as conn:
            version = conn.execute("SHOW server_version").fetchone()[0]
        report(OK, "Postgres", f"connected to {s.pg_host}:{s.pg_port} (server {version})")
    except psycopg.OperationalError as e:
        first_line = str(e).strip().splitlines()[0]
        report(FAIL, "Postgres", f"cannot connect: {first_line}")
        print("                     Is it running?  uv run python scripts/db.py start")


def check_databases(s: DbSettings) -> None:
    """Can the read-only login reach the market tables? (created by scripts/init_db.py)"""
    try:
        with connect("reader", settings=s) as conn:
            symbols = conn.execute("SELECT count(*) FROM raw.symbols").fetchone()[0]
            prices = conn.execute("SELECT count(*) FROM raw.daily_prices").fetchone()[0]
        report(OK, "Databases", f"market ready ({symbols} symbols, {prices} price rows)")
    except (RuntimeError, psycopg.Error) as e:
        first_line = str(e).strip().splitlines()[0]
        report(FAIL, "Databases", f"{first_line} - run: uv run python scripts/init_db.py")


def check_groq(s: Settings) -> None:
    if not has_value(s.groq_api_key):
        status = FAIL if s.llm_provider == "groq" else WARN
        report(status, "Groq", "GROQ_API_KEY is empty")
        return
    try:
        resp = httpx.get(
            "https://api.groq.com/openai/v1/models",
            headers={"Authorization": f"Bearer {s.groq_api_key.get_secret_value()}"},
            timeout=10,
        )
    except httpx.HTTPError as e:
        report(FAIL, "Groq", f"network error: {e}")
        return
    if resp.status_code == 401:
        report(FAIL, "Groq", "key rejected (401) - check GROQ_API_KEY")
        return
    if resp.status_code != 200:
        report(FAIL, "Groq", f"unexpected HTTP {resp.status_code}")
        return
    models = sorted(m["id"] for m in resp.json().get("data", []))
    if s.groq_model in models:
        report(OK, "Groq", f"key valid, model '{s.groq_model}' available")
    else:
        status = FAIL if s.llm_provider == "groq" else WARN
        report(status, "Groq", f"key valid, but model '{s.groq_model}' not offered. Available:")
        for m in models:
            print(f"                     - {m}")


def check_ollama(s: Settings) -> None:
    needed = s.llm_provider == "ollama"
    try:
        resp = httpx.get(f"{s.ollama_base_url}/api/tags", timeout=5)
        resp.raise_for_status()
    except httpx.HTTPError:
        report(FAIL if needed else WARN, "Ollama", f"not reachable at {s.ollama_base_url} (optional fallback)")
        return
    names = [m["name"] for m in resp.json().get("models", [])]
    if any(n == s.ollama_model or n.startswith(s.ollama_model + ":") for n in names):
        report(OK, "Ollama", f"running, model '{s.ollama_model}' pulled")
    else:
        report(
            FAIL if needed else WARN,
            "Ollama",
            f"running, but '{s.ollama_model}' not pulled - run: ollama pull {s.ollama_model}",
        )


def check_langsmith(s: Settings) -> None:
    if not s.langsmith_tracing:
        report(WARN, "LangSmith", "tracing off (LANGSMITH_TRACING=false) - needed from M5")
    else:
        report(OK, "LangSmith", f"tracing on, project '{s.langsmith_project}'")


def check_tool(name: str, cmd: list[str], needed_from: str) -> None:
    if shutil.which(cmd[0]) is None:
        report(WARN, name, f"not installed - needed from {needed_from}")
        return
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
        report(OK, name, out.splitlines()[0] if out else "installed")
    except (subprocess.SubprocessError, OSError):
        report(WARN, name, f"installed but `{' '.join(cmd)}` failed - needed from {needed_from}")


# ---------------------------------------------------------------- main


def main() -> int:
    print("dalalbot setup check\n")
    check_python()
    settings = check_settings()
    # The database check needs only the DB settings, so it runs even if LLM keys are missing.
    db_settings = DbSettings()
    check_postgres(db_settings)
    if results[-1][0] == OK:  # only if the server itself is reachable
        check_databases(db_settings)
    if settings is not None:
        check_groq(settings)
        check_ollama(settings)
        check_langsmith(settings)
    check_tool("Node", ["node", "--version"], "M7 (React UI)")
    check_tool("Docker", ["docker", "--version"], "M8 (Superset)")

    failures = sum(1 for status, _, _ in results if status == FAIL)
    print()
    if failures:
        print(f"{COLORS[FAIL]}{failures} problem(s) to fix.{RESET}")
        return 1
    print(f"{COLORS[OK]}All required checks passed.{RESET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
