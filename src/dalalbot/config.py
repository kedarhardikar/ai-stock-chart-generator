"""All settings for the app, read from environment variables or the `.env` file.

Use it like this anywhere in the code:

    from dalalbot.config import get_settings
    settings = get_settings()
    print(settings.llm_model)

Never read os.environ directly elsewhere - add a field here instead.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Project root = the folder that contains pyproject.toml (two levels above this file's package).
PROJECT_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = PROJECT_ROOT / ".env"


def _default_pg_data_dir() -> Path:
    # C:\Users\<you>\.dalalbot\pgdata, chosen to avoid two traps:
    #  - NOT inside OneDrive: syncing live database files can corrupt them.
    #  - NOT inside AppData: when a command is started from a packaged Windows app (like the
    #    Claude desktop app), Windows silently redirects AppData writes into that app's private
    #    folder, so a normal terminal would not see the server.
    return Path.home() / ".dalalbot" / "pgdata"


class DbSettings(BaseSettings):
    """Database-only settings. Scripts like `scripts/db.py` use just these,
    so they work even before the LLM keys are filled in."""

    model_config = SettingsConfigDict(
        env_file=ENV_FILE,
        env_file_encoding="utf-8",
        extra="ignore",  # unknown keys in .env are fine
    )

    # dalalbot runs its OWN private PostgreSQL server (see scripts/db.py), on port 5433
    # so it never clashes with any other Postgres on this machine (usually 5432).
    pg_host: str = "localhost"
    pg_port: int = 5433
    pg_admin_user: str = "postgres"
    pg_admin_password: SecretStr | None = None
    pg_bin_dir: Path = Path(r"C:\Program Files\PostgreSQL\18\bin")  # where initdb / pg_ctl live
    pg_data_dir: Path = Field(default_factory=_default_pg_data_dir)

    # Databases and logins created by scripts/init_db.py (passwords are generated into .env).
    pg_market_db: str = "market"  # stock prices
    pg_agent_db: str = "agent"  # chat history / checkpoints (from M5)
    pg_app_user: str = "dalalbot_app"  # read + write: ingestion, checkpoints
    pg_app_password: SecretStr | None = None
    pg_reader_user: str = "dalalbot_reader"  # read-only: the SQL the AI writes runs as this user
    pg_reader_password: SecretStr | None = None


class Settings(DbSettings):
    """Everything: database + LLM + tracing."""

    # ---------- LLM ----------
    llm_provider: Literal["groq", "ollama", "anthropic"] = "groq"
    groq_api_key: SecretStr | None = None
    groq_model: str = "openai/gpt-oss-120b"
    groq_fast_model: str = "openai/gpt-oss-20b"  # cheaper/faster, used by the supervisor for routing
    ollama_base_url: str = "http://localhost:11434"
    ollama_model: str = "qwen3:4b"
    # Optional and PAID per token (not included in a Claude.ai / Claude Code subscription).
    anthropic_api_key: SecretStr | None = None
    anthropic_model: str = "claude-opus-5-5"
    anthropic_fast_model: str = "claude-haiku-5-5"  # supervisor routing

    # ---------- LangSmith ----------
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "dalalbot"

    @property
    def llm_model(self) -> str:
        """The model name for whichever provider is selected."""
        return {"groq": self.groq_model, "ollama": self.ollama_model, "anthropic": self.anthropic_model}[
            self.llm_provider
        ]

    @model_validator(mode="after")
    def _check_required_keys(self) -> "Settings":
        """Fail early with a message that says exactly what to fix."""
        problems = []
        if self.llm_provider == "groq" and not has_value(self.groq_api_key):
            problems.append(
                "GROQ_API_KEY is empty but LLM_PROVIDER=groq. "
                "Add your key to .env (https://console.groq.com/keys) or set LLM_PROVIDER=ollama."
            )
        if self.llm_provider == "anthropic" and not has_value(self.anthropic_api_key):
            problems.append(
                "ANTHROPIC_API_KEY is empty but LLM_PROVIDER=anthropic. "
                "Claude's API is paid per token; add a key or switch back to LLM_PROVIDER=groq."
            )
        if self.langsmith_tracing and not has_value(self.langsmith_api_key):
            problems.append(
                "LANGSMITH_API_KEY is empty but LANGSMITH_TRACING=true. "
                "Add your key to .env or set LANGSMITH_TRACING=false."
            )
        if problems:
            raise ValueError("Settings problem(s):\n  - " + "\n  - ".join(problems))
        return self


def has_value(secret: SecretStr | None) -> bool:
    return secret is not None and secret.get_secret_value().strip() != ""


def update_env_file(values: dict[str, str], env_file: Path = ENV_FILE) -> None:
    """Set KEY=value lines in .env. Existing keys are replaced in place, new keys are
    appended, and comments and other lines are kept as they are."""
    lines = env_file.read_text(encoding="utf-8").splitlines() if env_file.exists() else []
    remaining = dict(values)
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if not line.lstrip().startswith("#") and key in remaining:
            lines[i] = f"{key}={remaining.pop(key)}"
    lines += [f"{key}={value}" for key, value in remaining.items()]
    env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


@lru_cache
def get_settings() -> Settings:
    """Load settings once and reuse them (cached)."""
    return Settings()
