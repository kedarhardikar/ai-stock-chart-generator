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
