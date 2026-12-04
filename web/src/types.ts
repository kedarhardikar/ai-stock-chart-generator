// The shapes of the data the backend sends (see src/dalalbot/api/schemas.py and agents/events.py).

export type Chart = {
  id?: string | null; // unique chart id (its file name)
  spec?: Record<string, unknown> | null; // how the backend rebuilds it (recipe or SQL + chart spec)
  title: string;
  kind: string;
  symbols: string[];
  html_url: string | null; // interactive Plotly page, opens in a new tab
  json_url: string | null; // Plotly figure (data + layout), drawn inside the chat
};

/** A chart saved in Superset (M8): its link, and how it differs if Superset has no exact match. */
export type SavedChart = { url: string; note: string };

/** One thing the team did while answering (shown as small badges under the answer). */
export type Step =
  | { kind: "route"; next: string; task: string }
  | { kind: "tool_call"; worker: string; tool: string; args: Record<string, unknown> }
  | { kind: "tool_result"; worker: string; tool: string; text: string }
  | { kind: "report"; worker: string; text: string }
  | { kind: "summary"; text: string };

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  text: string;
  charts: Chart[];
  steps: Step[];
  status: "streaming" | "done" | "error";
  error?: string;
};

export type ThreadInfo = {
  thread_id: string;
  title: string;
  last_activity: string; // ISO time, UTC
  steps: number;
};

export type History = {
  thread_id: string;
  summary: string;
  messages: { role: "user" | "assistant"; text: string; charts: Chart[] }[];
};

/** One Server-Sent Event: its name ("route", "token", "answer", ...) and its JSON data. */
export type ServerEvent = { event: string; data: any }; // data differs per event: see chatState.ts
