"""Every chart dalalbot can draw from stored prices: a "recipe" = which data to load + how to draw it.

The LLM only PICKS a recipe (and a few options); this code loads the data and builds the figure,
so no data point ever passes through the LLM.

    spec = validate_recipe_spec("macd", ["TCS", "INFY"], start, end, {"fast": 12})   # checks everything
    fig = build_recipe_figure(spec, data)     # data = {"close": DataFrame(date x symbol), ...}

The validated spec (recipe + symbols + dates + options with defaults filled in) is stored in the
chart artifact, so the same chart can be rebuilt later (e.g. in Superset, M8).

Mistakes raise ChartSpecError with a message written for the LLM, which reads it and tries again.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from dalalbot.analytics.indicators import bollinger, crossovers, ema, macd, rsi, sma
from dalalbot.analytics.risk import TRADING_DAYS
from dalalbot.analytics.technicals import WARMUP_DAYS

TEMPLATE = "plotly_white"
PANEL_HEIGHT = 260  # px per extra panel of a multi-panel chart
UP, DOWN = "#26a69a", "#ef5350"  # candle / histogram colours (green up, red down)


class ChartSpecError(ValueError):
    """The chart request can't be drawn. The message says how to fix it."""


class _Options(BaseModel):
    model_config = ConfigDict(extra="forbid")  # an unknown option is an error, not silently ignored


class NoOptions(_Options):
    pass


class CandlestickOptions(_Options):
    show_volume: bool = True


class MovingAverageOptions(_Options):
    windows: list[int] = Field(default=[20, 50, 200], min_length=1, max_length=4)
    average: Literal["sma", "ema"] = "sma"
    mark_crossovers: bool = Field(True, description="mark where the first two averages cross")


class BollingerOptions(_Options):
    window: int = Field(20, ge=5, le=100)
    k: float = Field(2.0, gt=0, le=4)


class RsiOptions(_Options):
    window: int = Field(14, ge=2, le=50)


class MacdOptions(_Options):
    fast: int = Field(12, ge=2, le=50)
    slow: int = Field(26, ge=3, le=100)
    signal: int = Field(9, ge=2, le=50)


class VolatilityOptions(_Options):
    window: int = Field(60, ge=10, le=252, description="trading days in each rolling window")


class FrequencyOptions(_Options):
    frequency: Literal["daily", "weekly", "monthly"] = "daily"


class HistogramOptions(FrequencyOptions):
    bins: int = Field(50, ge=5, le=200)


class VolumeOptions(_Options):
    average_window: int = Field(20, ge=2, le=200)


@dataclass(frozen=True)
class Recipe:
    name: str
    summary: str  # shown to the LLM in the tool description
    min_symbols: int
    max_symbols: int
    columns: tuple[str, ...]  # price columns to load
    warmup: bool  # indicator charts load extra history before start_date
    options: type[_Options]
    build: Callable[["ChartData", list[str], _Options], go.Figure]


@dataclass
class ChartData:
    """The loaded prices, one DataFrame (date x symbol) per column, plus the period asked for."""

    frames: dict[str, pd.DataFrame]
    start: date | None = None

    def __getitem__(self, column: str) -> pd.DataFrame:
        return self.frames[column]

    def trim(self, df: pd.DataFrame | pd.Series):
        """Drop the warm-up rows (loaded only so the indicators exist on the first day)."""
        return df[df.index >= pd.Timestamp(self.start)] if self.start else df


# ---------------------------------------------------------------- helpers


def _line(series: pd.Series, name: str, **kw) -> go.Scatter:
    s = series.dropna()
    return go.Scatter(x=s.index, y=s.round(2), mode="lines", name=name, **kw)


def _period_returns(prices: pd.DataFrame, frequency: str) -> pd.DataFrame:
    rule = {"daily": None, "weekly": "W-FRI", "monthly": "ME"}[frequency]
    p = prices if rule is None else prices.resample(rule).last()
    return p.pct_change(fill_method=None).dropna(how="all") * 100


def _finish(fig: go.Figure, title: str, y_title: str | None = None, height: int | None = None) -> go.Figure:
    fig.update_layout(
        title=title, template=TEMPLATE, hovermode="x unified", legend={"orientation": "h", "y": -0.15}
    )
    if y_title:
        fig.update_layout(yaxis_title=y_title)
    if height:
        fig.update_layout(height=height)
    return fig


def _panels(rows: int, titles: list[str], heights: list[float] | None = None) -> go.Figure:
    return make_subplots(
        rows=rows, cols=1, shared_xaxes=True, vertical_spacing=0.06, subplot_titles=titles, row_heights=heights
    )


def _names(symbols: list[str]) -> str:
    return ", ".join(symbols)


# ---------------------------------------------------------------- the recipes (pure: data in, figure out)


def growth_of_100(prices: pd.DataFrame) -> pd.DataFrame:
    common = prices.dropna()
    return common / common.iloc[0] * 100


def drawdowns(prices: pd.DataFrame) -> pd.DataFrame:
    return (prices / prices.cummax() - 1) * 100


def _simple_lines(data: pd.DataFrame, kind: str, y_title: str) -> go.Figure:
    fig = go.Figure([_line(data[c], c) for c in data.columns])
    fig.update_layout(xaxis_title="Date")
    return _finish(fig, f"{_names(list(data.columns))}: {kind}", y_title)


def build_growth(d: ChartData, symbols, o) -> go.Figure:
    return _simple_lines(growth_of_100(d["adj_close"]), "growth", "Value of ₹100 invested")


def build_price(d: ChartData, symbols, o) -> go.Figure:
    return _simple_lines(d["adj_close"], "price", "Adjusted price (₹)")


def build_drawdown(d: ChartData, symbols, o) -> go.Figure:
    return _simple_lines(drawdowns(d["adj_close"]), "drawdown", "% below previous peak")


def build_candlestick(d: ChartData, symbols, o: CandlestickOptions) -> go.Figure:
    s = symbols[0]
    ohlc = pd.DataFrame({c: d[c][s] for c in ("open", "high", "low", "close")}).dropna()
    candles = go.Candlestick(
        x=ohlc.index, open=ohlc["open"], high=ohlc["high"], low=ohlc["low"], close=ohlc["close"], name=s,
        increasing_line_color=UP, decreasing_line_color=DOWN, showlegend=False,
    )  # fmt: skip
    if not o.show_volume:
        fig = go.Figure([candles])
        fig.update_layout(xaxis_rangeslider_visible=False, yaxis_title="Price (₹)")
        return _finish(fig, f"{s}: daily candles")
    fig = _panels(2, ["Price (₹)", "Volume"], [0.75, 0.25])
    fig.add_trace(candles, row=1, col=1)
    vol = d["volume"][s].reindex(ohlc.index).fillna(0)
    colours = np.where(ohlc["close"] >= ohlc["open"], UP, DOWN)
    fig.add_trace(go.Bar(x=ohlc.index, y=vol, name="Volume", marker_color=colours, showlegend=False), row=2, col=1)
    fig.update_layout(xaxis_rangeslider_visible=False)
    return _finish(fig, f"{s}: daily candles and volume", height=520)


def build_moving_averages(d: ChartData, symbols, o: MovingAverageOptions) -> go.Figure:
    s, close = symbols[0], d["close"][symbols[0]].dropna()
    avg = sma if o.average == "sma" else ema
    lines = {n: avg(close, n) for n in o.windows}
    label = o.average.upper()
    fig = go.Figure([_line(d.trim(close), f"{s} close")])
    for n, line in lines.items():
        fig.add_trace(_line(d.trim(line), f"{label} {n}", line={"width": 1.5}))
    if o.mark_crossovers and len(o.windows) >= 2:
        a, b = o.windows[0], o.windows[1]
        events = d.trim(crossovers(lines[a], lines[b]))
        for direction, name, symbol, colour in ((1, "crossed above", "triangle-up", UP), (-1, "crossed below", "triangle-down", DOWN)):
            days = events[events == direction].index
            if len(days):
                fig.add_trace(go.Scatter(
                    x=days, y=lines[a].loc[days].round(2), mode="markers", name=f"{label} {a} {name} {label} {b}",
                    marker={"symbol": symbol, "size": 12, "color": colour},
                ))  # fmt: skip
    fig.update_layout(xaxis_title="Date")
    return _finish(fig, f"{s}: close with {label} {'/'.join(map(str, o.windows))}", "Price (₹)")


def build_bollinger(d: ChartData, symbols, o: BollingerOptions) -> go.Figure:
    s, close = symbols[0], d["close"][symbols[0]].dropna()
    bands = d.trim(bollinger(close, o.window, o.k)).dropna()
    fig = go.Figure([
        go.Scatter(x=bands.index, y=bands["upper"].round(2), mode="lines", name="upper band", line={"width": 1, "color": "#8c8c8c"}),
        go.Scatter(x=bands.index, y=bands["lower"].round(2), mode="lines", name="lower band", line={"width": 1, "color": "#8c8c8c"},
                   fill="tonexty", fillcolor="rgba(140,140,140,0.15)"),
        go.Scatter(x=bands.index, y=bands["middle"].round(2), mode="lines", name=f"SMA {o.window}", line={"width": 1, "dash": "dot"}),
        _line(d.trim(close), f"{s} close"),
    ])  # fmt: skip
    fig.update_layout(xaxis_title="Date")
    return _finish(fig, f"{s}: Bollinger bands ({o.window}, {o.k:g})", "Price (₹)")


def _guide_lines(fig: go.Figure, levels: tuple[float, ...], row: int | None = None) -> None:
    for level in levels:
        fig.add_hline(y=level, line_dash="dash", line_width=1, line_color="#9e9e9e", row=row, col=1 if row else None)


def build_rsi(d: ChartData, symbols, o: RsiOptions) -> go.Figure:
    values = {s: d.trim(rsi(d["close"][s].dropna(), o.window)) for s in symbols}
    if len(symbols) == 1:  # price on top, RSI below
        s = symbols[0]
        fig = _panels(2, [f"{s} close (₹)", f"RSI {o.window}"], [0.6, 0.4])
        fig.add_trace(_line(d.trim(d["close"][s]), f"{s} close"), row=1, col=1)
        fig.add_trace(_line(values[s], f"RSI {o.window}"), row=2, col=1)
        _guide_lines(fig, (30, 70), row=2)
        fig.update_yaxes(range=[0, 100], row=2, col=1)
        return _finish(fig, f"{s}: RSI {o.window}", height=520)
    fig = go.Figure([_line(values[s], s) for s in symbols])
    _guide_lines(fig, (30, 70))
    fig.update_layout(yaxis_range=[0, 100], xaxis_title="Date")
    return _finish(fig, f"{_names(symbols)}: RSI {o.window}", f"RSI {o.window} (70 overbought, 30 oversold)")


def build_macd(d: ChartData, symbols, o: MacdOptions) -> go.Figure:
    if o.slow <= o.fast:
        raise ChartSpecError("MACD option 'slow' must be bigger than 'fast' (default 12 / 26)")
    single = len(symbols) == 1
    titles = ([f"{symbols[0]} close (₹)"] if single else []) + [f"{s}: MACD {o.fast}/{o.slow}/{o.signal}" for s in symbols]
    fig = _panels(len(titles), titles, [0.55, 0.45] if single else None)
    row = 1
    if single:
        fig.add_trace(_line(d.trim(d["close"][symbols[0]]), f"{symbols[0]} close"), row=1, col=1)
        row = 2
    for i, s in enumerate(symbols):
        m = d.trim(macd(d["close"][s].dropna(), o.fast, o.slow, o.signal)).dropna()
        hist = m["histogram"].round(2)
        first = i == 0  # one legend entry per line type, not per stock
        fig.add_trace(go.Bar(x=m.index, y=hist, name="histogram", marker_color=np.where(hist >= 0, UP, DOWN),
                             legendgroup="hist", showlegend=first), row=row, col=1)  # fmt: skip
        fig.add_trace(_line(m["macd"], "MACD", line={"color": "#1f77b4"}, legendgroup="macd", showlegend=first), row=row, col=1)
        fig.add_trace(_line(m["signal"], "signal", line={"color": "#ff7f0e"}, legendgroup="signal", showlegend=first), row=row, col=1)
        row += 1
    return _finish(fig, f"{_names(symbols)}: MACD", height=300 + PANEL_HEIGHT * (len(titles) - 1))


def build_rolling_volatility(d: ChartData, symbols, o: VolatilityOptions) -> go.Figure:
    returns = d["adj_close"].pct_change(fill_method=None)
    vol = d.trim(returns.rolling(o.window, min_periods=o.window).std() * np.sqrt(TRADING_DAYS) * 100)
    fig = go.Figure([_line(vol[s], s) for s in symbols])
    fig.update_layout(xaxis_title="Date")
    return _finish(fig, f"{_names(symbols)}: {o.window}-day rolling volatility", "Annualised volatility (%)")


def build_return_histogram(d: ChartData, symbols, o: HistogramOptions) -> go.Figure:
    returns = _period_returns(d["adj_close"], o.frequency)
    fig = go.Figure([
        go.Histogram(x=returns[s].dropna().round(3), name=s, nbinsx=o.bins, opacity=0.6 if len(symbols) > 1 else 1)
        for s in symbols
    ])  # fmt: skip
    fig.update_layout(barmode="overlay", xaxis_title=f"{o.frequency.capitalize()} return (%)", hovermode="closest")
    return _finish(fig, f"{_names(symbols)}: distribution of {o.frequency} returns", "Number of periods")


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def monthly_returns(prices: pd.Series) -> pd.DataFrame:
    """Year x month table of % returns (each month's last price vs the previous month's)."""
    m = prices.dropna().resample("ME").last().pct_change(fill_method=None).dropna() * 100
    table = pd.DataFrame({"year": m.index.year, "month": m.index.month, "ret": m.to_numpy()})
    return table.pivot(index="year", columns="month", values="ret").reindex(columns=range(1, 13))


def build_monthly_returns(d: ChartData, symbols, o) -> go.Figure:
    if len(symbols) == 1:  # heatmap: one row per year
        s, table = symbols[0], monthly_returns(d["adj_close"][symbols[0]])
        z = table.round(2).to_numpy()
        fig = go.Figure(go.Heatmap(
            z=z, x=MONTHS, y=[str(y) for y in table.index], colorscale="RdYlGn", zmid=0,
            text=np.where(np.isnan(z), "", np.vectorize(lambda v: f"{v:+.1f}%")(np.nan_to_num(z))), texttemplate="%{text}",
            hovertemplate="%{x} %{y}: %{z:+.2f}%<extra></extra>", colorbar={"title": "%"},
        ))  # fmt: skip
        fig.update_layout(yaxis={"autorange": "reversed", "type": "category"}, hovermode="closest")
        return _finish(fig, f"{s}: monthly returns (%)", height=max(340, 120 + 28 * len(table)))
    monthly = _period_returns(d["adj_close"], "monthly")
    fig = go.Figure([go.Bar(x=monthly.index.strftime("%b %Y"), y=monthly[s].round(2), name=s) for s in symbols])
    fig.update_layout(barmode="group", xaxis_title="Month")
    return _finish(fig, f"{_names(symbols)}: monthly returns", "Return (%)")


def build_correlation_heatmap(d: ChartData, symbols, o: FrequencyOptions) -> go.Figure:
    corr = _period_returns(d["adj_close"][symbols].dropna(), o.frequency).corr().round(2)
    fig = go.Figure(go.Heatmap(
        z=corr.to_numpy(), x=symbols, y=symbols, colorscale="RdBu", zmin=-1, zmax=1, reversescale=True,
        texttemplate="%{z:.2f}", hovertemplate="%{y} vs %{x}: %{z:.2f}<extra></extra>", colorbar={"title": "corr"},
    ))  # fmt: skip
    fig.update_layout(yaxis={"autorange": "reversed"}, hovermode="closest")
    side = max(360, 120 + 45 * len(symbols))
    return _finish(fig, f"Correlation of {o.frequency} returns", height=side)


def build_risk_return(d: ChartData, symbols, o) -> go.Figure:
    returns = d["adj_close"].pct_change(fill_method=None)
    points = []
    for s in symbols:
        p = d["adj_close"][s].dropna()
        days = (p.index[-1] - p.index[0]).days
        if len(p) < 3 or days <= 0:
            raise ChartSpecError(f"not enough prices for {s} in that period")
        cagr = ((p.iloc[-1] / p.iloc[0]) ** (365.25 / days) - 1) * 100
        vol = returns[s].dropna().std() * np.sqrt(TRADING_DAYS) * 100
        points.append((s, round(float(vol), 2), round(float(cagr), 2)))
    fig = go.Figure(go.Scatter(
        x=[p[1] for p in points], y=[p[2] for p in points], text=[p[0] for p in points], mode="markers+text",
        textposition="top center", marker={"size": 12}, name="stocks",
        hovertemplate="%{text}: volatility %{x:.2f}%, CAGR %{y:.2f}%<extra></extra>",
    ))  # fmt: skip
    fig.update_layout(xaxis_title="Annualised volatility (%)", hovermode="closest", showlegend=False)
    return _finish(fig, f"Risk vs return: {_names(symbols)}", "CAGR (%)")


def build_volume(d: ChartData, symbols, o: VolumeOptions) -> go.Figure:
    s, vol = symbols[0], d["volume"][symbols[0]].fillna(0)
    avg = d.trim(sma(vol, o.average_window))
    vol = d.trim(vol)
    fig = go.Figure([
        go.Bar(x=vol.index, y=vol, name="volume", marker_color="rgba(31,119,180,0.6)"),
        _line(avg, f"{o.average_window}-day average", line={"color": "#ff7f0e"}),
    ])  # fmt: skip
    fig.update_layout(xaxis_title="Date")
    return _finish(fig, f"{s}: daily volume", "Shares traded")


RECIPES: dict[str, Recipe] = {r.name: r for r in [
    Recipe("growth", "growth of ₹100 (best for comparing performance)", 1, 10, ("adj_close",), False, NoOptions, build_growth),
    Recipe("price", "adjusted price over time", 1, 10, ("adj_close",), False, NoOptions, build_price),
    Recipe("drawdown", "% below the previous peak", 1, 10, ("adj_close",), False, NoOptions, build_drawdown),
    Recipe("candlestick", "daily candles + volume panel", 1, 1, ("open", "high", "low", "close", "volume"), False,
           CandlestickOptions, build_candlestick),
    Recipe("moving_averages", "close with SMA/EMA lines and crossover markers", 1, 1, ("close",), True,
           MovingAverageOptions, build_moving_averages),
    Recipe("bollinger", "close with Bollinger bands", 1, 1, ("close",), True, BollingerOptions, build_bollinger),
    Recipe("rsi", "RSI with 30/70 lines (1 stock: price + RSI panels)", 1, 6, ("close",), True, RsiOptions, build_rsi),
    Recipe("macd", "MACD, signal and histogram (one panel per stock)", 1, 4, ("close",), True, MacdOptions, build_macd),
    Recipe("rolling_volatility", "rolling annualised volatility", 1, 10, ("adj_close",), True, VolatilityOptions,
           build_rolling_volatility),
    Recipe("return_histogram", "distribution of returns", 1, 4, ("adj_close",), False, HistogramOptions,
           build_return_histogram),
    Recipe("monthly_returns", "monthly returns (1 stock: year x month heatmap)", 1, 6, ("adj_close",), False, NoOptions,
           build_monthly_returns),
    Recipe("correlation_heatmap", "correlation matrix of returns", 2, 20, ("adj_close",), False, FrequencyOptions,
           build_correlation_heatmap),
    Recipe("risk_return", "scatter of volatility vs CAGR", 1, 30, ("adj_close",), False, NoOptions, build_risk_return),
    Recipe("volume", "daily volume bars with an average line", 1, 1, ("volume",), True, VolumeOptions, build_volume),
]}  # fmt: skip

RecipeName = Literal[
    "growth", "price", "drawdown", "candlestick", "moving_averages", "bollinger", "rsi", "macd",
    "rolling_volatility", "return_histogram", "monthly_returns", "correlation_heatmap", "risk_return", "volume",
]  # fmt: skip
assert set(RecipeName.__args__) == set(RECIPES), "RecipeName and RECIPES must list the same charts"


def _option_help(model: type[_Options]) -> str:
    fields = [f"{name}={info.default!r}" for name, info in model.model_fields.items()]
    return ", ".join(fields) if fields else "none"


def recipe_catalog() -> str:
    """One line per recipe, for the tool description: name, what it shows, how many stocks, options."""
    lines = []
    for r in RECIPES.values():
        count = "1 stock" if r.max_symbols == 1 else f"{r.min_symbols}-{r.max_symbols} stocks"
        lines.append(f"  {r.name} ({count}): {r.summary}; options: {_option_help(r.options)}")
    return "\n".join(lines)


# ---------------------------------------------------------------- validation + building


def _error_text(e: ValidationError) -> str:
    parts = []
    for err in e.errors():
        where = ".".join(str(p) for p in err["loc"]) or "options"
        parts.append(f"option '{where}': {err['msg']}")
    return "; ".join(parts)


def validate_recipe_spec(
    recipe: str, symbols: list[str], start: date | None, end: date | None, options: dict | None
) -> dict:
    """Check a chart request and return the full spec (options with defaults), or raise ChartSpecError."""
    if recipe not in RECIPES:
        raise ChartSpecError(f"unknown chart kind '{recipe}'. Choose one of: {', '.join(RECIPES)}")
    r = RECIPES[recipe]
    syms = list(dict.fromkeys(s.strip().upper() for s in symbols if s.strip()))  # dedupe, keep order
    if not r.min_symbols <= len(syms) <= r.max_symbols:
        need = str(r.min_symbols) if r.min_symbols == r.max_symbols else f"{r.min_symbols} to {r.max_symbols}"
        hint = " Call make_chart once per stock." if r.max_symbols == 1 else ""
        raise ChartSpecError(f"'{recipe}' charts take {need} stock(s), got {len(syms)}.{hint}")
    if start and end and start > end:
        raise ChartSpecError(f"start_date {start} is after end_date {end}")
    try:
        opts = r.options(**(options or {}))
    except ValidationError as e:
        raise ChartSpecError(f"bad options for '{recipe}': {_error_text(e)}. Valid options: {_option_help(r.options)}") from e
    return {
        "type": "recipe",
        "recipe": recipe,
        "symbols": syms,
        "start_date": start.isoformat() if start else None,
        "end_date": end.isoformat() if end else None,
        "options": opts.model_dump(),
    }


def load_window(spec: dict) -> tuple[date | None, date | None]:
    """The dates to load: indicator charts start WARMUP_DAYS earlier so their lines exist on day one."""
    start = date.fromisoformat(spec["start_date"]) if spec["start_date"] else None
    end = date.fromisoformat(spec["end_date"]) if spec["end_date"] else None
    if start and RECIPES[spec["recipe"]].warmup:
        start = start - timedelta(days=WARMUP_DAYS)
    return start, end


def build_recipe_figure(spec: dict, frames: dict[str, pd.DataFrame]) -> go.Figure:
    """Draw a validated spec from already-loaded prices (one DataFrame per column)."""
    r = RECIPES[spec["recipe"]]
    start = date.fromisoformat(spec["start_date"]) if spec["start_date"] else None
    data = ChartData(frames, start)
    if data.trim(frames[r.columns[0]]).dropna(how="all").shape[0] < 2:
        raise ChartSpecError("fewer than 2 trading days of prices in that period")
    return r.build(data, spec["symbols"], r.options(**spec["options"]))
