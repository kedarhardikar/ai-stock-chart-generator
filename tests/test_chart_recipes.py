"""Unit tests for the chart recipes and their spec checks (synthetic prices, no database)."""

from datetime import date

import numpy as np
import pandas as pd
import pytest

from dalalbot.chart_recipes import (
    RECIPES,
    ChartSpecError,
    build_recipe_figure,
    load_window,
    monthly_returns,
    recipe_catalog,
    validate_recipe_spec,
)
from dalalbot.analytics.technicals import WARMUP_DAYS

SYMBOLS = ["AAA", "BBB", "CCC"]


def frames(n: int = 700, symbols=SYMBOLS) -> dict[str, pd.DataFrame]:
    """Every price column for a few random-walk stocks, like load_prices returns them."""
    rng = np.random.default_rng(7)
    idx = pd.bdate_range("2024-01-01", periods=n)
    close = pd.DataFrame(
        {s: 500 * np.exp(np.cumsum(rng.normal(0, 0.015, n))) for s in symbols}, index=idx
    )
    spread = close * 0.01
    return {
        "close": close,
        "adj_close": close * 0.98,
        "open": close.shift(1).fillna(close),
        "high": close + spread,
        "low": close - spread,
        "volume": pd.DataFrame({s: rng.integers(1_000, 9_000, n).astype(float) for s in symbols}, index=idx),
    }


def spec(recipe, symbols=("AAA",), start=date(2025, 6, 2), end=None, options=None) -> dict:
    return validate_recipe_spec(recipe, list(symbols), start, end, options)


def symbols_for(recipe: str) -> list[str]:
    r = RECIPES[recipe]
    return SYMBOLS[: max(r.min_symbols, min(2, r.max_symbols))]


# ---------------------------------------------------------------- spec checks


def test_spec_is_complete_and_fills_in_defaults():
    s = spec("macd", ["aaa", "BBB", "AAA"], options={"fast": 10})
    assert s == {
        "type": "recipe", "recipe": "macd", "symbols": ["AAA", "BBB"],  # upper-cased, duplicate dropped
        "start_date": "2025-06-02", "end_date": None, "options": {"fast": 10, "slow": 26, "signal": 9},
    }  # fmt: skip


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("pie", ["AAA"], None), "unknown chart kind 'pie'"),
        (("candlestick", ["AAA", "BBB"], None), "take 1 stock(s), got 2. Call make_chart once per stock"),
        (("correlation_heatmap", ["AAA"], None), "take 2 to 20 stock(s), got 1"),
        (("rsi", ["AAA"], {"length": 14}), "option 'length': Extra inputs are not permitted"),
        (("rsi", ["AAA"], {"window": 1}), "option 'window'"),
        (("moving_averages", ["AAA"], {"average": "wma"}), "option 'average'"),
        (("bollinger", ["AAA"], {"k": "wide"}), "option 'k'"),
    ],
)
def test_bad_specs_explain_how_to_fix_them(args, message):
    recipe, symbols, options = args
    with pytest.raises(ChartSpecError, match=None) as e:
        validate_recipe_spec(recipe, symbols, None, None, options)
    assert message in str(e.value)


def test_start_after_end_is_rejected():
    with pytest.raises(ChartSpecError, match="after end_date"):
        validate_recipe_spec("price", ["AAA"], date(2026, 1, 2), date(2026, 1, 1), None)


def test_indicator_charts_load_extra_history():
    assert load_window(spec("rsi")) == (date(2025, 6, 2).fromordinal(date(2025, 6, 2).toordinal() - WARMUP_DAYS), None)
    assert load_window(spec("growth")) == (date(2025, 6, 2), None)  # growth starts at 100 on start_date


def test_catalog_lists_every_recipe_with_its_options():
    text = recipe_catalog()
    for name in RECIPES:
        assert f"  {name} (" in text
    assert "candlestick (1 stock)" in text and "windows=[20, 50, 200]" in text


# ---------------------------------------------------------------- figures


@pytest.mark.parametrize("recipe", list(RECIPES))
def test_every_recipe_draws_a_figure(recipe):
    s = spec(recipe, symbols_for(recipe))
    fig = build_recipe_figure(s, frames())
    assert fig.data, f"{recipe} drew nothing"
    assert fig.layout.title.text
    fig.to_json()  # must serialise for the UI


def test_warmup_rows_are_not_drawn():
    fig = build_recipe_figure(spec("rsi", ["AAA", "BBB"]), frames())
    first_day = min(pd.Timestamp(t.x[0]) for t in fig.data)
    assert first_day >= pd.Timestamp("2025-06-02")
    assert all(v == v for v in fig.data[0].y[:5])  # RSI already exists on day one (no NaN)


def test_candlestick_has_volume_panel_and_no_range_slider():
    fig = build_recipe_figure(spec("candlestick"), frames())
    assert [t.type for t in fig.data] == ["candlestick", "bar"]
    assert fig.layout.xaxis.rangeslider.visible is False
    assert fig.layout.height == 520
    only = build_recipe_figure(spec("candlestick", options={"show_volume": False}), frames())
    assert [t.type for t in only.data] == ["candlestick"]


def test_rsi_single_stock_has_price_and_rsi_panels_with_30_70_lines():
    fig = build_recipe_figure(spec("rsi"), frames())
    assert len(fig.data) == 2 and fig.layout.yaxis2.range == (0, 100)
    assert sorted(shape.y0 for shape in fig.layout.shapes) == [30, 70]


def test_macd_has_one_panel_per_stock():
    fig = build_recipe_figure(spec("macd", ["AAA", "BBB"]), frames())
    assert [t.type for t in fig.data] == ["bar", "scatter", "scatter"] * 2
    assert {t.yaxis for t in fig.data} == {"y", "y2"}
    assert sum(t.showlegend is not False for t in fig.data) == 3  # one legend entry per line type


def test_macd_slow_must_exceed_fast():
    with pytest.raises(ChartSpecError, match="'slow' must be bigger"):
        build_recipe_figure(spec("macd", options={"fast": 30, "slow": 20}), frames())


def test_moving_average_crossovers_are_marked():
    fig = build_recipe_figure(spec("moving_averages", options={"windows": [5, 20]}), frames())
    names = [t.name for t in fig.data]
    assert names[:3] == ["AAA close", "SMA 5", "SMA 20"]
    assert any("crossed" in n for n in names)


def test_correlation_heatmap_is_symmetric_with_ones_on_the_diagonal():
    fig = build_recipe_figure(spec("correlation_heatmap", SYMBOLS), frames())
    z = np.array(fig.data[0].z)
    assert np.allclose(np.diag(z), 1) and np.allclose(z, z.T)
    assert list(fig.data[0].x) == SYMBOLS


def test_monthly_returns_table():
    idx = pd.to_datetime(["2026-01-30", "2026-02-27", "2026-03-31"])
    table = monthly_returns(pd.Series([100.0, 110.0, 99.0], index=idx))
    assert table.loc[2026, 2] == pytest.approx(10.0) and table.loc[2026, 3] == pytest.approx(-10.0)
    assert list(table.columns) == list(range(1, 13))


def test_too_little_data_in_the_period_is_a_clear_error():
    with pytest.raises(ChartSpecError, match="fewer than 2 trading days"):
        build_recipe_figure(spec("price", start=date(2030, 1, 1)), frames())
