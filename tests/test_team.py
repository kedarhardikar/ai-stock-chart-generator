"""Unit tests for the M5 team graph: scripted router, fake workers, fake responder. No API, no DB."""

import asyncio

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

from dalalbot.agents.team import (
    FINAL_NAME,
    MAX_HOPS,
    Route,
    add_chart_links,
    build_team_graph,
    strip_file_paths,
    transcript,
)
from dalalbot.agents.worker import build_worker, is_bad_tool_call_error

# ---------------------------------------------------------------- fakes


class ScriptedLLM(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def router(*decisions: Route):
    """A fake supervisor LLM: returns the given decisions in order."""
    queue = list(decisions)
    return RunnableLambda(lambda _prompt: queue.pop(0) if queue else Route(next="finish"))


calls: list[tuple[str, str]] = []  # (worker, briefing) in call order


def fake_worker(name: str, report: str, chart: dict | None = None):
    def run(inputs):
        calls.append((name, inputs["messages"][0].content))
        messages = []
        if chart:
            messages.append(ToolMessage("Chart saved", tool_call_id="t1", name="make_chart", artifact=chart))
        messages.append(AIMessage(report))
        return {"messages": messages}

    return RunnableLambda(run)


def failing_worker(_inputs):
    raise RuntimeError("Yahoo is down")


CHART = {"title": "TCS, INFY: growth", "html_path": "C:/charts/real-chart.html", "kind": "growth", "symbols": ["TCS", "INFY"]}


def team(*decisions, answers=("final answer",), workers=None, checkpointer=None):
    calls.clear()
    workers = workers or {
        "data": fake_worker("data", "TCS and INFY loaded"),
        "analyst": fake_worker("analyst", "TCS -25.53%, INFY -15.30%"),
        "viz": fake_worker("viz", "growth chart made", chart=CHART),
    }
    responder = GenericFakeChatModel(messages=iter([AIMessage(a) for a in answers]))
    return build_team_graph(router(*decisions), workers, responder, checkpointer)


def ask(graph, question="compare TCS and INFY", thread="t1"):
    config = {"configurable": {"thread_id": thread}, "recursion_limit": 60}
    return asyncio.run(graph.ainvoke({"messages": [HumanMessage(question)], "hops": 0, "next": "", "task": ""}, config))


# ---------------------------------------------------------------- routing


def test_routes_through_workers_then_answers():
    graph = team(Route(next="data", task="load TCS, INFY"), Route(next="analyst", task="compare"), Route(next="finish"))
    state = ask(graph)
    assert [name for name, _ in calls] == ["data", "analyst"]
    assert "load TCS, INFY" in calls[0][1]  # the worker got the supervisor's task
    assert "TCS and INFY loaded" in calls[1][1]  # ...and the analyst saw the data report
    final = state["messages"][-1]
    assert final.name == FINAL_NAME and final.content == "final answer"
    assert [m.name for m in state["messages"] if isinstance(m, AIMessage)] == ["data", "analyst", FINAL_NAME]


def test_numbers_question_is_not_finished_without_the_analyst():
    # The router says "finish" right after the chart, but also says the question needs numbers.
    graph = team(
        Route(question_needs_numbers=True, next="viz", task="chart"),
        Route(question_needs_numbers=True, next="finish"),  # code overrides this to the analyst
        Route(question_needs_numbers=True, next="finish"),  # now allowed: analyst has reported
    )
    ask(graph)
    assert [name for name, _ in calls] == ["viz", "analyst"]


def test_chart_request_is_not_finished_without_viz():
    # The router stops after the analyst's numbers, but also says the user asked for a chart.
    graph = team(
        Route(question_needs_numbers=True, question_wants_chart=True, next="analyst", task="RSI of TCS"),
        Route(question_needs_numbers=True, question_wants_chart=True, next="finish"),  # code sends this to viz
        Route(question_needs_numbers=True, question_wants_chart=True, next="finish"),  # now allowed
    )
    state = ask(graph, "show the RSI of TCS and a heatmap")
    assert [name for name, _ in calls] == ["analyst", "viz"]
    assert len(state["charts"]) == 1


def test_chart_request_for_missing_data_can_finish_without_viz():
    workers = {
        "data": fake_worker("data", "unused"),
        "analyst": fake_worker("analyst", "NOT AVAILABLE: dalalbot has no FII/DII flow data."),
        "viz": fake_worker("viz", "unused", chart=CHART),
    }
    graph = team(
        Route(question_wants_chart=True, next="analyst", task="check whether this data exists"),
        Route(question_wants_chart=True, next="finish"),  # allowed: the data doesn't exist
        workers=workers,
    )
    state = ask(graph, "chart the FII flows")
    assert [name for name, _ in calls] == ["analyst"]
    assert state.get("charts", []) == []


def test_small_talk_can_finish_without_the_analyst():
    ask(team(Route(question_needs_numbers=False, next="finish")), "hi!")
    assert calls == []


def test_router_that_keeps_failing_falls_back_to_an_answer():
    def broken(_prompt):
        raise ValueError("model answered in prose instead of Route")

    responder = GenericFakeChatModel(messages=iter([AIMessage("best effort answer")]))
    graph = build_team_graph(RunnableLambda(broken), {}, responder)
    state = ask(graph)
    assert state["messages"][-1].content == "best effort answer"


def test_hop_limit_forces_an_answer():
    graph = team(*[Route(next="data", task="again") for _ in range(20)])  # a router stuck in a loop
    state = ask(graph)
    assert len(calls) == MAX_HOPS
    assert state["messages"][-1].name == FINAL_NAME


def test_failed_worker_becomes_a_report_not_a_crash():
    workers = {"data": RunnableLambda(failing_worker), "analyst": fake_worker("analyst", "-"), "viz": fake_worker("viz", "-")}
    state = ask(team(Route(next="data", task="load"), Route(next="finish"), workers=workers))
    report = next(m for m in state["messages"] if getattr(m, "name", None) == "data")
    assert report.content.startswith("FAILED") and "Yahoo is down" in report.content
    assert state["messages"][-1].name == FINAL_NAME


# ---------------------------------------------------------------- charts: links come from code, not the LLM


def test_chart_made_this_turn_is_linked():
    graph = team(Route(next="viz", task="chart"), Route(next="finish"), answers=["TCS lagged INFY."])
    state = ask(graph)
    assert "C:/charts/real-chart.html" in state["messages"][-1].content
    assert state["charts"] == [CHART]


def test_invented_chart_path_is_removed():
    # Turn 1 makes a real chart; in turn 2 no chart is made but the "LLM" invents a path anyway.
    graph = team(
        Route(next="viz", task="chart"), Route(next="finish"),
        Route(next="analyst", task="axis"), Route(next="finish"),
        answers=["chart below", "Axis did well.\n\n**Chart**\nC:/charts/made-up-AXIS.html"],
        checkpointer=InMemorySaver(),
    )  # fmt: skip
    ask(graph, "chart TCS vs INFY")
    state = ask(graph, "and Axis?")
    final = state["messages"][-1].content
    assert final == "Axis did well."  # the fake path AND its empty heading are gone, no link added


def test_strip_and_add_helpers():
    assert strip_file_paths("Answer\n`D:\\x\\y.html`\nmore") == "Answer\nmore"
    assert add_chart_links("A", []) == "A"
    assert add_chart_links("A", [CHART]).endswith("- TCS, INFY: growth: C:/charts/real-chart.html")


# ---------------------------------------------------------------- memory + transcript


def test_transcript_keeps_old_answers_but_not_old_worker_reports():
    messages = [
        HumanMessage("q1"), AIMessage("old data report", name="data"), AIMessage("a1", name=FINAL_NAME),
        HumanMessage("q2"), AIMessage("new data report", name="data"),
    ]  # fmt: skip
    text = transcript(messages)
    assert "User: q1" in text and "dalalbot: a1" in text
    assert "old data report" not in text  # earlier turns: question + answer only (saves tokens)
    assert "[data report]: new data report" in text


def test_conversation_survives_a_restart():
    saver = InMemorySaver()  # stands in for Postgres here; the real one is tested in integration
    ask(team(Route(next="finish"), answers=["first"], checkpointer=saver), "q1")
    # a brand-new graph object (like restarting the program) with the same saver and thread id
    state = ask(team(Route(next="finish"), answers=["second"], checkpointer=saver), "q2")
    assert [m.content for m in state["messages"]] == ["q1", "first", "q2", "second"]


# ---------------------------------------------------------------- worker: recovering from a bad tool call


class FlakyLLM(ScriptedLLM):
    """First call fails like Groq does when the model calls a tool it doesn't have."""

    failures_left: int = 1

    async def ainvoke(self, messages, *args, **kwargs):
        if self.failures_left:
            self.failures_left -= 1
            raise RuntimeError("Error code: 400 - tool_use_failed: attempted to call tool 'run_sql' which was not in request.tools")
        assert "Your ONLY tools are" in messages[-1].content  # it was told what it has
        return await super().ainvoke(messages, *args, **kwargs)


def test_worker_retries_after_calling_a_tool_it_does_not_have():
    worker = build_worker(FlakyLLM(messages=iter([AIMessage("recovered")])), [], lambda: "prompt")
    state = asyncio.run(worker.ainvoke({"messages": [HumanMessage("go")], "sql_failures": 0}))
    assert state["messages"][-1].content == "recovered"


class BrokenLLM(ScriptedLLM):
    async def ainvoke(self, *args, **kwargs):
        raise RuntimeError("rate limit exceeded")


def test_other_errors_are_not_swallowed():
    assert is_bad_tool_call_error(RuntimeError("code: tool_use_failed"))
    assert not is_bad_tool_call_error(RuntimeError("rate limit exceeded"))
    worker = build_worker(BrokenLLM(messages=iter([])), [], lambda: "prompt")
    with pytest.raises(RuntimeError, match="rate limit"):  # real problems still surface
        asyncio.run(worker.ainvoke({"messages": [HumanMessage("go")], "sql_failures": 0}))


def test_strip_chart_links_undoes_add_chart_links():
    from dalalbot.agents.team import strip_chart_links

    for charts in ([CHART], [CHART, CHART]):
        assert strip_chart_links(add_chart_links("TCS fell.\n\n| a | b |", charts)) == "TCS fell.\n\n| a | b |"
    assert strip_chart_links("No chart here.") == "No chart here."
