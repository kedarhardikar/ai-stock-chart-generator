"""Unit tests for the M6 API: every endpoint, with a fake team (no LLM, no Postgres, no internet).

httpx talks to the app in memory (ASGITransport), so no server is started.
"""

import itertools
import json

import httpx
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.runnables import RunnableLambda
from langchain_core.tools import tool
from langgraph.checkpoint.memory import InMemorySaver

from dalalbot import charts
from dalalbot.agents.team import Route, build_team_graph
from dalalbot.agents.worker import build_worker
from dalalbot.api.main import create_app

CHART = {
    "title": "TCS, INFY: growth", "kind": "growth", "symbols": ["TCS", "INFY"],
    "html_path": "C:/somewhere/tmp/charts/20261127-TCS-INFY-growth.html",
    "json_path": "C:/somewhere/tmp/charts/20261127-TCS-INFY-growth.json",
    "id": "20261127-TCS-INFY-growth",
    "spec": {"type": "recipe", "recipe": "growth", "symbols": ["TCS", "INFY"], "start_date": "2025-11-27",
             "end_date": None, "options": {}},
}
ANSWER = "TCS fell 25.53% while INFY fell 15.30%."


# ---------------------------------------------------------------- fakes


class ScriptedLLM(GenericFakeChatModel):
    # The fake LLM drops tool calls when streamed token by token (real providers don't), and the
    # API streams. So this one always answers in one piece.
    disable_streaming: bool = True

    def bind_tools(self, tools, **kwargs):
        return self


@tool
def find_stock(name: str) -> str:
    """Fake symbol lookup."""
    return f"{name.upper()} found"


def router_by_reports(prompt) -> Route:
    """Fake supervisor: data -> analyst -> viz -> finish, judged from this turn's reports,
    so it works for any number of questions."""
    current = prompt[-1].content.split("== Current question ==")[-1]
    for worker in ("data", "analyst", "viz"):
        if f"[{worker} report]" not in current:
            return Route(next=worker, task=f"{worker} task")
    return Route(next="finish")


def fake_worker(report: str, chart: dict | None = None):
    def run(_inputs):
        messages = [ToolMessage("Chart saved", tool_call_id="c1", name="make_chart", artifact=chart)] if chart else []
        return {"messages": messages + [AIMessage(report)]}

    return RunnableLambda(run)


def data_worker():
    """A REAL worker loop (fake LLM) so tool_call / tool_result events are streamed."""
    llm = ScriptedLLM(messages=itertools.cycle([
        AIMessage("", tool_calls=[{"name": "find_stock", "args": {"name": "tcs"}, "id": "t1"}]),
        AIMessage("TCS loaded"),
    ]))
    return build_worker(llm, [find_stock], lambda: "You are the data agent.", name="data")


def fake_team(responder=None):
    workers = {
        "data": data_worker(),
        "analyst": fake_worker("TCS -25.53%, INFY -15.30%"),
        "viz": fake_worker("growth chart made", chart=CHART),
    }
    responder = responder or GenericFakeChatModel(messages=itertools.repeat(AIMessage(ANSWER)))
    summarizer = GenericFakeChatModel(messages=itertools.repeat(AIMessage("They compared TCS and INFY.")))
    graph = build_team_graph(RunnableLambda(router_by_reports), workers, responder, InMemorySaver(), summarizer_llm=summarizer)
    return graph, summarizer


THREADS = [{"thread_id": "t1", "last_activity": "2026-11-27T06:30:00+00:00", "steps": 9}]


@pytest.fixture
def app():
    graph, summarizer = fake_team()
    return create_app(graph=graph, summarizer=summarizer, list_threads=lambda limit: THREADS[:limit])


@pytest.fixture
async def client(app):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        yield c


def parse_sse(body: str) -> list[tuple[str, dict]]:
    """Turn an SSE body ("event: x\\ndata: {...}\\n\\n" blocks) into (event, data) pairs."""
    events = []
    for block in body.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "event" in fields:
            events.append((fields["event"], json.loads(fields.get("data", "null"))))
    return events


async def chat(client, message="compare TCS and INFY", thread="t1"):
    response = await client.post(f"/threads/{thread}/chat", json={"message": message})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return parse_sse(response.text)


# ---------------------------------------------------------------- chat stream


async def test_chat_streams_every_step_in_order(client):
    events = await chat(client)
    names = [name for name, _ in events]
    assert names[0] == "thread" and names[-2:] == ["answer", "done"]
    steps = [n for n in names if n not in ("token",)]
    assert steps == [
        "thread",
        "route", "tool_call", "tool_result", "report",  # data (a real worker loop)
        "route", "report",                               # analyst
        "route", "report", "chart",                      # viz
        "route",                                         # finish
        "answer", "done",
    ]
    data = dict(events)
    assert data["tool_call"] == {"worker": "data", "tool": "find_stock", "args": {"name": "tcs"}}
    assert data["tool_result"]["text"] == "TCS found"
    assert [d["next"] for n, d in events if n == "route"] == ["data", "analyst", "viz", "finish"]


async def test_answer_tokens_stream_and_final_answer_has_chart_links(client):
    events = await chat(client)
    tokens = "".join(d["text"] for name, d in events if name == "token")
    assert tokens == ANSWER  # the responder's text, piece by piece
    answer = dict(events)["answer"]
    assert answer["text"] == ANSWER  # file links removed: the UI draws the chart itself
    assert answer["charts"] == [{
        "id": "20261127-TCS-INFY-growth", "spec": CHART["spec"],  # the spec rides along (Superset, M8)
        "title": "TCS, INFY: growth", "kind": "growth", "symbols": ["TCS", "INFY"],
        "html_url": "/charts/files/20261127-TCS-INFY-growth.html",
        "json_url": "/charts/files/20261127-TCS-INFY-growth.json",
    }]
    assert dict(events)["chart"] == answer["charts"][0]


async def test_a_failure_is_reported_inside_the_stream(app):
    class BrokenResponder:
        async def ainvoke(self, _prompt):
            raise RuntimeError("Groq is down")

    graph, summarizer = fake_team(responder=BrokenResponder())
    broken = create_app(graph=graph, summarizer=summarizer)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=broken), base_url="http://test") as c:
        events = await chat(c)
    assert [n for n, _ in events][-2:] == ["error", "done"]
    assert "Groq is down" in events[-2][1]["message"]
    assert not broken.state.busy_threads  # the thread is free again


async def test_busy_thread_gets_409(app, client):
    app.state.busy_threads.add("t1")
    response = await client.post("/threads/t1/chat", json={"message": "hi"})
    assert response.status_code == 409


@pytest.mark.parametrize("thread, body", [("t1", {"message": ""}), ("t1", {}), ("bad id!", {"message": "hi"})])
async def test_bad_requests_are_rejected(client, thread, body):
    response = await client.post(f"/threads/{thread}/chat", json=body)
    assert response.status_code in (404, 422)


# ---------------------------------------------------------------- threads + history


async def test_new_thread_ids_are_unique(client):
    a = (await client.post("/threads")).json()["thread_id"]
    b = (await client.post("/threads")).json()["thread_id"]
    assert a != b and a.startswith("chat-")


async def test_thread_list_has_titles(client):
    await chat(client, "compare TCS and INFY")
    threads = (await client.get("/threads")).json()
    assert threads == [{**THREADS[0], "title": "compare TCS and INFY"}]


async def test_history_reloads_questions_answers_and_charts(client):
    await chat(client, "compare TCS and INFY")
    history = (await client.get("/threads/t1/messages")).json()
    assert [m["role"] for m in history["messages"]] == ["user", "assistant"]
    assert history["messages"][0]["text"] == "compare TCS and INFY"
    assert history["messages"][1]["charts"][0]["html_url"] == "/charts/files/20261127-TCS-INFY-growth.html"
    assert history["summary"] == ""


async def test_history_of_unknown_thread_is_404(client):
    assert (await client.get("/threads/nope/messages")).status_code == 404


# ---------------------------------------------------------------- summarize + health + files


async def test_summarize_now(client):
    await chat(client, "compare TCS and INFY")
    await chat(client, "and over 5 years?")
    result = (await client.post("/threads/t1/summarize")).json()
    assert result == {"thread_id": "t1", "summary": "They compared TCS and INFY.", "folded_turns": 2}
    assert (await client.get("/threads/t1/messages")).json()["summary"] == "They compared TCS and INFY."
    assert (await client.post("/threads/nope/summarize")).status_code == 404


async def test_health(client):
    assert (await client.get("/health")).json() == {"status": "ok", "llm": "test"}


async def test_chart_files_are_served(tmp_path, monkeypatch):
    monkeypatch.setattr(charts, "CHART_DIR", tmp_path)
    (tmp_path / "my-chart.html").write_text("<html>chart</html>", encoding="utf-8")
    app = create_app(graph=fake_team()[0])
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        response = await c.get("/charts/files/my-chart.html")
    assert response.status_code == 200 and "chart" in response.text
