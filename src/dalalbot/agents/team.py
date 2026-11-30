"""M5: the dalalbot team. A supervisor routes each question through specialist workers.

                 START ──▶ memory (M6: folds long chats into a running summary)
                                   │
                         ┌─────────▼──────────┐
              ┌────────▶ │     supervisor     │ ──── finish ────┐
              │          │ (fast LLM, decides │                 ▼
              │          │  who works next)   │           ┌───────────┐
              │          └──┬───────┬───────┬─┘           │ responder │──▶ END
              │        data │analyst│   viz │             │ (writes   │
              │             ▼       ▼       ▼             │  answer)  │
              │         ┌──────┐┌───────┐┌─────┐          └───────────┘
              └──────── │ data ││analyst││ viz │   each worker is a small agent with its
                        └──────┘└───────┘└─────┘   own tools and its own tool-calling loop

- Workers keep their tool calls private and add ONE short report to the shared conversation.
  That keeps the supervisor's input small (and the free LLM quota safe).
- `hops` counts supervisor decisions per question; after MAX_HOPS it must finish.
- Charts made by the viz worker are collected in `charts` (paths + details) for the UI.
- `summary` + `summarized_upto`: older turns the LLMs see only as a summary (see memory.py).
"""

import operator
import re
from typing import Annotated, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import Runnable
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, MessagesState, StateGraph
from pydantic import BaseModel, Field

from dalalbot.agents.memory import FINAL_NAME, KEEP_RECENT_TURNS, fold, needs_summary
from dalalbot.agents.prompts import (
    DATA_PROMPT,
    NO_DATA_REPLY,
    RESPONDER_PROMPT,
    SUPERVISOR_PROMPT,
    TEAM_ANALYST_PROMPT,
    VIZ_PROMPT,
    with_today,
)
from dalalbot.agents.tools import DATA_TOOLS, TEAM_ANALYST_TOOLS, VIZ_TOOLS
from dalalbot.agents.worker import build_worker

WORKERS = ("data", "analyst", "viz")
MAX_HOPS = 6  # supervisor decisions per question
ROUTER_ATTEMPTS = 2  # tries per decision before falling back to "finish"
PAST_TURNS_SHOWN = 4  # earlier question/answer pairs included as context
# FINAL_NAME ("dalalbot") is the name on final answers; worker reports carry the worker's name.


class Route(BaseModel):
    """The supervisor's decision (structured output: the LLM must fill exactly these fields).
    The two questions come first so the model answers them before choosing `next`."""

    question_needs_numbers: bool = Field(
        default=False,
        description="Does the user's current question ask how stocks performed, to compare them, or for any number?",
    )
    question_wants_chart: bool = Field(
        default=False,
        description="Does the user's current question ask for a chart, graph, plot, heatmap or anything visual?",
    )
    next: Literal["data", "analyst", "viz", "finish"] = Field(description="who works next")
    task: str = Field(default="", description="a clear, specific instruction for that worker (empty for finish)")


class TeamState(MessagesState):
    next: str
    task: str
    hops: int
    charts: Annotated[list[dict], operator.add]  # every chart made in this chat (appended)
    summary: str  # running summary of the turns before `summarized_upto`
    summarized_upto: int  # messages before this index are covered by `summary`


# ---------------------------------------------------------------- building the transcript


def _text(message: BaseMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    return "".join(b.get("text", "") for b in message.content if isinstance(b, dict))


def transcript(
    messages: list[BaseMessage], past_turns: int = PAST_TURNS_SHOWN, summary: str = "", summarized_upto: int = 0
) -> str:
    """The conversation as plain text for the supervisor, workers and responder: the running
    summary, earlier turns as question + final answer only, the current turn with every worker report."""
    last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
    earlier, current = messages[summarized_upto:last_human], messages[last_human:]

    lines: list[str] = []
    if summary:
        lines += ["== Summary of the earlier conversation ==", summary, ""]
    old = [m for m in earlier if isinstance(m, HumanMessage) or getattr(m, "name", None) == FINAL_NAME]
    old = old[-2 * past_turns :]
    if old:
        lines.append("== Earlier in this conversation ==")
        lines += [f"{'User' if isinstance(m, HumanMessage) else 'dalalbot'}: {_text(m)}" for m in old]
        lines.append("")
    lines.append("== Current question ==")
    for m in current:
        if isinstance(m, HumanMessage):
            lines.append(f"User: {_text(m)}")
        else:
            lines.append(f"[{getattr(m, 'name', None) or 'assistant'} report]: {_text(m)}")
    return "\n".join(lines)


# ---------------------------------------------------------------- chart links (added by code, not the LLM)

_CHART_HEADING = re.compile(r"^\W*(charts?|visuali[sz]ation)\W*$", re.IGNORECASE)


def _this_turn(messages: list[BaseMessage]) -> list[BaseMessage]:
    last_human = max((i for i, m in enumerate(messages) if isinstance(m, HumanMessage)), default=-1)
    return messages[last_human + 1 :]


def charts_this_turn(messages: list[BaseMessage]) -> list[dict]:
    return [c for m in _this_turn(messages) for c in m.additional_kwargs.get("charts", [])]


def reported_this_turn(messages: list[BaseMessage], worker: str) -> bool:
    return any(getattr(m, "name", None) == worker for m in _this_turn(messages))


def stopped_this_turn(messages: list[BaseMessage]) -> bool:
    """Did a worker report this turn that the data doesn't exist, or that it failed?"""
    return any(
        getattr(m, "name", None) in WORKERS and _text(m).lstrip().startswith((NO_DATA_REPLY, "FAILED"))
        for m in _this_turn(messages)
    )


def strip_file_paths(text: str) -> str:
    """Remove any lines where the LLM wrote a chart file path (it may have made one up),
    and a now-empty "Chart" heading."""
    lines = [line for line in text.splitlines() if ".html" not in line.lower()]
    while lines and (not lines[-1].strip() or _CHART_HEADING.match(lines[-1])):
        lines.pop()
    return "\n".join(lines)


CHART_LINKS_HEADING = "(open in a browser):"


def add_chart_links(text: str, charts: list[dict]) -> str:
    if not charts:
        return text
    links = "\n".join(f"- {c['title']}: {c['html_path']}" for c in charts)
    return f"{text}\n\nChart{'s' if len(charts) > 1 else ''} {CHART_LINKS_HEADING}\n{links}"


def strip_chart_links(text: str) -> str:
    """Undo add_chart_links, for the web UI: it draws the charts itself (and can't open D:\\ paths)."""
    head, sep, _links = text.rpartition(f" {CHART_LINKS_HEADING}\n")
    if not sep:
        return text
    return head.rsplit("\n\nChart", 1)[0]


# ---------------------------------------------------------------- the graph


def state_transcript(state: TeamState) -> str:
    return transcript(state["messages"], summary=state.get("summary", ""), summarized_upto=state.get("summarized_upto", 0))


def build_team_graph(
    router: Runnable,
    workers: dict[str, Runnable],
    responder_llm: BaseChatModel,
    checkpointer: BaseCheckpointSaver | None = None,
    summarizer_llm: BaseChatModel | None = None,
):
    """`router` returns a Route; each worker takes {"messages": [...]} and returns its final
    messages. Passed in (not built here) so tests can use fakes; see build_default_team().
    `summarizer_llm` writes the running summary (defaults to the responder's model)."""
    summarizer = summarizer_llm or responder_llm

    async def memory(state: TeamState) -> dict:
        if not needs_summary(state["messages"], state.get("summarized_upto", 0)):
            return {}
        try:
            return await fold(summarizer, state, keep_turns=KEEP_RECENT_TURNS) or {}
        except Exception:  # a failed summary is not worth failing the question for
            return {}

    async def supervisor(state: TeamState) -> dict:
        hops = state.get("hops", 0)
        if hops >= MAX_HOPS:
            return {"next": "finish", "task": ""}
        prompt = [SystemMessage(with_today(SUPERVISOR_PROMPT)()), HumanMessage(state_transcript(state))]
        decision = None
        for _ in range(ROUTER_ATTEMPTS):
            try:
                decision = await router.ainvoke(prompt)
                break
            except Exception:  # e.g. the model answered in prose instead of filling in Route
                continue
        if decision is None:  # routing kept failing: answer with whatever the team has so far
            return {"next": "finish", "task": "", "hops": hops + 1}
        next_step, task = decision.next, decision.task
        # The LLM judges, the code enforces: a question that needs numbers is never finished
        # without an analyst report (small routing models sometimes stop after the chart).
        if next_step == "finish" and decision.question_needs_numbers and not reported_this_turn(state["messages"], "analyst"):
            next_step = "analyst"
            task = task or "Answer the user's current question with the key numbers and their dates."
        # Same for charts: a request for a chart is not finished until viz has reported,
        # unless the team found the data doesn't exist (NOT AVAILABLE) or a worker failed.
        elif (
            next_step == "finish"
            and decision.question_wants_chart
            and not reported_this_turn(state["messages"], "viz")
            and not stopped_this_turn(state["messages"])
        ):
            next_step = "viz"
            task = task or "Draw the chart(s) the user asked for in their current question."
        return {"next": next_step, "task": task, "hops": hops + 1}

    def make_worker_node(name: str):
        async def run(state: TeamState) -> dict:
            briefing = f"{state_transcript(state)}\n\n== Your task (from the supervisor) ==\n{state['task']}"
            try:
                result = await workers[name].ainvoke(
                    {"messages": [HumanMessage(briefing)], "sql_failures": 0}, {"recursion_limit": 30}
                )
            except Exception as e:  # one worker failing must not crash the whole chat
                error = " ".join(str(e).split())[:300]
                return {"messages": [AIMessage(f"FAILED: I could not finish this task ({type(e).__name__}: {error})", name=name)]}
            charts = [
                m.artifact for m in result["messages"] if isinstance(m, ToolMessage) and isinstance(m.artifact, dict)
            ]
            # The charts ride along on the report, so the responder knows exactly which ones THIS turn made.
            report = AIMessage(
                _text(result["messages"][-1]) or "(no report)",
                name=name,
                additional_kwargs={"charts": charts} if charts else {},
            )
            return {"messages": [report], "charts": charts}

        return run

    async def responder(state: TeamState) -> dict:
        prompt = [SystemMessage(RESPONDER_PROMPT), HumanMessage(state_transcript(state))]
        answer = await responder_llm.ainvoke(prompt)
        text = add_chart_links(strip_file_paths(_text(answer)), charts_this_turn(state["messages"]))
        return {"messages": [AIMessage(text, name=FINAL_NAME)]}

    def route(state: TeamState) -> Literal["data", "analyst", "viz", "responder"]:
        return state["next"] if state.get("next") in WORKERS else "responder"

    graph = StateGraph(TeamState)
    graph.add_node("memory", memory)
    graph.add_node("supervisor", supervisor)
    for name in WORKERS:
        graph.add_node(name, make_worker_node(name))
        graph.add_edge(name, "supervisor")
    graph.add_node("responder", responder)
    graph.add_edge(START, "memory")
    graph.add_edge("memory", "supervisor")
    graph.add_conditional_edges("supervisor", route)
    graph.add_edge("responder", END)
    return graph.compile(checkpointer=checkpointer)


def build_default_team(main_llm: BaseChatModel, fast_llm: BaseChatModel, checkpointer=None):
    """The real team: fast model routes, main model does the work and writes the answer."""
    workers = {
        "data": build_worker(main_llm, DATA_TOOLS, with_today(DATA_PROMPT), name="data"),
        "analyst": build_worker(main_llm, TEAM_ANALYST_TOOLS, with_today(TEAM_ANALYST_PROMPT), name="analyst"),
        "viz": build_worker(main_llm, VIZ_TOOLS, with_today(VIZ_PROMPT), name="viz"),
    }
    # json_schema: the provider constrains the reply to Route's JSON, so the model can't answer in
    # prose (the default tool-call method failed on Groq when it did). It also avoids forced tool
    # calls, which Claude Opus/Sonnet 5.5 reject.
    router = fast_llm.with_structured_output(Route, method="json_schema")
    return build_team_graph(router, workers, main_llm, checkpointer, summarizer_llm=fast_llm)
