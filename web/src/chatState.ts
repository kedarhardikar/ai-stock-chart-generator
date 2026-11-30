// The chat's state and every way it can change, as ONE pure function (a "reducer").
// No network, no React here, so it is easy to test: give it a state and an action, check the result.

import type { ChatMessage, History, ServerEvent, Step } from "./types";

export type ChatState = {
  threadId: string | null;
  messages: ChatMessage[];
  summary: string; // running summary of older turns (empty if none)
  busy: boolean; // an answer is streaming
};

export type Action =
  | { type: "open"; threadId: string; history?: History } // switch to a chat (new or saved)
  | { type: "ask"; text: string } // the user sent a question
  | { type: "event"; event: ServerEvent } // one streamed event of the answer
  | { type: "failed"; error: string } // the request itself failed
  | { type: "summarized"; summary: string };

export const emptyState: ChatState = { threadId: null, messages: [], summary: "", busy: false };

let nextId = 0;
const newId = () => `m${++nextId}`;

export function chatReducer(state: ChatState, action: Action): ChatState {
  switch (action.type) {
    case "open":
      return {
        threadId: action.threadId,
        summary: action.history?.summary ?? "",
        busy: false,
        messages: (action.history?.messages ?? []).map((m) => ({ ...m, id: newId(), steps: [], status: "done" })),
      };

    case "ask":
      return {
        ...state,
        busy: true,
        messages: [
          ...state.messages,
          { id: newId(), role: "user", text: action.text, charts: [], steps: [], status: "done" },
          { id: newId(), role: "assistant", text: "", charts: [], steps: [], status: "streaming" },
        ],
      };

    case "event":
      return applyEvent(state, action.event);

    case "failed":
      return { ...updateLast(state, (m) => ({ ...m, status: "error", error: action.error })), busy: false };

    case "summarized":
      return { ...state, summary: action.summary };
  }
}

function updateLast(state: ChatState, change: (m: ChatMessage) => ChatMessage): ChatState {
  const last = state.messages.at(-1);
  if (!last || last.role !== "assistant") return state;
  return { ...state, messages: [...state.messages.slice(0, -1), change(last)] };
}

const addStep = (step: Step) => (m: ChatMessage) => ({ ...m, steps: [...m.steps, step] });

function applyEvent(state: ChatState, { event, data }: ServerEvent): ChatState {
  switch (event) {
    case "token": // the answer as it is being written
      return updateLast(state, (m) => ({ ...m, text: m.text + data.text }));
    case "answer": // the final, cleaned-up answer replaces the streamed text
      return updateLast(state, (m) => ({ ...m, text: data.text, charts: data.charts }));
    case "chart": // shown as soon as it exists (the answer repeats it)
      return updateLast(state, (m) => ({ ...m, charts: [...m.charts, data] }));
    case "route":
    case "tool_call":
    case "tool_result":
    case "report":
      return updateLast(state, addStep({ kind: event, ...data }));
    case "summary":
      return { ...updateLast(state, addStep({ kind: "summary", text: data.text })), summary: data.text };
    case "error":
      return updateLast(state, (m) => ({ ...m, status: "error", error: data.message }));
    case "done":
      return { ...updateLast(state, (m) => ({ ...m, status: m.status === "error" ? "error" : "done" })), busy: false };
    default: // "thread" and anything new: nothing to show
      return state;
  }
}
