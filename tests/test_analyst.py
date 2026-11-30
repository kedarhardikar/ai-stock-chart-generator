"""Unit tests for the analyst graph, using a SCRIPTED fake LLM and fake tools.

No API calls, no database: we decide exactly what the "LLM" says at each step, then check the
graph routes correctly - especially the SQL self-repair loop and the give-up rule.
"""

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from dalalbot.agents.analyst import MAX_SQL_FAILURES, build_analyst_graph
from dalalbot.agents.tools import SQL_ERROR_PREFIX


class ScriptedLLM(GenericFakeChatModel):
    """Replies with the given messages, in order. LangChain's fake model can't bind tools, so
    we add a bind_tools that just returns itself."""

    def bind_tools(self, tools, **kwargs):
        return self


def scripted(*replies: AIMessage) -> ScriptedLLM:
    return ScriptedLLM(messages=iter(replies))


def calls_sql(query: str, call_id: str) -> AIMessage:
    return AIMessage("", tool_calls=[{"name": "run_sql", "args": {"query": query}, "id": call_id}])


sql_log: list[str] = []


@tool
def run_sql(query: str) -> str:
    """Fake run_sql: queries mentioning 'adjclose' (a typo) fail, everything else works."""
    sql_log.append(query)
    if "adjclose" in query:
        return f'{SQL_ERROR_PREFIX} the database rejected the query: column "adjclose" does not exist.'
    return "1 rows:\nmax\n4,553.75"


def run(graph, question: str = "q") -> dict:
    import asyncio

    sql_log.clear()
    return asyncio.run(
        graph.ainvoke({"messages": [HumanMessage(question)], "sql_failures": 0}, {"recursion_limit": 30})
    )


def test_direct_answer_needs_no_tools():
    graph = build_analyst_graph(scripted(AIMessage("Hello! Ask me about NSE stocks.")), tools=[run_sql])
    result = run(graph, "hi")
    assert result["messages"][-1].content == "Hello! Ask me about NSE stocks."
    assert sql_log == []


def test_bad_sql_is_repaired_on_the_next_try():
    llm = scripted(
        calls_sql("SELECT max(adjclose) FROM raw.daily_prices", "c1"),  # typo -> error
        calls_sql("SELECT max(adj_close) FROM raw.daily_prices", "c2"),  # LLM fixes it after reading the error
        AIMessage("The highest adjusted close was 4,553.75."),
    )
    result = run(build_analyst_graph(llm, tools=[run_sql]))
    assert len(sql_log) == 2
    tool_results = [m.content for m in result["messages"] if isinstance(m, ToolMessage)]
    assert tool_results[0].startswith(SQL_ERROR_PREFIX)  # the LLM was shown the error...
    assert "4,553.75" in tool_results[1]  # ...and its second query worked
    assert result["sql_failures"] == 0  # success resets the counter
    assert result["messages"][-1].content == "The highest adjusted close was 4,553.75."


def test_gives_up_after_three_failures_in_a_row():
    llm = scripted(*[calls_sql("SELECT adjclose FROM raw.daily_prices", f"c{i}") for i in range(10)])
    result = run(build_analyst_graph(llm, tools=[run_sql]))
    assert len(sql_log) == MAX_SQL_FAILURES  # stopped, did not loop 10 times
    final = result["messages"][-1].content
    assert "couldn't write a working database query" in final
    assert 'column "adjclose" does not exist' in final  # tells the user why


def test_failures_only_count_when_consecutive():
    llm = scripted(
        calls_sql("SELECT adjclose FROM raw.daily_prices", "c1"),  # fail 1
        calls_sql("SELECT adjclose FROM raw.daily_prices", "c2"),  # fail 2
        calls_sql("SELECT adj_close FROM raw.daily_prices", "c3"),  # success -> counter back to 0
        calls_sql("SELECT adjclose FROM raw.daily_prices", "c4"),  # fail 1 again
        AIMessage("done"),
    )
    result = run(build_analyst_graph(llm, tools=[run_sql]))
    assert len(sql_log) == 4
    assert result["messages"][-1].content == "done"  # did NOT give up


def test_memory_across_questions_with_a_checkpointer():
    import asyncio

    from langgraph.checkpoint.memory import InMemorySaver

    graph = build_analyst_graph(scripted(AIMessage("first answer"), AIMessage("second answer")), tools=[run_sql],
                                checkpointer=InMemorySaver())  # fmt: skip
    config = {"configurable": {"thread_id": "t1"}}
    asyncio.run(graph.ainvoke({"messages": [HumanMessage("q1")], "sql_failures": 0}, config))
    state = asyncio.run(graph.ainvoke({"messages": [HumanMessage("q2")], "sql_failures": 0}, config))
    contents = [m.content for m in state["messages"]]
    assert contents == ["q1", "first answer", "q2", "second answer"]  # the 2nd turn saw the 1st
