"""Unit tests for the LLM factory - builds each client without calling any API."""

import pytest

from dalalbot.config import Settings
from dalalbot.llm import get_llm


@pytest.fixture(autouse=True)
def no_real_env(monkeypatch):
    for name in ["LLM_PROVIDER", "GROQ_API_KEY", "ANTHROPIC_API_KEY", "LANGSMITH_TRACING", "LANGSMITH_API_KEY"]:
        monkeypatch.delenv(name, raising=False)


def settings(**values) -> Settings:
    return Settings(_env_file=None, **values)


def test_groq_is_the_default():
    llm = get_llm(settings(groq_api_key="gsk_test"))
    assert type(llm).__name__ == "ChatGroq"
    assert llm.model_name == "openai/gpt-oss-120b"
    assert llm.temperature < 0.001  # langchain-groq stores 0 as 1e-08 (Groq's API needs > 0)


def test_ollama_needs_no_key():
    llm = get_llm(settings(llm_provider="ollama", ollama_model="qwen2.5-coder:7b"))
    assert type(llm).__name__ == "ChatOllama"
    assert llm.model == "qwen2.5-coder:7b"


def test_claude_is_optional_and_configured_for_opus_5_5():
    llm = get_llm(settings(llm_provider="anthropic", anthropic_api_key="sk-ant-test"))
    assert type(llm).__name__ == "ChatAnthropic"
    assert llm.model == "claude-opus-5-5"
    assert llm.output_config == {"effort": "medium"}
    assert llm.temperature is None  # Opus 5.5 rejects temperature


def test_claude_without_key_is_a_clear_error():
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY is empty"):
        settings(llm_provider="anthropic")
