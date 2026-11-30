"""Unit tests for dalalbot.config - offline, no .env file needed."""

import pytest
from pydantic import ValidationError

from dalalbot.config import DbSettings, Settings

# Every env var our Settings reads. Cleared before each test so the real
# machine's environment can't change the result.
SETTING_VARS = [
    "LLM_PROVIDER", "GROQ_API_KEY", "GROQ_MODEL", "OLLAMA_BASE_URL", "OLLAMA_MODEL",
    "PG_HOST", "PG_PORT", "PG_ADMIN_USER", "PG_ADMIN_PASSWORD", "PG_BIN_DIR", "PG_DATA_DIR",
    "LANGSMITH_TRACING", "LANGSMITH_API_KEY", "LANGSMITH_PROJECT",
]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in SETTING_VARS:
        monkeypatch.delenv(name, raising=False)


def make_settings(**values) -> Settings:
    """Build Settings from the given values only, ignoring the real .env file."""
    return Settings(_env_file=None, **values)


def test_groq_settings_load():
    s = make_settings(groq_api_key="gsk_test")
    assert s.llm_provider == "groq"
    assert s.llm_model == "openai/gpt-oss-120b"


def test_ollama_needs_no_groq_key():
    s = make_settings(llm_provider="ollama", ollama_model="qwen3:4b")
    assert s.llm_model == "qwen3:4b"


def test_missing_groq_key_gives_clear_error():
    with pytest.raises(ValidationError, match="GROQ_API_KEY is empty"):
        make_settings(llm_provider="groq")


def test_blank_groq_key_counts_as_missing():
    # `GROQ_API_KEY=` (empty) in .env must not sneak through.
    with pytest.raises(ValidationError, match="GROQ_API_KEY is empty"):
        make_settings(groq_api_key="   ")


def test_tracing_without_langsmith_key_gives_clear_error():
    with pytest.raises(ValidationError, match="LANGSMITH_API_KEY is empty"):
        make_settings(groq_api_key="gsk_test", langsmith_tracing=True)


def test_all_problems_reported_together():
    with pytest.raises(ValidationError) as exc:
        make_settings(langsmith_tracing=True)
    message = str(exc.value)
    assert "GROQ_API_KEY" in message and "LANGSMITH_API_KEY" in message


def test_values_read_from_environment(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "ollama")
    monkeypatch.setenv("PG_PORT", "5440")
    s = make_settings()
    assert s.llm_provider == "ollama"
    assert s.pg_port == 5440  # converted from text to int


def test_db_settings_work_without_llm_keys():
    # scripts/db.py must work before the Groq/LangSmith keys are filled in.
    db = DbSettings(_env_file=None)
    assert db.pg_port == 5433  # our private server, not the default 5432


def test_db_data_dir_is_outside_onedrive():
    # Live database files must not be synced by OneDrive.
    db = DbSettings(_env_file=None)
    assert "onedrive" not in str(db.pg_data_dir).lower()


def test_db_data_dir_is_outside_appdata():
    # Packaged Windows apps (e.g. the Claude desktop app) redirect AppData writes into a private
    # folder, so a server created there is invisible from a normal terminal. See docs/05.
    db = DbSettings(_env_file=None)
    assert "appdata" not in str(db.pg_data_dir).lower()


def test_unknown_provider_rejected():
    with pytest.raises(ValidationError):
        make_settings(llm_provider="openai")


def test_secrets_hidden_when_printed():
    s = make_settings(groq_api_key="gsk_super_secret")
    assert "gsk_super_secret" not in repr(s)
