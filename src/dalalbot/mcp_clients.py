"""Connections from dalalbot's code to MCP servers.

    async with market_session() as session:
        data = await call_tool(session, "get_daily_history", {"yahoo_symbol": "TCS.NS"})

One session = one server subprocess. Reuse a session for many calls (e.g. seeding 50 stocks),
because starting the server (it imports pandas + yfinance) takes a second or two.
"""

import json
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

# Start our market server with the same Python that is running dalalbot (the project's .venv).
MARKET_SERVER = StdioServerParameters(command=sys.executable, args=["-m", "dalalbot.market_server"])


class McpToolError(RuntimeError):
    """The MCP server ran the tool but reported an error (e.g. bad symbol, Yahoo down)."""


@asynccontextmanager
async def market_session() -> AsyncIterator[ClientSession]:
    async with stdio_client(MARKET_SERVER) as (read, write), ClientSession(read, write) as session:
        await session.initialize()
        yield session


async def call_tool(session: ClientSession, name: str, arguments: dict) -> dict:
    """Call a tool and return its result as a plain dict."""
    result = await session.call_tool(name, arguments)
    text = "".join(getattr(block, "text", "") for block in result.content)
    if result.isError:
        raise McpToolError(f"{name} failed: {text}")
    data = result.structuredContent
    if data is None:  # older servers only send text
        data = json.loads(text)
    # FastMCP wraps non-object results as {"result": ...}
    if isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]
    return data
