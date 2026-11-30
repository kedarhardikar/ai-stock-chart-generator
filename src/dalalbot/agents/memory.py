"""M6: conversation memory. Long chats are folded into a short running summary.

Every saved message stays in the checkpoint (the UI can still show the whole chat). What changes
is what the LLMs SEE: the transcript shows the running summary plus only the turns after
`summarized_upto` (an index into the message list).

    turn:   1   2   3   4   5 (current question)
            └─ folded ─┘   └ kept ┘
            into summary    as text

- Automatic: when SUMMARIZE_AFTER_TURNS earlier turns are not yet summarised, the oldest ones are
  folded so that KEEP_RECENT_TURNS stay word for word (the `memory` node in team.py does this).
- On request: the UI's "Summarize now" button folds every finished turn (`summarize_thread`).
- A summary that fails (e.g. a rate limit) is skipped, never fatal: the transcript is capped anyway.
"""

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from dalalbot.agents.prompts import SUMMARY_PROMPT

SUMMARIZE_AFTER_TURNS = 4  # earlier turns not yet summarised before we fold
KEEP_RECENT_TURNS = 2  # turns that stay word for word after an automatic fold
FINAL_NAME = "dalalbot"  # name on final answers (same as team.FINAL_NAME; kept here to avoid an import loop)


def _text(message: BaseMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    return "".join(b.get("text", "") for b in message.content if isinstance(b, dict))


def unsummarized_turn_starts(messages: list[BaseMessage], upto: int) -> list[int]:
    """Indexes of the user questions of FINISHED turns after `upto`. If the last message is a
    question (the one being answered right now), it is not counted."""
    starts = [i for i, m in enumerate(messages) if i >= upto and isinstance(m, HumanMessage)]
    if starts and isinstance(messages[-1], HumanMessage):
        starts.pop()
    return starts


def fold_point(messages: list[BaseMessage], upto: int, keep_turns: int) -> int | None:
    """Where the new `summarized_upto` should be after folding all but `keep_turns` finished turns,
    or None if there is nothing to fold."""
    starts = unsummarized_turn_starts(messages, upto)
    if len(starts) <= keep_turns:
        return None
    if keep_turns:
        return starts[-keep_turns]
    # fold everything finished: up to the current question, or the very end between requests
    return len(messages) - 1 if isinstance(messages[-1], HumanMessage) else len(messages)


def needs_summary(messages: list[BaseMessage], upto: int) -> bool:
    return len(unsummarized_turn_starts(messages, upto)) >= SUMMARIZE_AFTER_TURNS


def turns_as_text(messages: list[BaseMessage]) -> str:
    """Questions and final answers only (worker reports are detail the summary doesn't need).
    Chart file links are left out: the summary only needs to know a chart was made."""
    lines = []
    for m in messages:
        if isinstance(m, HumanMessage):
            lines.append(f"User: {_text(m)}")
        elif getattr(m, "name", None) == FINAL_NAME:
            answer = "\n".join(line for line in _text(m).splitlines() if ".html" not in line.lower())
            lines.append(f"dalalbot: {answer}")
    return "\n".join(lines)


async def summarize(llm: BaseChatModel, old_summary: str, messages: list[BaseMessage]) -> str:
    """Ask the LLM for an updated running summary that includes `messages`."""
    previous = old_summary or "(none yet)"
    prompt = [
        SystemMessage(SUMMARY_PROMPT),
        HumanMessage(f"== Summary so far ==\n{previous}\n\n== Turns to add ==\n{turns_as_text(messages)}"),
    ]
    return _text(await llm.ainvoke(prompt)).strip()


async def fold(llm: BaseChatModel, values: dict, keep_turns: int) -> dict | None:
    """Fold turns from a state's `values` into its summary. Returns the state update
    ({"summary", "summarized_upto"}) or None if there was nothing to fold."""
    messages = values.get("messages", [])
    upto = values.get("summarized_upto", 0)
    new_upto = fold_point(messages, upto, keep_turns)
    if new_upto is None:
        return None
    summary = await summarize(llm, values.get("summary", ""), messages[upto:new_upto])
    return {"summary": summary, "summarized_upto": new_upto}


async def summarize_thread(graph, llm: BaseChatModel, thread_id: str) -> dict:
    """The "Summarize now" button: fold every finished turn of a saved conversation.
    Returns {"summary", "folded_turns"}. Raises LookupError if the thread doesn't exist."""
    config = {"configurable": {"thread_id": thread_id}}
    state = await graph.aget_state(config)
    values = state.values if state else {}
    if not values.get("messages"):
        raise LookupError(f"No conversation with id {thread_id!r}")
    upto = values.get("summarized_upto", 0)
    folded_turns = len(unsummarized_turn_starts(values["messages"], upto))
    update = await fold(llm, values, keep_turns=0)
    if update is None:
        return {"summary": values.get("summary", ""), "folded_turns": 0}
    # as_node="responder": saved as if the last step of a turn wrote it, so the thread stays "finished"
    await graph.aupdate_state(config, update, as_node="responder")
    return {"summary": update["summary"], "folded_turns": folded_turns}
