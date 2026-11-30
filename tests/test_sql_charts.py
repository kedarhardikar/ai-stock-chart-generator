"""Unit tests for SQL-built charts: spec checks, figures, and that the SQL guard still applies.
No database: the query runner is replaced by a fake (or the guard rejects the SQL before it runs)."""

from datetime import date
from decimal import Decimal

import pytest
from langgraph.prebuilt import ToolNode
from langchain_core.messages import AIMessage

from dalalbot.agents import tools
from dalalbot.agents.tools import CHART_ERROR_PREFIX, SQL_ERROR_PREFIX, make_chart, make_sql_chart
from dalalbot.chart_recipes import ChartSpecError
from dalalbot.sql_charts import MAX_SERIES, check_columns, figure_from_rows, parse_spec
from dalalbot.sql_guard import QueryResult

COLUMNS = ["month", "symbol", "avg_volume"]
ROWS = [
    (date(2026, 1, 1), "TCS", Decimal("1000.5")),
    (date(2026, 1, 1), "INFY", Decimal("2000")),
    (date(2026, 2, 1), "TCS", Decimal("1100")),
    (date(2026, 2, 1), "INFY", Decimal("2100")),
]


def bar(**overrides):
    return parse_spec(**{"chart_type": "bar", "x": "month", "y": ["avg_volume"], "title": "Avg volume", **overrides})


def test_series_column_makes_one_trace_per_value():
    fig = figure_from_rows(COLUMNS, ROWS, bar(series="symbol"))
    assert [t.name for t in fig.data] == ["TCS", "INFY"]
    assert list(fig.data[0].y) == [1000.5, 1100.0]  # Decimals became plain numbers
    assert fig.layout.title.text == "Avg volume"
    fig.to_json()


def test_several_y_columns_and_histogram_and_heatmap():
    cols, rows = ["d", "a", "b"], [(date(2026, 1, i), float(i), float(2 * i)) for i in range(1, 6)]
    line = figure_from_rows(cols, rows, parse_spec(chart_type="line", x="d", y=["a", "b"], title="t"))
    assert [t.name for t in line.data] == ["a", "b"]
    hist = figure_from_rows(cols, rows, parse_spec(chart_type="histogram", x="a", title="t"))
    assert hist.data[0].type == "histogram"
    heat = figure_from_rows(COLUMNS, ROWS, parse_spec(chart_type="heatmap", x="month", y=["symbol"], z="avg_volume", title="t"))
    assert heat.data[0].type == "heatmap" and len(heat.data[0].z) == 2


@pytest.mark.parametrize(
    ("spec", "rows", "message"),
    [
        (dict(y=["avgvol"]), ROWS, "avgvol not in the query result. Its columns are: month, symbol, avg_volume"),
        (dict(y=["symbol"]), ROWS, "must be numeric"),
        (dict(y=[]), ROWS, "need at least one numeric y column"),
        (dict(y=["avg_volume", "avg_volume"], series="symbol"), ROWS, "not both"),
        (dict(z="avg_volume"), ROWS, "z is only used by heatmaps"),
        (dict(chart_type="histogram", x="avg_volume"), ROWS, "leave y, series and z empty"),
        (dict(chart_type="heatmap", y=["symbol"]), ROWS, "a heatmap needs x, exactly one y"),
        (dict(), [], "returned no rows"),
    ],
)
def test_spec_mistakes_are_explained(spec, rows, message):
    with pytest.raises(ChartSpecError) as e:
        check_columns(COLUMNS, rows, bar(**spec))
    assert message in str(e.value)


def test_too_many_series_is_rejected():
    rows = [(date(2026, 1, 1), f"S{i}", 1.0) for i in range(MAX_SERIES + 1)]
    with pytest.raises(ChartSpecError, match="at most 20"):
        check_columns(COLUMNS, rows, bar(series="symbol"))


def test_unknown_chart_type_or_option_is_rejected():
    with pytest.raises(ChartSpecError, match="chart_type"):
        parse_spec(chart_type="pie", x="a", title="t")
    with pytest.raises(ChartSpecError, match="colour"):
        parse_spec(chart_type="bar", x="a", title="t", colour="red")


# ---------------------------------------------------------------- the tool


def call(tool, **args):
    return tool.invoke({"type": "tool_call", "id": "1", "name": tool.name, "args": args})


@pytest.mark.parametrize(
    "query",
    [
        "DELETE FROM raw.symbols",
        "SELECT 1; DROP TABLE raw.symbols",
        "SELECT * FROM pg_catalog.pg_roles",
        "SELECT pg_sleep(20)",
        "SELECT * FROM agent.checkpoints",
    ],
)
def test_sql_guard_still_blocks_unsafe_queries(query):
    msg = call(make_sql_chart, query=query, chart_type="line", x="a", y=["b"], title="t")
    assert msg.content.startswith(SQL_ERROR_PREFIX)
    assert msg.artifact is None  # no chart file was made


def test_good_query_saves_chart_with_sql_and_spec(monkeypatch, tmp_path):
    monkeypatch.setattr("dalalbot.charts.CHART_DIR", tmp_path)
    seen = []
    monkeypatch.setattr(tools, "run_readonly_query", lambda q: seen.append(q) or QueryResult(q, COLUMNS, ROWS, False))
    query = "SELECT month, symbol, avg_volume FROM analytics.daily_prices"
    msg = call(make_sql_chart, query=query, chart_type="bar", x="month", y=["avg_volume"], series="symbol", title="Avg volume")
    assert msg.content.startswith("Chart saved: Avg volume (4 rows)")
    assert seen == [query]  # went through the guarded runner
    chart = msg.artifact
    assert chart["kind"] == "sql-bar" and chart["symbols"] == ["TCS", "INFY"]
    assert chart["spec"]["type"] == "sql" and chart["spec"]["sql"] == query
    assert chart["spec"]["chart"]["series"] == "symbol"
    assert chart["json_path"].startswith(str(tmp_path)) and chart["id"]


def test_spec_errors_come_back_as_chart_errors(monkeypatch):
    monkeypatch.setattr(tools, "run_readonly_query", lambda q: QueryResult(q, COLUMNS, ROWS, False))
    msg = call(make_sql_chart, query="SELECT 1", chart_type="bar", x="month", y=["nope"], title="t")
    assert msg.content.startswith(CHART_ERROR_PREFIX) and "call make_sql_chart again" in msg.content


def test_make_chart_spec_errors_need_no_database():
    msg = call(make_chart, symbols=["TCS", "INFY"], kind="candlestick")
    assert msg.content.startswith(CHART_ERROR_PREFIX) and "once per stock" in msg.content
    assert msg.artifact is None


def test_invalid_kind_goes_back_to_the_llm_instead_of_crashing():
    import asyncio

    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import HumanMessage, ToolMessage

    from dalalbot.agents.worker import build_worker

    class ScriptedLLM(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    bad = AIMessage("", tool_calls=[{"name": "make_chart", "args": {"symbols": ["TCS"], "kind": "pie"}, "id": "x"}])
    worker = build_worker(ScriptedLLM(messages=iter([bad, AIMessage("sorry")])), [make_chart], lambda: "p")
    state = asyncio.run(worker.ainvoke({"messages": [HumanMessage("go")], "sql_failures": 0}))
    error = next(m for m in state["messages"] if isinstance(m, ToolMessage))
    assert error.status == "error" and "kind" in error.content  # the LLM is told what was wrong
    assert state["messages"][-1].content == "sorry"


def test_worker_gives_up_after_three_chart_errors_in_a_row():
    import asyncio

    from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
    from langchain_core.messages import HumanMessage
    from langchain_core.tools import tool

    from dalalbot.agents.worker import MAX_SQL_FAILURES, build_worker

    calls = []

    @tool("make_sql_chart")
    def always_wrong(query: str) -> str:
        """Fake chart tool whose spec is always wrong."""
        calls.append(query)
        return f"{CHART_ERROR_PREFIX} column(s) avgvol not in the query result."

    class ScriptedLLM(GenericFakeChatModel):
        def bind_tools(self, tools, **kwargs):
            return self

    replies = [AIMessage("", tool_calls=[{"name": "make_sql_chart", "args": {"query": "q"}, "id": f"c{i}"}]) for i in range(10)]
    worker = build_worker(ScriptedLLM(messages=iter(replies)), [always_wrong], lambda: "p")
    state = asyncio.run(worker.ainvoke({"messages": [HumanMessage("go")], "sql_failures": 0}, {"recursion_limit": 30}))
    assert len(calls) == MAX_SQL_FAILURES
    assert "couldn't write a working chart" in state["messages"][-1].content
    assert "avgvol" in state["messages"][-1].content
