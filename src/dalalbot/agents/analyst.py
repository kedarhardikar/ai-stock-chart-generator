"""The analyst agent (M4): a worker (see worker.py) with the analyst tools and prompt.

Used on its own by the M4 terminal chat, and as one of the team members in M5's supervisor graph.
"""

from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool
from langgraph.checkpoint.base import BaseCheckpointSaver

from dalalbot.agents.prompts import analyst_prompt
from dalalbot.agents.tools import ANALYST_TOOLS
from dalalbot.agents.worker import MAX_SQL_FAILURES, WorkerState, build_worker

AnalystState = WorkerState  # kept for M4 code/tests
__all__ = ["MAX_SQL_FAILURES", "AnalystState", "build_analyst_graph"]


def build_analyst_graph(
    llm: BaseChatModel,
    tools: list[BaseTool] | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
):
    """Build and compile the analyst. Tests pass a fake LLM and fake tools."""
    return build_worker(
        llm, tools if tools is not None else ANALYST_TOOLS, analyst_prompt, checkpointer, name="analyst"
    )
