"""Integration: chats really are saved in Postgres and survive a restart; live quotes work.

    uv run pytest -m integration
"""

import asyncio
import uuid

import psycopg
import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda

from dalalbot.agents.team import Route, build_team_graph
from dalalbot.agents.tools import get_live_quote, make_chart
from dalalbot.checkpoint import list_threads, open_checkpointer
from dalalbot.db import connect

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module", autouse=True)
def database_up():
    try:
        with connect("app", dbname="agent") as conn:
            conn.execute("SELECT 1")
    except (psycopg.OperationalError, RuntimeError) as e:
        pytest.skip(f"database not ready ({e})")


def tiny_team(answer: str, saver):
    """A team whose router finishes immediately and whose responder says `answer`."""
    responder = GenericFakeChatModel(messages=iter([AIMessage(answer)]))
    return build_team_graph(RunnableLambda(lambda _: Route(next="finish")), {}, responder, saver)


def turn(graph, question, thread):
    config = {"configurable": {"thread_id": thread}}
    return asyncio.run(graph.ainvoke({"messages": [HumanMessage(question)], "hops": 0, "next": "", "task": ""}, config))


def test_conversation_is_saved_in_postgres_and_resumes_after_restart():
    thread = f"test-{uuid.uuid4().hex[:8]}"
    try:
        with open_checkpointer() as saver:  # first "program run"
            turn(tiny_team("first answer", saver), "first question", thread)
        with open_checkpointer() as saver:  # a NEW connection = like restarting the program
            state = turn(tiny_team("second answer", saver), "second question", thread)
        assert [m.content for m in state["messages"]] == ["first question", "first answer", "second question", "second answer"]
        assert thread in [t["thread_id"] for t in list_threads(limit=100)]
    finally:
        with open_checkpointer() as saver:
            saver.delete_thread(thread)


def test_reader_login_cannot_read_saved_chats():
    with pytest.raises(psycopg.OperationalError, match="permission denied"):
        connect("reader", dbname="agent")


def test_live_quote_tool_real():
    """Needs internet (Yahoo)."""
    out = asyncio.run(get_live_quote.ainvoke({"symbols": ["NIFTY50", "NOTREAL"]}))
    assert "NIFTY50:" in out and "prev close" in out
    assert "NOTREAL: unknown symbol" in out


def test_make_chart_tool_real(tmp_path, monkeypatch):
    monkeypatch.setattr("dalalbot.charts.CHART_DIR", tmp_path)  # keep test charts out of tmp/charts
    # Invoking with a full tool call returns the ToolMessage, including the artifact (chart details).
    call = {"type": "tool_call", "id": "1", "name": "make_chart",
            "args": {"symbols": ["TCS", "INFY"], "kind": "growth", "start_date": "2025-01-01"}}  # fmt: skip
    msg = make_chart.invoke(call)
    assert "Chart saved" in msg.content
    assert msg.artifact["html_path"].startswith(str(tmp_path))
    assert msg.artifact["symbols"] == ["TCS", "INFY"]
