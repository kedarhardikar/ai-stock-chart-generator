"""Charts (Plotly). Pure functions build a figure from prices; `save_chart` writes it to tmp/charts/.

    price     adjusted price over time
    growth    "growth of ₹100": every stock rebased to 100 on the first common day (best for comparing)
    drawdown  % below the previous peak over time (how deep and how long the falls were)

Each chart is saved twice:
    .html  open in any browser (the "link you can check")
    .json  the Plotly figure, which the React UI (M7) will render inline
"""

import re
from datetime import datetime
from pathlib import Path
from typing import Literal

import pandas as pd
import plotly.graph_objects as go

from dalalbot.config import PROJECT_ROOT

CHART_DIR = PROJECT_ROOT / "tmp" / "charts"
ChartKind = Literal["price", "growth", "drawdown"]


def growth_of_100(prices: pd.DataFrame) -> pd.DataFrame:
    common = prices.dropna()
    return common / common.iloc[0] * 100


def drawdowns(prices: pd.DataFrame) -> pd.DataFrame:
    return (prices / prices.cummax() - 1) * 100


def build_figure(prices: pd.DataFrame, kind: ChartKind, title: str | None = None) -> go.Figure:
    if kind == "growth":
        data, y_title = growth_of_100(prices), "Value of ₹100 invested"
    elif kind == "drawdown":
        data, y_title = drawdowns(prices), "% below previous peak"
    else:
        data, y_title = prices, "Adjusted price (₹)"
    fig = go.Figure()
    for col in data.columns:
        series = data[col].dropna()
        fig.add_trace(go.Scatter(x=series.index, y=series.round(2), mode="lines", name=col))
    names = ", ".join(data.columns)
    fig.update_layout(
        title=title or f"{names}: {kind}",
        xaxis_title="Date",
        yaxis_title=y_title,
        hovermode="x unified",
        template="plotly_white",
        legend={"orientation": "h", "y": -0.2},
    )
    return fig


def save_chart(fig: go.Figure, symbols: list[str], kind: str, out_dir: Path | None = None) -> dict:
    """Write .html and .json; return paths and details (stored in the chat so the UI can show it)."""
    out_dir = out_dir or CHART_DIR  # looked up at call time, so tests can point it elsewhere
    out_dir.mkdir(parents=True, exist_ok=True)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", "-".join(symbols))[:40]
    stem = f"{datetime.now():%Y%m%d-%H%M%S}-{slug}-{kind}"
    html_path, json_path = out_dir / f"{stem}.html", out_dir / f"{stem}.json"
    fig.write_html(html_path, include_plotlyjs="cdn")  # small file; Plotly's JS loads from the internet
    json_path.write_text(fig.to_json(), encoding="utf-8")
    return {
        "title": fig.layout.title.text,
        "kind": kind,
        "symbols": symbols,
        "html_path": str(html_path),
        "json_path": str(json_path),
    }
