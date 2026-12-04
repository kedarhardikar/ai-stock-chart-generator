"""The shapes of the API's requests and responses (FastAPI checks them and shows them at /docs)."""

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000, description="the user's question")


class ChartOut(BaseModel):
    id: str | None = Field(None, description="the chart's file name without extension (unique)")
    title: str
    kind: str
    symbols: list[str]
    html_url: str | None = Field(None, description="open in a browser (interactive Plotly page)")
    json_url: str | None = Field(None, description="Plotly figure JSON, for drawing the chart inside the UI")
    spec: dict | None = Field(None, description="how to rebuild the chart: a recipe + options, or SQL + chart spec")


class SaveChartRequest(BaseModel):
    id: str | None = Field(None, max_length=120, description="the chart's id (names its data table in Superset)")
    title: str = Field("", max_length=255)
    spec: dict = Field(description="the chart's spec, exactly as the API sent it")


class SaveChartOut(BaseModel):
    url: str = Field(description="the chart in Superset (opens in your browser)")
    note: str = Field("", description="how the Superset version differs, if Superset has no exact match")


class NewThreadOut(BaseModel):
    thread_id: str


class ThreadOut(BaseModel):
    thread_id: str
    title: str = Field(description="the first question, shortened")
    last_activity: str = Field(description="ISO timestamp (UTC) of the last saved step")
    steps: int


class MessageOut(BaseModel):
    role: str = Field(description='"user" or "assistant"')
    text: str
    charts: list[ChartOut] = []


class HistoryOut(BaseModel):
    thread_id: str
    summary: str = Field("", description="running summary of older turns (empty if none yet)")
    messages: list[MessageOut]


class SummaryOut(BaseModel):
    thread_id: str
    summary: str
    folded_turns: int = Field(description="how many turns were added to the summary just now")


class HealthOut(BaseModel):
    status: str
    llm: str
