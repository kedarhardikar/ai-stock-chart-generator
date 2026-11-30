"""Unit tests for chart building - no database, files go to pytest's temporary folder."""

import json

import pandas as pd
import pytest

from dalalbot.charts import build_figure, drawdowns, growth_of_100, save_chart


@pytest.fixture
def prices():
    idx = pd.date_range("2026-01-01", periods=4, freq="D")
    return pd.DataFrame({"A": [50.0, 55.0, 44.0, 60.0], "B": [200.0, 220.0, 240.0, 210.0]}, index=idx)


def test_growth_of_100_starts_at_100(prices):
    g = growth_of_100(prices)
    assert g.iloc[0].tolist() == [100.0, 100.0]
    assert g["A"].iloc[1] == pytest.approx(110.0)  # 50 -> 55 is +10%
    assert g["B"].iloc[2] == pytest.approx(120.0)  # 200 -> 240 is +20%


def test_drawdowns(prices):
    d = drawdowns(prices)
    assert d["A"].tolist() == pytest.approx([0, 0, -20.0, 0])  # 55 -> 44 is -20%, then a new high
    assert d["B"].iloc[-1] == pytest.approx(-12.5)  # 240 -> 210


def test_build_figure_has_one_line_per_stock(prices):
    fig = build_figure(prices, "growth")
    assert [t.name for t in fig.data] == ["A", "B"]
    assert fig.layout.title.text == "A, B: growth"


def test_save_chart_writes_html_and_json(prices, tmp_path):
    info = save_chart(build_figure(prices, "price"), ["A", "B"], "price", out_dir=tmp_path)
    assert info["html_path"].endswith(".html") and info["json_path"].endswith(".json")
    assert "plotly" in open(info["html_path"], encoding="utf-8").read().lower()
    assert len(json.loads(open(info["json_path"], encoding="utf-8").read())["data"]) == 2
