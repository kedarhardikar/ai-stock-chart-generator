"""Real-LLM test of the whole team (Groq by default), real data, Postgres-saved chat.

    uv run pytest -m llm      (uses free-tier quota: about 8-12 LLM calls)
"""

import asyncio
import re
import uuid
from pathlib import Path

import pytest
from langchain_core.messages import HumanMessage

from dalalbot.agents.team import FINAL_NAME, build_default_team
from dalalbot.checkpoint import open_checkpointer
from dalalbot.llm import get_llm

pytestmark = pytest.mark.llm


def test_team_compares_two_stocks_with_a_chart(tmp_path, monkeypatch):
    monkeypatch.setattr("dalalbot.charts.CHART_DIR", tmp_path)
    thread = f"test-llm-{uuid.uuid4().hex[:8]}"
    with open_checkpointer() as saver:
        try:
            graph = build_default_team(get_llm(), get_llm(fast=True), checkpointer=saver)
            state = asyncio.run(
                graph.ainvoke(
                    {"messages": [HumanMessage("Compare TCS and Infosys over the last year and show me a chart")],
                     "hops": 0, "next": "", "task": ""},
                    {"configurable": {"thread_id": thread}, "recursion_limit": 60},
                )  # fmt: skip
            )
        finally:
            saver.delete_thread(thread)

    reporters = [m.name for m in state["messages"] if getattr(m, "name", None)]
    assert {"data", "analyst", "viz"} <= set(reporters), reporters
    assert reporters[-1] == FINAL_NAME
    assert len(state["charts"]) >= 1 and Path(state["charts"][0]["html_path"]).exists()

    answer = state["messages"][-1].content
    # the only .html paths in the answer are real charts made in this turn (added by code)
    for path in re.findall(r"\S+\.html", answer):
        assert path in {c["html_path"] for c in state["charts"]}, path


def ask(question: str) -> dict:
    thread = f"test-llm-{uuid.uuid4().hex[:8]}"
    with open_checkpointer() as saver:
        try:
            graph = build_default_team(get_llm(), get_llm(fast=True), checkpointer=saver)
            return asyncio.run(
                graph.ainvoke(
                    {"messages": [HumanMessage(question)], "hops": 0, "next": "", "task": ""},
                    {"configurable": {"thread_id": thread}, "recursion_limit": 60},
                )
            )
        finally:
            saver.delete_thread(thread)


def test_team_compares_rsi_and_macd_with_numbers_and_charts(tmp_path, monkeypatch):
    monkeypatch.setattr("dalalbot.charts.CHART_DIR", tmp_path)
    state = ask("Compare the RSI and MACD of TCS and Infosys over the last year with a chart")
    tools_used = {m.name for m in state["messages"] if m.type == "tool"}  # worker tool calls aren't in team state
    kinds = {c["spec"]["recipe"] for c in state["charts"] if c.get("spec", {}).get("type") == "recipe"}
    assert kinds & {"rsi", "macd"}, [c["kind"] for c in state["charts"]]
    answer = state["messages"][-1].content
    assert "RSI" in answer and "MACD" in answer
    assert re.search(r"\d+\.\d", answer), answer  # real numbers, from the analyst's indicator table
    analyst = next(m.content for m in state["messages"] if getattr(m, "name", None) == "analyst")
    assert "RSI" in analyst, (tools_used, analyst)


def test_team_says_not_available_for_data_it_does_not_have():
    state = ask("Show me the FII and DII flows into Indian banks last month")
    reports = [(m.name, m.content) for m in state["messages"] if getattr(m, "name", None)]
    names = [n for n, _ in reports]
    assert "viz" not in names and "data" not in names, reports  # nothing was loaded or drawn
    assert state["charts"] == []
    assert any(n == "analyst" and c.startswith("NOT AVAILABLE") for n, c in reports), reports
    answer = state["messages"][-1].content.lower()
    assert "fii" in answer or "don't have" in answer or "not available" in answer, answer
