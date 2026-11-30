"""Real-LLM smoke tests: the full agent with the configured LLM (Groq by default) and real data.

Uses free-tier quota, so they only run when asked:
    uv run pytest -m llm
LLM answers vary in wording, so we check behaviour (which tools were used, numbers grounded in
tool output), not exact text.
"""

import asyncio
import json
import re

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from dalalbot.agents.analyst import build_analyst_graph
from dalalbot.llm import get_llm

pytestmark = pytest.mark.llm


def ask(question: str) -> list:
    graph = build_analyst_graph(get_llm())
    state = asyncio.run(
        graph.ainvoke({"messages": [HumanMessage(question)], "sql_failures": 0}, {"recursion_limit": 30})
    )
    return state["messages"]


def plain(text: str) -> str:
    """LLMs often write typographic dashes (non-breaking hyphen, minus sign); make them plain '-'."""
    return text.replace("‑", "-").replace("‐", "-").replace("−", "-").replace("–", "-")


def tools_used(messages) -> list[str]:
    return [c["name"] for m in messages if isinstance(m, AIMessage) for c in m.tool_calls]


def test_return_question_uses_the_maths_tool_and_quotes_its_numbers():
    messages = ask("What was TCS's total return over the last 3 years?")
    assert "analyze_stocks" in tools_used(messages)
    result = next(m for m in messages if isinstance(m, ToolMessage) and m.name == "analyze_stocks")
    true_value = json.loads(result.content)["stocks"]["TCS"]["total_return_pct"]
    answer = messages[-1].content
    # the exact tool number (e.g. -25.53) must appear in the answer, not a made-up one
    numbers = [float(x) for x in re.findall(r"-?\d+\.\d+", plain(answer))]
    assert any(abs(abs(n) - abs(true_value)) < 0.01 for n in numbers), answer


def test_question_about_missing_data_is_declined_without_searching():
    # a real question from a chat: we have no mutual fund data, so the right answer is "not available"
    messages = ask("In the last 2 months, equity mutual funds invested into which sectors by quantity?")
    assert "run_sql" not in tools_used(messages), tools_used(messages)
    assert re.search(r"not available|don't have|do not have|no data", messages[-1].content, re.I)


def test_sql_question_uses_run_sql():
    messages = ask("On which date did INFY have its highest ever trading volume?")
    assert "run_sql" in tools_used(messages)
    assert re.search(r"\d{4}-\d{2}-\d{2}|\d{1,2} \w+ \d{4}|\w+ \d{1,2},? \d{4}", plain(messages[-1].content))
