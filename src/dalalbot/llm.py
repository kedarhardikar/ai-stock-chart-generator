"""One place that creates the chat model, so switching LLMs is a one-line change in .env:

    LLM_PROVIDER=groq        free tier, fast  (default)
    LLM_PROVIDER=ollama      local and offline, slower on this laptop
    LLM_PROVIDER=anthropic   Claude: strongest, but paid per token

    from dalalbot.llm import get_llm
    llm = get_llm()              # the main model (workers, final answer)
    router = get_llm(fast=True)  # a smaller, faster model for simple jobs like routing

Also switches on LangSmith tracing (if configured), so every agent step shows up at
smith.langchain.com.
"""

import os

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from dalalbot.config import Settings, get_settings

GROQ_RETRIES = 6  # the free tier rate-limits per minute; the client waits and retries on 429


def enable_tracing(settings: Settings) -> bool:
    """LangSmith reads its settings from environment variables, so copy them there from .env."""
    if not settings.langsmith_tracing or settings.langsmith_api_key is None:
        return False
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key.get_secret_value()
    os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project
    return True


def get_llm(settings: Settings | None = None, fast: bool = False) -> BaseChatModel:
    s = settings or get_settings()
    enable_tracing(s)
    if s.llm_provider == "groq":
        # temperature 0 = the same question gives (nearly) the same answer: best for SQL and numbers
        return init_chat_model(
            s.groq_fast_model if fast else s.groq_model,
            model_provider="groq",
            api_key=s.groq_api_key.get_secret_value(),
            temperature=0,
            max_retries=GROQ_RETRIES,
        )
    if s.llm_provider == "ollama":  # one local model for everything
        return init_chat_model(s.ollama_model, model_provider="ollama", base_url=s.ollama_base_url, temperature=0)
    # Claude rejects sampling settings like temperature, and its thinking is always on;
    # `effort` controls how hard it thinks.
    if fast:  # Haiku: cheap routing. (Haiku has no server-side refusal fallback.)
        return init_chat_model(
            s.anthropic_fast_model,
            model_provider="anthropic",
            api_key=s.anthropic_api_key.get_secret_value(),
            max_tokens=16000,
            output_config={"effort": "low"},
        )
    # Server-side fallback: if Claude declines a request for safety reasons, the API retries it
    # on another model inside the same call instead of returning a refusal.
    return init_chat_model(
        s.anthropic_model,
        model_provider="anthropic",
        api_key=s.anthropic_api_key.get_secret_value(),
        max_tokens=16000,
        output_config={"effort": "medium"},
        betas=["server-side-fallback-2026-07-01"],
        model_kwargs={"fallbacks": "default"},
    )
