import { describe, expect, it } from "vitest";

import { type Action, type ChatState, chatReducer, emptyState } from "./chatState";
import type { Chart } from "./types";

const CHART: Chart = {
  title: "TCS, INFY: growth",
  kind: "growth",
  symbols: ["TCS", "INFY"],
  html_url: "/charts/files/a.html",
  json_url: "/charts/files/a.json",
};

const run = (state: ChatState, ...actions: Action[]) => actions.reduce(chatReducer, state);
const ev = (event: string, data: object): Action => ({ type: "event", event: { event, data } });

describe("chatReducer", () => {
  it("builds an answer from a stream of events", () => {
    const state = run(
      { ...emptyState, threadId: "t1" },
      { type: "ask", text: "compare TCS and INFY" },
      ev("thread", { thread_id: "t1" }),
      ev("route", { next: "data", task: "load TCS, INFY" }),
      ev("tool_call", { worker: "data", tool: "find_stock", args: { name: "tcs" } }),
      ev("report", { worker: "data", text: "loaded" }),
      ev("chart", CHART),
      ev("token", { text: "TCS " }),
      ev("token", { text: "fell." }),
    );
    expect(state.busy).toBe(true);
    const answer = state.messages[1];
    expect(answer).toMatchObject({ role: "assistant", text: "TCS fell.", status: "streaming", charts: [CHART] });
    expect(answer.steps.map((s) => s.kind)).toEqual(["route", "tool_call", "report"]);

    const done = run(state, ev("answer", { text: "TCS fell 25%.", charts: [CHART] }), ev("done", {}));
    expect(done.busy).toBe(false);
    expect(done.messages[1]).toMatchObject({ text: "TCS fell 25%.", status: "done", charts: [CHART] }); // not doubled
    expect(done.messages[0]).toMatchObject({ role: "user", text: "compare TCS and INFY" });
  });

  it("keeps an error visible after the stream ends", () => {
    const state = run(emptyState, { type: "ask", text: "hi" }, ev("error", { message: "Groq is down" }), ev("done", {}));
    expect(state.messages[1]).toMatchObject({ status: "error", error: "Groq is down" });
    expect(state.busy).toBe(false);
  });

  it("marks a failed request on the answer", () => {
    const state = run(emptyState, { type: "ask", text: "hi" }, { type: "failed", error: "API not running" });
    expect(state.messages[1]).toMatchObject({ status: "error", error: "API not running" });
    expect(state.busy).toBe(false);
  });

  it("opens a saved chat with its summary", () => {
    const state = chatReducer(emptyState, {
      type: "open",
      threadId: "t2",
      history: {
        thread_id: "t2",
        summary: "They compared banks.",
        messages: [
          { role: "user", text: "q", charts: [] },
          { role: "assistant", text: "a", charts: [CHART] },
        ],
      },
    });
    expect(state).toMatchObject({ threadId: "t2", summary: "They compared banks.", busy: false });
    expect(state.messages.map((m) => [m.role, m.status])).toEqual([
      ["user", "done"],
      ["assistant", "done"],
    ]);
  });

  it("remembers a summary that arrives in the stream", () => {
    const state = run(emptyState, { type: "ask", text: "q" }, ev("summary", { text: "Earlier: TCS vs INFY." }));
    expect(state.summary).toBe("Earlier: TCS vs INFY.");
    expect(state.messages[1].steps).toEqual([{ kind: "summary", text: "Earlier: TCS vs INFY." }]);
  });
});
