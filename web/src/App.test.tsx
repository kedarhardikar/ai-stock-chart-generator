// The whole app with a fake backend: open, ask a question, watch the answer stream in.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, expect, it, vi } from "vitest";

import App from "./App";
import type { ServerEvent } from "./types";

const fake = vi.hoisted(() => ({
  api: {
    health: vi.fn(async () => ({ status: "ok", llm: "groq / openai/gpt-oss-120b" })),
    listThreads: vi.fn(async () => [] as unknown[]),
    newThread: vi.fn(async () => "chat-new"),
    history: vi.fn(),
    summarize: vi.fn(async () => ({ summary: "They asked about TCS.", folded_turns: 1 })),
    chat: vi.fn(),
  },
}));
vi.mock("./api", () => ({ api: fake.api, ApiError: class extends Error {} }));
vi.mock("plotly.js-dist-min", () => ({ default: { react: vi.fn(), purge: vi.fn() } }));

async function* stream(events: ServerEvent[]) {
  for (const e of events) yield e;
}

beforeEach(() => {
  window.location.hash = "";
  vi.clearAllMocks();
});

it("asks a question and shows the streamed answer", async () => {
  fake.api.chat.mockImplementation(() =>
    stream([
      { event: "thread", data: { thread_id: "chat-new" } },
      { event: "route", data: { next: "analyst", task: "TCS returns" } },
      { event: "token", data: { text: "TCS rose " } },
      { event: "token", data: { text: "12%." } },
      { event: "route", data: { next: "finish", task: "" } },
      { event: "answer", data: { text: "TCS rose **12%**.", charts: [] } },
      { event: "done", data: {} },
    ]),
  );
  render(<App />);
  expect(await screen.findByText("groq / openai/gpt-oss-120b")).toBeInTheDocument();
  await waitFor(() => expect(window.location.hash).toBe("#chat-new"));

  await userEvent.type(screen.getByRole("textbox", { name: "Your question" }), "How did TCS do?{Enter}");

  expect(await screen.findByText("12%")).toHaveProperty("tagName", "STRONG"); // final Markdown answer
  expect(fake.api.chat).toHaveBeenCalledWith("chat-new", "How did TCS do?", expect.any(AbortSignal));
  expect(screen.getByText("2 steps")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled(); // empty box
  expect(fake.api.listThreads).toHaveBeenCalledTimes(2); // on start + after the answer (new title)

  await userEvent.click(screen.getByRole("button", { name: "Summarize now" }));
  expect(await screen.findByText("They asked about TCS.")).toBeInTheDocument();
});

it("reopens the chat named in the address", async () => {
  window.location.hash = "#demo-m5";
  fake.api.history.mockResolvedValue({
    thread_id: "demo-m5",
    summary: "",
    messages: [
      { role: "user", text: "Compare HDFC Bank and ICICI Bank", charts: [] },
      { role: "assistant", text: "ICICI did better.", charts: [] },
    ],
  });
  render(<App />);
  expect(await screen.findByText("ICICI did better.")).toBeInTheDocument();
  expect(fake.api.history).toHaveBeenCalledWith("demo-m5");
  expect(fake.api.newThread).not.toHaveBeenCalled();
});

it("tells you when the backend isn't running", async () => {
  fake.api.health.mockRejectedValueOnce(new Error("Failed to fetch"));
  render(<App />);
  expect(await screen.findByRole("status")).toHaveTextContent("Failed to fetch");
  expect(window.location.hash).toMatch(/^#chat-/); // a new chat is open anyway
});
