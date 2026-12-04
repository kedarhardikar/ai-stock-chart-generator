"""The API endpoints. Everything they need (the team graph, the summariser, the thread list) is
on `request.app.state`, set up by main.py, so tests can put fakes there instead.

    POST /threads                    start a new chat (returns its id)
    GET  /threads                    saved chats for the sidebar, newest first
    GET  /threads/{id}/messages      reload a saved chat
    POST /threads/{id}/chat          ask a question; the reply is a Server-Sent Events stream
    POST /threads/{id}/summarize     the "Summarize now" button
    POST /charts/save                the "Save to Superset" button (503 + message if Superset is off)
    GET  /charts/files/<name>        chart files (mounted in main.py)
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import datetime
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import Path as PathParam
from fastapi.sse import EventSourceResponse, ServerSentEvent

from dalalbot.agents.events import history, stream_turn, thread_title
from dalalbot.agents.memory import summarize_thread
from dalalbot.agents.team import strip_chart_links
from dalalbot.superset import SupersetError
from dalalbot.api.schemas import (
    ChartOut,
    ChatRequest,
    HealthOut,
    HistoryOut,
    MessageOut,
    NewThreadOut,
    SaveChartOut,
    SaveChartRequest,
    SummaryOut,
    ThreadOut,
)

CHART_URL_PREFIX = "/charts/files"
THREADS_SHOWN = 30

router = APIRouter()
ThreadId = Annotated[str, PathParam(pattern=r"^[A-Za-z0-9_-]{1,64}$", description="conversation id")]


def new_thread_id() -> str:
    # readable time + 4 random characters, so two quick clicks never get the same id
    return f"chat-{datetime.now():%Y%m%d-%H%M%S}-{uuid4().hex[:4]}"


def chart_out(chart: dict) -> dict:
    """Turn a chart's local file paths into URLs the browser can fetch."""
    def url(key: str) -> str | None:
        return f"{CHART_URL_PREFIX}/{Path(chart[key]).name}" if chart.get(key) else None

    return ChartOut(
        id=chart.get("id"), title=chart.get("title", ""), kind=chart.get("kind", ""),
        symbols=chart.get("symbols", []), html_url=url("html_path"), json_url=url("json_path"),
        spec=chart.get("spec"),
    ).model_dump()


async def saved_values(request: Request, thread_id: str) -> dict:
    state = await request.app.state.graph.aget_state({"configurable": {"thread_id": thread_id}})
    return state.values if state and state.values else {}


@router.get("/health", response_model=HealthOut)
async def health(request: Request):
    return HealthOut(status="ok", llm=request.app.state.llm_name)


@router.post("/threads", response_model=NewThreadOut)
async def create_thread():
    # Nothing is saved yet: a thread exists once its first question has been asked.
    return NewThreadOut(thread_id=new_thread_id())


@router.get("/threads", response_model=list[ThreadOut])
async def get_threads(request: Request):
    rows = await asyncio.to_thread(request.app.state.list_threads, THREADS_SHOWN)
    out = []
    for row in rows:
        values = await saved_values(request, row["thread_id"])
        out.append(ThreadOut(title=thread_title(values), **row))
    return out


@router.get("/threads/{thread_id}/messages", response_model=HistoryOut)
async def get_messages(request: Request, thread_id: ThreadId):
    values = await saved_values(request, thread_id)
    if not values.get("messages"):
        raise HTTPException(404, f"No conversation with id {thread_id!r}")
    messages = [
        MessageOut(role=m["role"], text=strip_chart_links(m["text"]), charts=[chart_out(c) for c in m["charts"]])
        for m in history(values)
    ]
    return HistoryOut(thread_id=thread_id, summary=values.get("summary", ""), messages=messages)


def not_busy(request: Request, thread_id: ThreadId) -> str:
    """Runs BEFORE the stream starts, so a 409 can still be sent as a normal error response.
    Two questions at once would mix up one conversation's saved state."""
    if thread_id in request.app.state.busy_threads:
        raise HTTPException(409, "This conversation is still answering the previous question.")
    return thread_id


@router.post("/threads/{thread_id}/chat", response_class=EventSourceResponse)
async def chat(
    request: Request, body: ChatRequest, thread_id: Annotated[str, Depends(not_busy)]
) -> AsyncIterator[ServerSentEvent]:
    """Streams events: thread, route, tool_call, tool_result, report, chart, summary, token,
    answer, then done. On a failure: error, then done. (Event shapes: agents/events.py.)"""
    busy: set[str] = request.app.state.busy_threads
    busy.add(thread_id)
    try:
        yield ServerSentEvent(event="thread", data={"thread_id": thread_id})
        async for e in stream_turn(request.app.state.graph, body.message, thread_id):
            data = e["data"]
            if e["event"] == "chart":
                data = chart_out(data)
            elif e["event"] == "answer":
                # the UI draws the charts itself, so the "open in a browser" file links are removed
                data = {"text": strip_chart_links(data["text"]), "charts": [chart_out(c) for c in data["charts"]]}
            yield ServerSentEvent(event=e["event"], data=data)
    except Exception as e:  # the stream has already started, so the error goes in the stream
        yield ServerSentEvent(event="error", data={"message": f"{type(e).__name__}: {e}"})
    finally:
        busy.discard(thread_id)
    yield ServerSentEvent(event="done", data={})


@router.post("/threads/{thread_id}/summarize", response_model=SummaryOut)
async def summarize(request: Request, thread_id: ThreadId):
    try:
        result = await summarize_thread(request.app.state.graph, request.app.state.summarizer, thread_id)
    except LookupError as e:
        raise HTTPException(404, str(e)) from e
    return SummaryOut(thread_id=thread_id, **result)


@router.post("/charts/save", response_model=SaveChartOut)
async def save_chart_to_superset(request: Request, body: SaveChartRequest):
    """Re-create a chat chart in Superset (M8). Superset being off is a 503 with a plain message."""
    try:
        out = await request.app.state.save_to_superset(body.model_dump())
    except SupersetError as e:
        raise HTTPException(503, str(e)) from e
    return SaveChartOut(url=out["url"], note=out.get("note", ""))
