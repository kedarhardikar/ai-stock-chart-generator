"""A reusable "worker" agent: an LLM with tools, looping until it has an answer.

This is M4's analyst loop made generic, so the data, analyst and viz agents (M5) all share it:

                 ┌──────────┐  tool calls   ┌────────────┐
     START ────▶ │  agent   │ ────────────▶ │   tools    │
                 │  (LLM)   │ ◀──────────── │ (run them) │
                 └────┬─────┘   < 3 SQL     └─────┬──────┘
                      │ no tool calls   failures  │ 3 SQL failures in a row
                      ▼                           ▼
                     END ◀──────────────────  give_up

The failure counter only matters for workers with tools that write SQL or chart specs (RETRIED_TOOLS):
their error text goes back to the LLM to fix, but after 3 failures in a row the worker stops.
"""

from collections.abc import Callable
from typing import Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from dalalbot.agents.tools import CHART_ERROR_PREFIX, SQL_ERROR_PREFIX

MAX_SQL_FAILURES = 3
BAD_TOOL_CALL_RETRIES = 2
RETRIED_TOOLS = {"run_sql", "make_sql_chart", "make_chart"}
FAILURE_PREFIXES = (SQL_ERROR_PREFIX, CHART_ERROR_PREFIX)


def is_bad_tool_call_error(error: Exception) -> bool:
    """Did the provider reject the reply because the model called an unknown/invalid tool?
    (Groq: HTTP 400 with code 'tool_use_failed'.)"""
    text = str(error).lower()
    return "tool_use_failed" in text or "tool call validation failed" in text


class WorkerState(MessagesState):
    """The conversation (`messages`, from MessagesState) plus our own counter."""

    sql_failures: int  # consecutive failed SQL / chart-spec calls in the current question


def build_worker(
    llm: BaseChatModel,
    tools: list[BaseTool],
    system_prompt: Callable[[], str],
    checkpointer: BaseCheckpointSaver | None = None,
    name: str = "worker",
):
    """Compile a tool-using agent loop. `system_prompt` is a function so it can include today's date."""
    model = llm.bind_tools(tools)
    tool_node = ToolNode(tools)
    tool_names = ", ".join(t.name for t in tools)

    async def agent(state: WorkerState) -> dict:
        messages = [SystemMessage(system_prompt()), *state["messages"]]
        for attempt in range(BAD_TOOL_CALL_RETRIES + 1):
            try:
                response = await model.ainvoke(messages)
                return {"messages": [response]}
            except Exception as e:
                # Free models sometimes call a tool they weren't given; the provider then rejects the
                # reply. Tell the model what it actually has and let it try again.
                if not is_bad_tool_call_error(e) or attempt == BAD_TOOL_CALL_RETRIES:
                    raise
                messages = [
                    *messages,
                    HumanMessage(
                        f"(note from the system) Your last reply called a tool you don't have. "
                        f"Your ONLY tools are: {tool_names}. If none of them fits, answer in plain text."
                    ),
                ]
        raise AssertionError("unreachable")

    async def run_tools(state: WorkerState) -> dict:
        result = await tool_node.ainvoke({"messages": state["messages"]})
        failures = state.get("sql_failures", 0)
        for message in result["messages"]:
            if isinstance(message, ToolMessage) and message.name in RETRIED_TOOLS:
                failed = str(message.content).startswith(FAILURE_PREFIXES)
                failures = failures + 1 if failed else 0
        return {"messages": result["messages"], "sql_failures": failures}

    def give_up(state: WorkerState) -> dict:
        last = next(
            (m for m in reversed(state["messages"]) if isinstance(m, ToolMessage) and m.name in RETRIED_TOOLS), None
        )
        last_error = last.content if last else ""
        what = "chart" if last is not None and last.name != "run_sql" else "database query"
        text = (
            f"Sorry, I couldn't write a working {what} after {MAX_SQL_FAILURES} attempts, "
            f"so I stopped rather than guess. The last error was:\n{last_error}\n"
            "Try rephrasing the question, or ask for something more specific."
        )
        return {"messages": [AIMessage(text)], "sql_failures": 0}

    def after_agent(state: WorkerState) -> Literal["tools", "__end__"]:
        last = state["messages"][-1]
        return "tools" if isinstance(last, AIMessage) and last.tool_calls else END

    def after_tools(state: WorkerState) -> Literal["agent", "give_up"]:
        return "give_up" if state.get("sql_failures", 0) >= MAX_SQL_FAILURES else "agent"

    graph = StateGraph(WorkerState)
    graph.add_node("agent", agent)
    graph.add_node("tools", run_tools)
    graph.add_node("give_up", give_up)
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", after_agent)
    graph.add_conditional_edges("tools", after_tools)
    graph.add_edge("give_up", END)
    return graph.compile(checkpointer=checkpointer, name=name)
