"""Charts built from a read-only SQL query plus a small chart spec, for anything the recipes don't cover.

    spec = SqlChartSpec(chart_type="bar", x="month", y=["avg_volume"], title="TCS average volume by month")
    fig = figure_from_rows(result.columns, result.rows, spec)

The LLM writes the SQL and the spec; the query runs through sql_guard (unchanged) as the read-only
login, and the rows go straight from the database into the figure. They never pass through the LLM.
`check_columns` explains every mistake (missing column, text where a number is needed, too many
series...) so the LLM can fix it and call the tool again.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Literal

import plotly.graph_objects as go
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from dalalbot.chart_recipes import TEMPLATE, ChartSpecError

MAX_SERIES = 20  # one trace per value of the `series` column; more than this is unreadable

ChartType = Literal["line", "bar", "area", "scatter", "histogram", "heatmap"]


class SqlChartSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chart_type: ChartType
    x: str = Field(min_length=1, description="column for the x axis (for histogram: the values to count)")
    y: list[str] = Field(default=[], max_length=10, description="numeric column(s) to plot (empty for histogram)")
    series: str | None = Field(None, description="column whose values split the rows into separate lines/bars")
    z: str | None = Field(None, description="heatmap only: the numeric column for the colour")
    title: str = Field(min_length=1, max_length=150)
    x_title: str | None = None
    y_title: str | None = None


def parse_spec(**fields) -> SqlChartSpec:
    try:
        return SqlChartSpec(**fields)
    except ValidationError as e:
        msgs = "; ".join(f"{'.'.join(map(str, err['loc'])) or 'spec'}: {err['msg']}" for err in e.errors())
        raise ChartSpecError(f"bad chart spec: {msgs}") from e


def _is_number(v) -> bool:
    return isinstance(v, (int, float, Decimal)) and not isinstance(v, bool)


def _plain(v):
    """Database values -> values Plotly can serialise (Decimal -> float)."""
    return float(v) if isinstance(v, Decimal) else v


def check_columns(columns: list[str], rows: list[tuple], spec: SqlChartSpec) -> None:
    """Does the query result fit the spec? Raises ChartSpecError saying exactly what to change."""
    if not rows:
        raise ChartSpecError("the query returned no rows, so there is nothing to draw. Check the filters and dates")
    index = {c: i for i, c in enumerate(columns)}
    available = ", ".join(columns)
    needed = [spec.x, *spec.y, *([spec.series] if spec.series else []), *([spec.z] if spec.z else [])]
    missing = [c for c in needed if c not in index]
    if missing:
        raise ChartSpecError(f"column(s) {', '.join(missing)} not in the query result. Its columns are: {available}")

    def numeric(col: str) -> bool:
        values = [r[index[col]] for r in rows if r[index[col]] is not None]
        return bool(values) and all(_is_number(v) for v in values)

    t = spec.chart_type
    if t == "histogram":
        if spec.y or spec.series or spec.z:
            raise ChartSpecError("a histogram counts the values of x only: leave y, series and z empty")
        if not numeric(spec.x):
            raise ChartSpecError(f"histogram column '{spec.x}' must be numeric")
        return
    if not spec.y:
        raise ChartSpecError(f"'{t}' charts need at least one numeric y column")
    if t == "heatmap":
        if len(spec.y) != 1 or not spec.z or spec.series:
            raise ChartSpecError("a heatmap needs x, exactly one y (the rows) and z (the numeric colour column), no series")
        if not numeric(spec.z):
            raise ChartSpecError(f"heatmap column '{spec.z}' must be numeric")
        return
    if spec.z:
        raise ChartSpecError("z is only used by heatmaps")
    if spec.series and len(spec.y) > 1:
        raise ChartSpecError("use either several y columns OR a series column, not both")
    text = [c for c in spec.y if not numeric(c)]
    if text:
        raise ChartSpecError(f"y column(s) {', '.join(text)} must be numeric (cast them in SQL, e.g. ::numeric)")
    if spec.series:
        groups = {r[index[spec.series]] for r in rows}
        if len(groups) > MAX_SERIES:
            raise ChartSpecError(f"series column '{spec.series}' has {len(groups)} values; at most {MAX_SERIES} can be drawn")


def figure_from_rows(columns: list[str], rows: list[tuple], spec: SqlChartSpec) -> go.Figure:
    check_columns(columns, rows, spec)
    index = {c: i for i, c in enumerate(columns)}
    col = lambda name, subset=rows: [_plain(r[index[name]]) for r in subset]  # noqa: E731
    t = spec.chart_type

    if t == "histogram":
        fig = go.Figure(go.Histogram(x=col(spec.x), name=spec.x))
    elif t == "heatmap":
        xs = list(dict.fromkeys(col(spec.x)))
        ys = list(dict.fromkeys(col(spec.y[0])))
        grid = {(r[index[spec.x]], r[index[spec.y[0]]]): _plain(r[index[spec.z]]) for r in rows}
        z = [[grid.get((x, y)) for x in xs] for y in ys]
        fig = go.Figure(go.Heatmap(x=[str(v) for v in xs], y=[str(v) for v in ys], z=z, colorscale="Viridis",
                                   colorbar={"title": spec.z}))  # fmt: skip
        fig.update_layout(yaxis={"type": "category"})
    else:
        groups = (
            {g: [r for r in rows if r[index[spec.series]] == g] for g in dict.fromkeys(r[index[spec.series]] for r in rows)}
            if spec.series
            else None
        )
        traces = (
            [(str(g), subset, spec.y[0]) for g, subset in groups.items()] if groups else [(y, rows, y) for y in spec.y]
        )
        fig = go.Figure()
        for name, subset, ycol in traces:
            xs, ys = col(spec.x, subset), col(ycol, subset)
            if t == "bar":
                fig.add_trace(go.Bar(x=xs, y=ys, name=name))
            elif t == "scatter":
                fig.add_trace(go.Scatter(x=xs, y=ys, name=name, mode="markers"))
            else:  # line / area
                fig.add_trace(go.Scatter(x=xs, y=ys, name=name, mode="lines", fill="tozeroy" if t == "area" else None))
        if t == "bar":
            fig.update_layout(barmode="group")
        if not isinstance(rows[0][index[spec.x]], (date, datetime)) and t != "scatter":
            fig.update_layout(xaxis={"type": "category"})  # text / numeric labels keep their SQL order

    fig.update_layout(
        title=spec.title,
        template=TEMPLATE,
        xaxis_title=spec.x_title or spec.x,
        yaxis_title=spec.y_title or ("count" if t == "histogram" else (spec.y[0] if len(spec.y) == 1 else None)),
        hovermode="closest" if t in ("scatter", "heatmap", "histogram") else "x unified",
        legend={"orientation": "h", "y": -0.15},
        showlegend=t not in ("histogram", "heatmap") and (bool(spec.series) or len(spec.y) > 1),
    )
    return fig
