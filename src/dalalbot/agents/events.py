"""M6: one turn of the team as a stream of simple events (plain dicts).

LangGraph's raw stream is detailed and nested (subgraphs, stream modes, message chunks). This
module translates it ONCE into events that both the terminal chat and the web API use:

    {"event": "route",       "data": {"next": "analyst", "task": "..."}}       supervisor decided
    {"event": "tool_call",   "data": {"worker": "data", "tool": "find_stock", "args": {...}}}
    {"event": "tool_result", "data": {"worker": "data", "tool": "find_stock", "text": "..."}}
    {"event": "report",      "data": {"worker": "analyst", "text": "..."}}     a worker finished
    {"event": "chart",       "data": {"title", "kind", "symbols", "html_path", "json_path"}}
    {"event": "summary",     "data": {"text": "..."}}                          older turns were folded
    {"event": "token",       "data": {"text": "..."}}                          a piece of the final answer
    {"event": "answer",      "data": {"text": "...", "charts": [...]}}         the final answer (always last)

`token` events are the answer as the LLM writes it. `answer` is the cleaned-up final text
(made-up file paths removed, real chart links added), so a UI replaces its streamed text with it.
"""

from collections.abc import AsyncIterator

from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, ToolMessage

from dalalbot.agents.memory import FINAL_NAME

RESULT_PREVIEW = 300  # characters of a tool result sent as an event


def _text(message: BaseMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    return "".join(b.get("text", "") for b in message.content if isinstance(b, dict))


def _short(text: str, limit: int = RESULT_PREVIEW) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 3] + "..."


def turn_inputs(question: str) -> dict:
    """The input for one new question (per-question counters start again)."""
    return {"messages": [HumanMessage(question)], "hops": 0, "next": "", "task": ""}


def thread_config(thread_id: str) -> dict:
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 60}


def _event(name: str, **data) -> dict:
    return {"event": name, "data": data}


async def stream_turn(graph, question: str, thread_id: str) -> AsyncIterator[dict]:
    """Run one question through the team and yield events as they happen."""
    # updates  = what each node returned (decisions, reports, charts)
    # messages = LLM output token by token (we keep only the responder's)
    # subgraphs=True also streams the steps INSIDE each worker (its tool calls)
    stream = graph.astream(
        turn_inputs(question), thread_config(thread_id), stream_mode=["updates", "messages"], subgraphs=True
    )
    charts: list[dict] = []  # charts made this turn, repeated on the final answer
    async for namespace, mode, payload in stream:
        inside = namespace[-1].split(":")[0] if namespace else None  # which worker, if any
        if mode == "messages":
            chunk, meta = payload
            if not inside and meta.get("langgraph_node") == "responder" and isinstance(chunk, AIMessageChunk):
                if text := _text(chunk):
                    yield _event("token", text=text)
            continue
        for node, data in payload.items():
            for event in _update_events(inside, node, data or {}):
                if event["event"] == "chart":
                    charts.append(event["data"])
                elif event["event"] == "answer":
                    event["data"]["charts"] = charts
                yield event


def _update_events(inside: str | None, node: str, data: dict) -> list[dict]:
    events = []
    if inside:  # a step inside a worker: its tool calls and their results
        for m in data.get("messages", []):
            if isinstance(m, AIMessage) and m.tool_calls:
                events += [_event("tool_call", worker=inside, tool=c["name"], args=c["args"]) for c in m.tool_calls]
            elif isinstance(m, ToolMessage):
                events.append(_event("tool_result", worker=inside, tool=m.name, text=_short(_text(m))))
        return events
    if node == "memory" and data.get("summary"):
        events.append(_event("summary", text=data["summary"]))
    if node == "supervisor" and data.get("next"):
        events.append(_event("route", next=data["next"], task=data.get("task", "")))
    for m in data.get("messages", []):
        if isinstance(m, AIMessage) and m.name == FINAL_NAME:
            events.append(_event("answer", text=_text(m), charts=[]))
        elif isinstance(m, AIMessage):
            events.append(_event("report", worker=m.name, text=_text(m)))
    events += [_event("chart", **chart) for chart in data.get("charts", [])]
    return events


# ---------------------------------------------------------------- saved conversations


def history(values: dict) -> list[dict]:
    """A saved conversation as the user saw it: questions and final answers, each answer with
    the charts made in its turn. Worker reports and tool calls are left out."""
    out: list[dict] = []
    turn_charts: list[dict] = []
    for m in values.get("messages", []):
        if isinstance(m, HumanMessage):
            out.append({"role": "user", "text": _text(m), "charts": []})
            turn_charts = []
        elif isinstance(m, AIMessage) and m.name == FINAL_NAME:
            out.append({"role": "assistant", "text": _text(m), "charts": turn_charts})
        elif isinstance(m, AIMessage):
            turn_charts = turn_charts + m.additional_kwargs.get("charts", [])
    return out


def thread_title(values: dict, limit: int = 60) -> str:
    """The first question of a conversation, shortened: a readable name for the sidebar."""
    first = next((m for m in values.get("messages", []) if isinstance(m, HumanMessage)), None)
    return _short(_text(first), limit) if first else "(empty conversation)"
