"""Saving charts. The figures themselves are built in chart_recipes.py (stored prices) and
sql_charts.py (a guarded SQL query + chart spec); `save_chart` writes them to tmp/charts/.

Each chart is saved twice:
    .html  open in any browser (the "link you can check")
    .json  the Plotly figure, which the React UI renders inline

The chart's details (title, kind, files, and the `spec` that rebuilds it) are returned as the tool
artifact and stored in the chat, so Superset (M8) can recreate the same chart later.
"""

import re
from datetime import datetime
from pathlib import Path
from typing import Literal

import pandas as pd
import plotly.graph_objects as go

from dalalbot.chart_recipes import RECIPES, ChartData, drawdowns, growth_of_100
from dalalbot.config import PROJECT_ROOT

CHART_DIR = PROJECT_ROOT / "tmp" / "charts"
ChartKind = Literal["price", "growth", "drawdown"]  # the original three (M5); see chart_recipes for all

__all__ = ["CHART_DIR", "ChartKind", "build_figure", "drawdowns", "growth_of_100", "save_chart"]


def build_figure(prices: pd.DataFrame, kind: ChartKind, title: str | None = None) -> go.Figure:
    """Line chart of adjusted prices (one column per stock): growth / price / drawdown."""
    fig = RECIPES[kind].build(ChartData({"adj_close": prices}), list(prices.columns), RECIPES[kind].options())
    if title:
        fig.update_layout(title=title)
    return fig


def save_chart(
    fig: go.Figure, symbols: list[str], kind: str, out_dir: Path | None = None, spec: dict | None = None
) -> dict:
    """Write .html and .json; return paths and details (stored in the chat so the UI can show it)."""
    out_dir = out_dir or CHART_DIR  # looked up at call time, so tests can point it elsewhere
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", "-".join(symbols) or "sql")[:40]
    stem = f"{datetime.now():%Y%m%d-%H%M%S-%f}-{slug}-{kind}"
    html_path, json_path = out_dir / f"{stem}.html", out_dir / f"{stem}.json"
    fig.write_html(html_path, include_plotlyjs="cdn")  # small file; Plotly's JS loads from the internet
    json_path.write_text(fig.to_json(), encoding="utf-8")
    return {
        "id": stem,
        "title": fig.layout.title.text,
        "kind": kind,
        "symbols": symbols,
        "html_path": str(html_path),
        "json_path": str(json_path),
        "spec": spec,
    }
