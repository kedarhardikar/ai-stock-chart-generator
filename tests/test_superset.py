"""M8: saving chat charts to Superset.

Unit tests (default): spec -> rows + chart config for every recipe and SQL chart type, the MCP
calls against a fake Superset, and the clear message when Superset is off.
Integration tests (-m integration): a real save, when `scripts/superset.py up` is running.
"""

import json
from datetime import date
from types import SimpleNamespace

import httpx
import pandas as pd
import pytest

from dalalbot.api.main import create_app
from dalalbot.chart_recipes import RECIPES, ChartSpecError
from dalalbot.superset import (
    NOT_RUNNING,
    SupersetError,
    SupersetSettings,
    _plain,
    _port_open,
    call_tool,
    create_chart,
    prepare,
    save_to_superset,
    superset_status,
    table_name,
)
from dalalbot.superset_export import NEAREST, recipe_export, sql_export
from test_chart_recipes import frames, spec, symbols_for

CHART_TYPES = {"xy", "mixed_timeseries", "pivot_table"}
COLUMN_NAME = r"^[a-zA-Z0-9_][a-zA-Z0-9_\s\-\.]*$"  # Superset's ColumnRef.name pattern


def column_names(config: dict) -> list[str]:
    refs = [config.get("x")] + config.get("y", []) + config.get("y_secondary", []) + config.get("group_by", [])
    refs += config.get("rows", []) + config.get("columns", []) + config.get("metrics", [])
    return [r["name"] for r in refs if r]


# ---------------------------------------------------------------- recipe charts -> rows + config


@pytest.mark.parametrize("recipe", list(RECIPES))
def test_every_recipe_exports_rows_and_a_config_superset_accepts(recipe):
    s = spec(recipe, symbols_for(recipe), start=date(2025, 1, 1))
    table, config = recipe_export(s, frames())
    assert not table.empty
    assert config["chart_type"] in CHART_TYPES
    for name in column_names(config):  # every column the chart uses exists in the table
        assert name in table.columns, f"{recipe}: {name} not in {list(table.columns)}"
        assert pd.Series([name]).str.match(COLUMN_NAME).all()
    labels = [r.get("label") or r["name"] for r in config.get("y", []) + config.get("y_secondary", [])]
    assert len(labels) == len(set(labels))  # Superset needs unique labels


def test_line_charts_have_one_series_per_line():
    table, config = recipe_export(spec("growth", ["AAA", "BBB"], start=date(2025, 1, 1)), frames(symbols=["AAA", "BBB"]))
    assert set(table["series"]) == {"AAA", "BBB"}
    assert config["kind"] == "line" and config["group_by"] == [{"name": "series"}]
    first = table[table["series"] == "AAA"].iloc[0]
    assert first["value"] == pytest.approx(100)  # growth of 100 starts at 100


def test_candlestick_keeps_ohlc_and_puts_volume_on_the_second_axis():
    table, config = recipe_export(spec("candlestick", ["AAA"], start=date(2025, 1, 1)), frames())
    assert {"open", "high", "low", "close", "volume"} <= set(table.columns)
    assert config["chart_type"] == "mixed_timeseries" and config["secondary_kind"] == "bar"


def test_correlation_becomes_a_pivot_table_with_ones_on_the_diagonal():
    table, config = recipe_export(spec("correlation_heatmap", ["AAA", "BBB", "CCC"], start=date(2025, 1, 1)), frames())
    assert config["chart_type"] == "pivot_table"
    same = table[table["stock"] == table["versus"]]
    assert len(same) == 3 and same["correlation"].round(6).eq(1).all()


def test_histogram_bins_count_every_period():
    s = spec("return_histogram", ["AAA"], start=date(2025, 1, 1))
    table, _ = recipe_export(s, frames())
    weekly = frames()["adj_close"]["AAA"].loc["2025-01-01":].resample(s["options"]["frequency"][0].upper()).last()
    assert table["periods"].sum() >= len(weekly) - 3  # every return lands in a bin


def test_charts_superset_cannot_draw_exactly_say_what_they_become():
    assert {"candlestick", "monthly_returns", "correlation_heatmap", "heatmap", "histogram"} <= set(NEAREST)


# ---------------------------------------------------------------- SQL charts -> dataset SQL + config


def sql_spec(chart_type="line", **chart):
    base = {"chart_type": chart_type, "x": "trade_date", "y": ["close"], "series": "symbol", "z": None,
            "title": "t", "x_title": None, "y_title": None}  # fmt: skip
    return {"type": "sql", "sql": "SELECT trade_date, symbol, close FROM raw.daily_prices", "chart": base | chart, "truncated": False}


def test_sql_line_chart_reuses_the_guarded_query():
    sql, config = sql_export(sql_spec())
    assert "raw.daily_prices" in sql and "LIMIT" in sql.upper()  # sql_guard added its row limit
    assert config == {
        "chart_type": "xy", "kind": "line", "x": {"name": "trade_date"},
        "y": [{"name": "close", "aggregate": "MAX", "label": "close"}], "group_by": [{"name": "symbol"}],
    }  # fmt: skip


def test_sql_histogram_is_binned_in_sql():
    sql, config = sql_export(sql_spec("histogram", x="close", y=[], series=None))
    assert "width_bucket" in sql and config["kind"] == "bar"
    assert [r["name"] for r in config["y"]] == ["count"]


def test_sql_heatmap_becomes_a_pivot_table():
    _, config = sql_export(sql_spec("heatmap", x="yr", y=["symbol"], series=None, z="avg_close"))
    assert config["chart_type"] == "pivot_table"
    assert config["rows"] == [{"name": "symbol"}] and config["columns"] == [{"name": "yr"}]


def test_sql_that_the_guard_refuses_is_not_sent():
    bad = sql_spec() | {"sql": "DELETE FROM raw.daily_prices"}
    with pytest.raises(SupersetError, match="Could not rebuild"):
        prepare({"id": "x", "spec": bad})


def test_charts_without_a_spec_cannot_be_saved():
    with pytest.raises(SupersetError, match="no saved recipe"):
        prepare({"id": "x", "title": "old chart"})


def test_bad_recipe_spec_is_a_clear_error():
    bad = {"type": "recipe", "recipe": "nope", "symbols": ["AAA"], "start_date": None, "end_date": None, "options": {}}
    with pytest.raises(SupersetError, match="unknown chart kind"):
        prepare({"id": "x", "spec": bad})


# ---------------------------------------------------------------- small helpers


def test_table_name_is_safe_sql():
    assert table_name("growth_TCS-INFY_20261204-101500-123456") == "superset_growth_tcs_infy_20261204_101500_123456"
    assert table_name('x"; DROP TABLE y; --').startswith("superset_x__")


def test_plain_values_for_the_database():
    import numpy as np

    assert _plain(np.float64("nan")) is None
    assert _plain(np.int64(3)) == 3 and type(_plain(np.int64(3))) is int
    assert _plain(pd.Timestamp("2025-01-02")) == date(2025, 1, 2)
    assert _plain("TCS") == "TCS"


# ---------------------------------------------------------------- talking to Superset (fake MCP)


class FakeSuperset:
    """Answers the three MCP calls the Save flow makes, and records them."""

    def __init__(self, fail: str | None = None):
        self.calls: list[tuple[str, dict]] = []
        self.fail = fail

    async def call_tool(self, name, arguments):
        tool, request = arguments["name"], arguments["arguments"]["request"]
        self.calls.append((tool, request))
        answers = {
            "list_databases": {"databases": [{"id": 4, "database_name": "dalalbot market"}]},
            "create_virtual_dataset": {"id": 11, "columns": ["a"], "url": "/x"},
            "generate_chart": {"chart": {"id": 21, "url": "http://localhost:8088/explore/?slice_id=21"}, "success": True},
        }
        answer = {"success": False, "error": {"message": "boom"}} if tool == self.fail else answers[tool]
        return SimpleNamespace(isError=False, content=[SimpleNamespace(text=json.dumps(answer))])


async def test_create_chart_makes_a_dataset_then_a_saved_chart():
    fake = FakeSuperset()
    out = await create_chart(fake, "dalalbot market", "SELECT 1", {"chart_type": "xy"}, "TCS price", "c1")
    assert out == {"url": "http://localhost:8088/explore/?slice_id=21", "superset_chart_id": 21, "dataset_id": 11}
    assert [c[0] for c in fake.calls] == ["list_databases", "create_virtual_dataset", "generate_chart"]
    dataset, chart = fake.calls[1][1], fake.calls[2][1]
    assert dataset["database_id"] == 4 and dataset["sql"] == "SELECT 1"
    assert chart["dataset_id"] == 11 and chart["save_chart"] is True and chart["chart_name"] == "TCS price"


async def test_superset_errors_are_passed_on_in_plain_words():
    with pytest.raises(SupersetError, match="generate_chart failed: boom"):
        await create_chart(FakeSuperset(fail="generate_chart"), "dalalbot market", "SELECT 1", {}, "t", "c1")


async def test_missing_database_connection_says_how_to_fix_it():
    with pytest.raises(SupersetError, match="no 'other' database"):
        await create_chart(FakeSuperset(), "other", "SELECT 1", {}, "t", "c1")


async def test_tool_errors_are_superset_errors():
    class Broken:
        async def call_tool(self, name, arguments):
            return SimpleNamespace(isError=True, content=[SimpleNamespace(text="validation error")])

    with pytest.raises(SupersetError, match="validation error"):
        await call_tool(Broken(), "list_databases", {})


# ---------------------------------------------------------------- Superset (or Docker) off

OFF = SupersetSettings(superset_url="http://127.0.0.1:9", superset_mcp_url="http://127.0.0.1:9/mcp")


async def test_save_with_superset_off_gives_a_clear_message():
    chart = {"id": "c1", "title": "t", "spec": sql_spec()}
    with pytest.raises(SupersetError) as e:
        await save_to_superset(chart, OFF)
    assert str(e.value) == NOT_RUNNING and "scripts/superset.py up" in NOT_RUNNING


def test_status_says_not_reachable_when_off():
    assert superset_status(OFF).count("not reachable") == 2


async def test_api_save_returns_the_link():
    async def fake_save(chart):
        assert chart == {"id": "c1", "title": "t", "spec": {"type": "sql"}}
        return {"url": "http://localhost:8088/explore/?slice_id=3", "note": "pivot table"}

    app = create_app(graph=object(), save_to_superset=fake_save)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/charts/save", json={"id": "c1", "title": "t", "spec": {"type": "sql"}})
    assert r.status_code == 200
    assert r.json() == {"url": "http://localhost:8088/explore/?slice_id=3", "note": "pivot table"}


async def test_api_save_with_superset_off_is_503_with_the_message():
    async def off(chart):
        raise SupersetError(NOT_RUNNING)

    app = create_app(graph=object(), save_to_superset=off)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/charts/save", json={"id": "c1", "title": "t", "spec": {"type": "sql"}})
        health = await c.get("/health")
    assert r.status_code == 503 and r.json() == {"detail": NOT_RUNNING}
    assert health.status_code == 200  # the rest of the API is unaffected


async def test_api_save_rejects_a_missing_spec():
    app = create_app(graph=object(), save_to_superset=None)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/charts/save", json={"id": "c1", "title": "t"})
    assert r.status_code == 422


# ---------------------------------------------------------------- real Superset

needs_superset = pytest.mark.skipif(
    not _port_open(SupersetSettings().superset_mcp_url), reason="Superset not running (scripts/superset.py up)"
)


@pytest.mark.integration
@needs_superset
async def test_real_save_of_a_recipe_chart():
    chart = {"id": "pytest_growth", "title": "pytest: TCS vs INFY growth",
             "spec": spec("growth", ["TCS", "INFY"], start=date(2024, 1, 1), end=date(2024, 6, 30))}  # fmt: skip
    out = await save_to_superset(chart)
    assert out["url"].startswith("http://localhost:8088/explore/?slice_id=")


@pytest.mark.integration
@needs_superset
async def test_real_save_of_a_sql_chart():
    s = sql_spec() | {"sql": "SELECT trade_date, symbol, close FROM raw.daily_prices WHERE symbol IN ('TCS','INFY') AND trade_date >= '2024-06-01'"}
    out = await save_to_superset({"id": "pytest_sql", "title": "pytest: SQL line", "spec": s})
    assert "slice_id=" in out["url"] and out["note"] == ""


@pytest.mark.integration
def test_recipe_rows_land_in_scratch_and_the_reader_can_read_them():
    from dalalbot.db import connect

    chart = {"id": "pytest_rows", "spec": spec("price", ["TCS"], start=date(2024, 1, 1), end=date(2024, 3, 31))}
    sql, config = prepare(chart)
    assert sql == "SELECT * FROM scratch.superset_pytest_rows"
    with connect("reader") as conn:  # Superset reads as the reader login
        rows = conn.execute(sql).fetchall()
    assert len(rows) > 40 and config["chart_type"] == "xy"


def test_bad_spec_message_names_the_problem():
    with pytest.raises(ChartSpecError):
        recipe_export(spec("price", ["AAA"], start=date(2030, 1, 1)), frames())
