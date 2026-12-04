// Every call to the backend, in one place. In development Vite forwards these paths to
// http://127.0.0.1:8000 (see vite.config.ts), so the URLs here have no host.

import { readEvents } from "./sse";
import type { Chart, History, SavedChart, ServerEvent, ThreadInfo } from "./types";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

export const NOT_RUNNING = "The dalalbot API isn't answering. Start it with: uv run python -m dalalbot.api";

/** fetch(), but "server not running" becomes one clear message. */
async function send(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(path, init);
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new ApiError(0, NOT_RUNNING); // no connection at all
  }
  if (!response.ok) throw await toError(response);
  return response;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  return (await send(path, init)).json() as Promise<T>;
}

async function toError(response: Response): Promise<ApiError> {
  let body: { detail?: unknown } | null = null;
  try {
    body = await response.json(); // FastAPI errors are JSON: {"detail": "..."}
  } catch {
    // not JSON: the request never reached FastAPI
  }
  // Vite's proxy answers 5xx without a JSON body when the backend isn't running
  if (!body && response.status >= 500) return new ApiError(response.status, NOT_RUNNING);
  const detail = typeof body?.detail === "string" ? body.detail : JSON.stringify(body?.detail ?? response.statusText);
  return new ApiError(response.status, detail);
}

export const api = {
  health: () => request<{ status: string; llm: string }>("/health"),

  listThreads: () => request<ThreadInfo[]>("/threads"),

  newThread: async () => (await request<{ thread_id: string }>("/threads", { method: "POST" })).thread_id,

  history: (threadId: string) => request<History>(`/threads/${encodeURIComponent(threadId)}/messages`),

  summarize: (threadId: string) =>
    request<{ summary: string; folded_turns: number }>(`/threads/${encodeURIComponent(threadId)}/summarize`, {
      method: "POST",
    }),

  /** M8: re-create a chart in Superset. If Superset is off, the error message says so. */
  saveToSuperset: (chart: Chart) =>
    request<SavedChart>("/charts/save", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: chart.id, title: chart.title, spec: chart.spec }),
    }),

  /** Ask a question; yields the answer's events as they stream in. */
  async *chat(threadId: string, message: string, signal?: AbortSignal): AsyncGenerator<ServerEvent> {
    const response = await send(`/threads/${encodeURIComponent(threadId)}/chat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
      signal,
    });
    yield* readEvents(response);
  },
};
