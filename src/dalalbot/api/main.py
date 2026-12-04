"""M6: the FastAPI app. Start it with:

    uv run python -m dalalbot.api          then open http://localhost:8000/docs

On startup it connects to Postgres (saved chats) and builds the agent team ONCE; every request
reuses them. `create_app(graph=...)` lets tests pass a fake team instead (then nothing real starts).

WINDOWS NOTE: don't start it with `uvicorn --reload`. With --reload, uvicorn picks the Windows
event loop that cannot start subprocesses, and our MCP market server IS a subprocess, so loading
prices would fail. `python -m dalalbot.api` runs uvicorn without reload (see __main__.py).
"""

import asyncio
import logging
import sys
from contextlib import ExitStack, asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from dalalbot import charts, superset
from dalalbot.api.routes import CHART_URL_PREFIX, router

log = logging.getLogger("dalalbot.api")
UI_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]  # the React dev server (M7)


def _check_event_loop() -> None:
    if sys.platform == "win32" and not isinstance(asyncio.get_running_loop(), asyncio.ProactorEventLoop):
        log.warning("Not running on Windows' ProactorEventLoop: MCP tools (loading prices, quotes) will fail. "
                    "Start the API with `uv run python -m dalalbot.api`, not `uvicorn --reload`.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown. Builds the real team unless a test already put one on app.state."""
    with ExitStack() as stack:
        if app.state.graph is None:
            from dalalbot.agents.team import build_default_team
            from dalalbot.checkpoint import list_threads, open_checkpointer
            from dalalbot.config import get_settings
            from dalalbot.llm import enable_tracing, get_llm

            _check_event_loop()
            settings = get_settings()
            saver = stack.enter_context(open_checkpointer())  # closed again on shutdown
            fast_llm = get_llm(settings, fast=True)
            app.state.graph = build_default_team(get_llm(settings), fast_llm, checkpointer=saver)
            app.state.summarizer = fast_llm
            app.state.list_threads = lambda limit: list_threads(limit)
            app.state.llm_name = f"{settings.llm_provider} / {settings.llm_model}"
            tracing = "on" if enable_tracing(settings) else "off"
            log.warning("dalalbot API ready | LLM: %s | tracing: %s", app.state.llm_name, tracing)
        yield


def create_app(
    graph=None, summarizer=None, list_threads=None, llm_name: str = "test", save_to_superset=None
) -> FastAPI:
    app = FastAPI(
        title="dalalbot API",
        description="Chat with Indian stock market data. The chat endpoint streams Server-Sent Events.",
        version="0.6.0",
        lifespan=lifespan,
    )
    app.state.graph = graph
    app.state.summarizer = summarizer
    app.state.list_threads = list_threads or (lambda limit: [])
    app.state.llm_name = llm_name
    app.state.busy_threads = set()
    app.state.save_to_superset = save_to_superset or superset.save_to_superset  # M8 Save button

    app.add_middleware(CORSMiddleware, allow_origins=UI_ORIGINS, allow_methods=["*"], allow_headers=["*"])
    app.include_router(router)
    charts.CHART_DIR.mkdir(parents=True, exist_ok=True)
    app.mount(CHART_URL_PREFIX, StaticFiles(directory=charts.CHART_DIR), name="charts")
    return app


app = create_app()  # what uvicorn runs: "dalalbot.api.main:app"
