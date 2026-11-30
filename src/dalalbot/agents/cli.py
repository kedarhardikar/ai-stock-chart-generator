"""Chat with the analyst agent in the terminal. You see every step it takes.

    uv run python -m dalalbot.agents.cli                          # interactive chat
    uv run python -m dalalbot.agents.cli "How did TCS do in 2025?" # one question, then exit

Type 'exit' to quit. The conversation is remembered until you quit (InMemorySaver);
saving chats in Postgres comes in M5.
"""

import asyncio
import sys

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from dalalbot.agents.analyst import build_analyst_graph
from dalalbot.config import get_settings
from dalalbot.llm import enable_tracing, get_llm

STEP_PREVIEW = 110  # characters of each tool call / result shown


def message_text(message: BaseMessage) -> str:
    """Plain text of a message (some providers return a list of content blocks)."""
    if isinstance(message.content, str):
        return message.content
    return "".join(b.get("text", "") for b in message.content if isinstance(b, dict))


def short(text: str) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= STEP_PREVIEW else text[: STEP_PREVIEW - 3] + "..."


async def ask(graph, question: str, thread_id: str = "cli") -> str:
    """Send one question, print each step as it happens, and return the final answer."""
    config = {"configurable": {"thread_id": thread_id}, "recursion_limit": 30}
    answer = ""
    inputs = {"messages": [HumanMessage(question)], "sql_failures": 0}
    async for update in graph.astream(inputs, config, stream_mode="updates"):
        for node, data in update.items():
            for m in (data or {}).get("messages", []):
                if isinstance(m, AIMessage) and m.tool_calls:
                    for call in m.tool_calls:
                        print(f"  -> {call['name']}({short(call['args'])})")
                elif isinstance(m, ToolMessage):
                    print(f"  <- {m.name}: {short(message_text(m))}")
                elif isinstance(m, AIMessage):
                    answer = message_text(m)
    return answer


async def main() -> None:
    settings = get_settings()
    graph = build_analyst_graph(get_llm(settings), checkpointer=InMemorySaver())
    tracing = "on" if enable_tracing(settings) else "off"
    print(f"dalalbot analyst | LLM: {settings.llm_provider} / {settings.llm_model} | LangSmith tracing: {tracing}")

    if len(sys.argv) > 1:  # one-shot mode
        print(f"\nyou> {' '.join(sys.argv[1:])}")
        print(f"\ndalalbot> {await ask(graph, ' '.join(sys.argv[1:]))}")
        return

    print("Ask about NSE stocks. Type 'exit' to quit.")
    while True:
        try:
            question = (await asyncio.to_thread(input, "\nyou> ")).strip()
        except (EOFError, KeyboardInterrupt):
            break
        if question.lower() in {"exit", "quit", "q"}:
            break
        if question:
            print(f"\ndalalbot> {await ask(graph, question)}")


if __name__ == "__main__":
    asyncio.run(main())
