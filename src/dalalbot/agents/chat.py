"""Chat with the dalalbot TEAM (M5) in the terminal. Conversations are saved in Postgres.

    uv run python -m dalalbot.agents.chat                    # new conversation
    uv run python -m dalalbot.agents.chat --thread chat-...  # continue a saved one
    uv run python -m dalalbot.agents.chat --list             # list saved conversations
    uv run python -m dalalbot.agents.chat "one question"     # ask once and exit

Inside the chat:  /new  /threads  /resume <id>  exit
You see the supervisor's decisions, each worker's tool calls, and their reports.
"""

import argparse
import asyncio
from datetime import datetime

from dalalbot.agents.events import history, stream_turn
from dalalbot.agents.team import build_default_team
from dalalbot.checkpoint import list_threads, open_checkpointer
from dalalbot.config import get_settings
from dalalbot.llm import enable_tracing, get_llm

PREVIEW = 110


def short(value) -> str:
    s = " ".join(str(value).split())
    return s if len(s) <= PREVIEW else s[: PREVIEW - 3] + "..."


def new_thread_id() -> str:
    return f"chat-{datetime.now():%Y%m%d-%H%M%S}"


async def ask(graph, question: str, thread_id: str) -> str:
    """Run one question and print each step as it happens (events.py does the translating)."""
    answer = ""
    async for e in stream_turn(graph, question, thread_id):
        kind, d = e["event"], e["data"]
        if kind == "route":
            task = f": {short(d['task'])}" if d["task"] else ""
            print(f"[supervisor] -> {d['next']}{task}")
        elif kind == "tool_call":
            print(f"    {d['worker']} -> {d['tool']}({short(d['args'])})")
        elif kind == "tool_result":
            print(f"    {d['worker']} <- {short(d['text'])}")
        elif kind == "report":
            print(f"[{d['worker']} report] {short(d['text'])}")
        elif kind == "chart":
            print(f"[chart] {d['html_path']}")
        elif kind == "summary":
            print(f"[memory] older turns summarised: {short(d['text'])}")
        elif kind == "answer":
            answer = d["text"]
    return answer


async def show_history(graph, thread_id: str) -> None:
    state = await graph.aget_state({"configurable": {"thread_id": thread_id}})
    messages = history(state.values if state else {})
    if not messages:
        print("(empty conversation)")
    for m in messages:
        who = "you" if m["role"] == "user" else "dalalbot"
        print(f"{who}> {short(m['text'])}")


def print_threads() -> None:
    threads = list_threads()
    if not threads:
        print("No saved conversations yet.")
    for t in threads:
        local = datetime.fromisoformat(t["last_activity"]).astimezone()  # stored in UTC
        print(f"  {t['thread_id']}   last active {local:%Y-%m-%d %H:%M}   ({t['steps']} steps)")


async def main() -> None:
    parser = argparse.ArgumentParser(description="Chat with the dalalbot team")
    parser.add_argument("question", nargs="*", help="ask one question and exit")
    parser.add_argument("--thread", help="continue a saved conversation")
    parser.add_argument("--list", action="store_true", help="list saved conversations and exit")
    args = parser.parse_args()
    if args.list:
        print_threads()
        return

    settings = get_settings()
    thread_id = args.thread or new_thread_id()
    with open_checkpointer() as saver:
        graph = build_default_team(get_llm(settings), get_llm(settings, fast=True), checkpointer=saver)
        tracing = "on" if enable_tracing(settings) else "off"
        print(f"dalalbot team | LLM: {settings.llm_provider} / {settings.llm_model} | tracing: {tracing}")
        print(f"conversation: {thread_id}  (saved; continue later with --thread {thread_id})")
        if args.thread:
            await show_history(graph, thread_id)

        if args.question:
            print(f"\nyou> {' '.join(args.question)}")
            print(f"\ndalalbot> {await ask(graph, ' '.join(args.question), thread_id)}")
            return

        print("Commands: /new  /threads  /resume <id>  exit")
        while True:
            try:
                line = (await asyncio.to_thread(input, "\nyou> ")).strip()
            except (EOFError, KeyboardInterrupt):
                break
            if line.lower() in {"exit", "quit", "q"}:
                break
            if line == "/new":
                thread_id = new_thread_id()
                print(f"new conversation: {thread_id}")
            elif line == "/threads":
                print_threads()
            elif line.startswith("/resume "):
                thread_id = line.split(maxsplit=1)[1]
                await show_history(graph, thread_id)
            elif line:
                print(f"\ndalalbot> {await ask(graph, line, thread_id)}")


if __name__ == "__main__":
    asyncio.run(main())
