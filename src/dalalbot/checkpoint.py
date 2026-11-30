"""Saving conversations in Postgres (the `agent` database), so a chat can be resumed later.

    with open_checkpointer() as saver:
        graph = build_team_graph(..., checkpointer=saver)

WHY THE WRAPPER: LangGraph's async Postgres saver needs psycopg's async mode, and on Windows
that refuses the default event loop (ProactorEventLoop). But our MCP servers run as subprocesses,
which on Windows NEED that loop. So we use the regular (sync) PostgresSaver and run each of its
calls in a background thread (asyncio.to_thread). The graph stays async, MCP keeps working, and the
saver's connection is protected by its own lock.
"""

import asyncio
from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row

from dalalbot.config import DbSettings
from dalalbot.db import conninfo


class ThreadedPostgresSaver(PostgresSaver):
    """PostgresSaver + async methods that run the sync ones in a worker thread."""

    async def aget_tuple(self, config):
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(self, config, *, filter=None, before=None, limit=None) -> AsyncIterator:
        items = await asyncio.to_thread(lambda: list(self.list(config, filter=filter, before=before, limit=limit)))
        for item in items:
            yield item

    async def aput(self, config, checkpoint, metadata, new_versions):
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config, writes, task_id, task_path=""):
        return await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id):
        return await asyncio.to_thread(self.delete_thread, thread_id)


@contextmanager
def open_checkpointer(settings: DbSettings | None = None) -> Iterator[ThreadedPostgresSaver]:
    """Connect to the `agent` database as the app login, create LangGraph's tables if needed,
    and keep the connection open while the `with` block runs."""
    s = settings or DbSettings()
    # These connection options are what LangGraph's PostgresSaver requires.
    with psycopg.connect(
        conninfo("app", dbname=s.pg_agent_db, settings=s), autocommit=True, prepare_threshold=0, row_factory=dict_row
    ) as conn:
        saver = ThreadedPostgresSaver(conn)
        saver.setup()  # creates/migrates LangGraph's checkpoint tables (safe to repeat)
        yield saver


def list_threads(limit: int = 20, settings: DbSettings | None = None) -> list[dict]:
    """Recent conversations, newest first: thread id, last activity, number of saved steps."""
    s = settings or DbSettings()
    with psycopg.connect(conninfo("app", dbname=s.pg_agent_db, settings=s), row_factory=dict_row) as conn:
        return conn.execute(
            """
            SELECT thread_id, max(checkpoint->>'ts') AS last_activity, count(*) AS steps
            FROM checkpoints WHERE checkpoint_ns = ''
            GROUP BY thread_id ORDER BY last_activity DESC LIMIT %s
            """,
            (limit,),
        ).fetchall()
