"""Unit tests for conversation memory (M6): when turns are folded into the running summary,
what the LLMs then see, and the "Summarize now" action. Fake LLMs, no API, no DB."""

import itertools

import pytest
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableLambda
from langgraph.checkpoint.memory import InMemorySaver

from dalalbot.agents.events import thread_config, turn_inputs
from dalalbot.agents.memory import (
    FINAL_NAME,
    KEEP_RECENT_TURNS,
    SUMMARIZE_AFTER_TURNS,
    fold_point,
    needs_summary,
    summarize_thread,
    turns_as_text,
)
from dalalbot.agents.team import Route, build_team_graph, transcript


def turns(n: int, current: bool = False) -> list:
    """n finished turns (question + final answer), optionally plus a question being answered now."""
    messages = []
    for i in range(1, n + 1):
        messages += [HumanMessage(f"question {i}"), AIMessage(f"answer {i}", name=FINAL_NAME)]
    if current:
        messages.append(HumanMessage(f"question {n + 1}"))
    return messages


def numbered(prefix: str) -> GenericFakeChatModel:
    """A fake LLM that answers "<prefix> 1", "<prefix> 2", ... forever."""
    return GenericFakeChatModel(messages=(AIMessage(f"{prefix} {i}") for i in itertools.count(1)))


class BrokenLLM:
    async def ainvoke(self, _prompt):
        raise RuntimeError("rate limited")


def chat_graph(summarizer=None):
    finish = RunnableLambda(lambda _prompt: Route(next="finish"))  # small talk: straight to the answer
    return build_team_graph(finish, {}, numbered("answer"), InMemorySaver(), summarizer_llm=summarizer or numbered("summary"))


async def ask_n(graph, n: int, thread: str = "t1") -> dict:
    for i in range(1, n + 1):
        await graph.ainvoke(turn_inputs(f"question {i}"), thread_config(thread))
    return (await graph.aget_state(thread_config(thread))).values


# ---------------------------------------------------------------- deciding what to fold


def test_nothing_to_fold_in_a_short_chat():
    assert not needs_summary(turns(SUMMARIZE_AFTER_TURNS - 1, current=True), upto=0)
    assert fold_point(turns(KEEP_RECENT_TURNS, current=True), upto=0, keep_turns=KEEP_RECENT_TURNS) is None


def test_fold_keeps_the_recent_turns_word_for_word():
    messages = turns(4, current=True)  # 4 finished turns + the current question
    assert needs_summary(messages, upto=0)
    # keep turns 3 and 4: fold up to where question 3 starts
    assert fold_point(messages, upto=0, keep_turns=2) == messages.index(next(m for m in messages if m.content == "question 3"))


def test_the_current_question_is_never_folded():
    messages = turns(3, current=True)
    assert fold_point(messages, upto=0, keep_turns=0) == len(messages) - 1
    assert fold_point(turns(3), upto=0, keep_turns=0) == 6  # between requests: everything


def test_transcript_shows_summary_instead_of_folded_turns():
    messages = turns(3, current=True)
    text = transcript(messages, summary="User compared TCS and INFY.", summarized_upto=4)
    assert "== Summary of the earlier conversation ==\nUser compared TCS and INFY." in text
    assert "question 1" not in text and "answer 2" not in text  # folded
    assert "question 3" in text and "answer 3" in text and "question 4" in text  # kept


def test_summariser_never_sees_chart_file_paths():
    answer = "IRCTC fell 33.53%.\n\nChart (open in a browser):\n- IRCTC: growth: D:/x/tmp/charts/a.html"
    text = turns_as_text([HumanMessage("IRCTC vs NIFTY?"), AIMessage(answer, name=FINAL_NAME)])
    assert "IRCTC fell 33.53%." in text and ".html" not in text


# ---------------------------------------------------------------- inside the team graph


async def test_long_chat_is_summarised_automatically():
    values = await ask_n(chat_graph(), SUMMARIZE_AFTER_TURNS + 1)
    assert values["summary"] == "summary 1"
    # all messages are still saved (the UI can show the whole chat) ...
    assert len(values["messages"]) == 2 * (SUMMARIZE_AFTER_TURNS + 1)
    # ... but the LLMs now see the summary + the last KEEP_RECENT_TURNS turns only
    seen = transcript(values["messages"][:-1], summary=values["summary"], summarized_upto=values["summarized_upto"])
    assert "question 1\n" not in seen + "\n" and f"question {SUMMARIZE_AFTER_TURNS - 1}" in seen


async def test_short_chat_makes_no_summary_call():
    values = await ask_n(chat_graph(summarizer=BrokenLLM()), SUMMARIZE_AFTER_TURNS)  # would raise if called
    assert not values.get("summary")


async def test_failed_summary_does_not_break_the_chat():
    values = await ask_n(chat_graph(summarizer=BrokenLLM()), SUMMARIZE_AFTER_TURNS + 2)
    assert values["messages"][-1].content == f"answer {SUMMARIZE_AFTER_TURNS + 2}"
    assert not values.get("summary")


# ---------------------------------------------------------------- "Summarize now"


async def test_summarize_now_folds_every_finished_turn():
    graph = chat_graph()
    await ask_n(graph, 2)
    result = await summarize_thread(graph, numbered("manual summary"), "t1")
    assert result == {"summary": "manual summary 1", "folded_turns": 2}
    values = (await graph.aget_state(thread_config("t1"))).values
    assert values["summarized_upto"] == 4
    assert (await graph.aget_state(thread_config("t1"))).next == ()  # the thread is not left "running"

    again = await summarize_thread(graph, numbered("x"), "t1")  # nothing new to fold
    assert again == {"summary": "manual summary 1", "folded_turns": 0}

    await graph.ainvoke(turn_inputs("question 3"), thread_config("t1"))  # the chat goes on normally
    assert (await graph.aget_state(thread_config("t1"))).values["messages"][-1].content == "answer 3"


async def test_summarize_unknown_thread():
    with pytest.raises(LookupError):
        await summarize_thread(chat_graph(), numbered("s"), "nope")
