import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { emptyState } from "../chatState";
import type { ChatMessage } from "../types";
import ChartCard from "./ChartCard";
import ChatWindow, { EXAMPLES } from "./ChatWindow";
import MessageView from "./MessageView";
import { describe as describeStep } from "./StepList";
import ThreadSidebar, { shortTime } from "./ThreadSidebar";

// Plotly can't draw in a fake DOM: replace it with a spy.
const plotly = vi.hoisted(() => ({ react: vi.fn(async () => {}), relayout: vi.fn(async () => {}), purge: vi.fn() }));
vi.mock("plotly.js-dist-min", () => ({ default: plotly }));

afterEach(() => vi.restoreAllMocks());

const answer = (over: Partial<ChatMessage> = {}): ChatMessage => ({
  id: "a1",
  role: "assistant",
  text: "",
  charts: [],
  steps: [],
  status: "done",
  ...over,
});

describe("MessageView", () => {
  it("renders Markdown answers, including tables", () => {
    render(<MessageView message={answer({ text: "**Infosys** fell.\n\n| Stock | Return |\n|---|---|\n| TCS | -25.5% |" })} />);
    expect(screen.getByText("Infosys").tagName).toBe("STRONG");
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "-25.5%" })).toBeInTheDocument();
  });

  it("shows the latest step live while answering", () => {
    render(
      <MessageView
        message={answer({
          status: "streaming",
          steps: [
            { kind: "route", next: "data", task: "load TCS" },
            { kind: "tool_call", worker: "data", tool: "find_stock", args: { name: "tcs" } },
          ],
        })}
      />,
    );
    expect(screen.getByText("Working on it…")).toBeInTheDocument();
    expect(screen.getAllByText("find_stock(name=tcs)")).toHaveLength(2); // live line + the full list
    expect(screen.getByText("2 steps")).toBeInTheDocument();
  });

  it("shows errors", () => {
    render(<MessageView message={answer({ status: "error", error: "Groq is down" })} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Groq is down");
  });
});

describe("step descriptions", () => {
  it("read like what happened", () => {
    expect(describeStep({ kind: "route", next: "finish", task: "" })).toEqual({ who: "supervisor", text: "→ writing the answer" });
    expect(describeStep({ kind: "tool_call", worker: "viz", tool: "make_chart", args: { symbols: ["TCS", "INFY"] } }).text).toBe(
      "make_chart(symbols=TCS,INFY)",
    );
  });
});

describe("ChartCard", () => {
  it("fetches the Plotly JSON and draws it", async () => {
    const figure = { data: [{ x: [1, 2], y: [100, 110] }], layout: { title: { text: "t" } } };
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify(figure)));
    render(
      <ChartCard
        chart={{ title: "TCS: growth", kind: "growth", symbols: ["TCS"], html_url: "/charts/files/a.html", json_url: "/charts/files/a.json" }}
      />,
    );
    expect(screen.getByRole("link", { name: /open full chart/i })).toHaveAttribute("href", "/charts/files/a.html");
    await waitFor(() => expect(plotly.react).toHaveBeenCalled());
    expect(fetch).toHaveBeenCalledWith("/charts/files/a.json");
    const [, data] = plotly.react.mock.calls[0] as unknown as [HTMLElement, unknown[]];
    expect(data).toEqual(figure.data);
  });

  it("says so when the chart file is missing", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("nope", { status: 404 }));
    render(<ChartCard chart={{ title: "x", kind: "price", symbols: [], html_url: null, json_url: "/charts/files/gone.json" }} />);
    expect(await screen.findByRole("alert")).toHaveTextContent("not found (404)");
  });

  const withSpec = {
    id: "c1", title: "TCS: price", kind: "price", symbols: ["TCS"], html_url: null, json_url: "/charts/files/c1.json",
    spec: { type: "recipe", recipe: "price" },
  };
  const respond = (save: Response) =>
    vi.spyOn(globalThis, "fetch").mockImplementation(async (url) =>
      String(url) === "/charts/save" ? save : new Response(JSON.stringify({ data: [] })),
    );

  it("has no Save button when the chart has no spec (charts from before M8)", () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify({ data: [] })));
    render(<ChartCard chart={{ title: "x", kind: "price", symbols: [], html_url: null, json_url: "/charts/files/x.json" }} />);
    expect(screen.queryByRole("button", { name: /save to superset/i })).toBeNull();
  });

  it("saves to Superset and shows the link and the note", async () => {
    respond(new Response(JSON.stringify({ url: "http://localhost:8088/explore/?slice_id=7", note: "pivot table" })));
    render(<ChartCard chart={withSpec} />);
    await userEvent.click(screen.getByRole("button", { name: /save to superset/i }));
    const link = await screen.findByRole("link", { name: /open it there/i });
    expect(link).toHaveAttribute("href", "http://localhost:8088/explore/?slice_id=7");
    expect(screen.getByText(/pivot table/)).toBeInTheDocument();
    const [, init] = vi.mocked(fetch).mock.calls.find(([url]) => String(url) === "/charts/save")!;
    expect(JSON.parse(String(init!.body))).toEqual({ id: "c1", title: "TCS: price", spec: withSpec.spec });
  });

  it("shows the backend's message when Superset is off", async () => {
    const off = "Superset is not running, so the chart was not saved there.";
    respond(new Response(JSON.stringify({ detail: off }), { status: 503 }));
    render(<ChartCard chart={withSpec} />);
    await userEvent.click(screen.getByRole("button", { name: /save to superset/i }));
    expect(await screen.findByRole("status")).toHaveTextContent(off);
    expect(screen.getByRole("button", { name: /save to superset/i })).toBeEnabled(); // can try again
  });
});

describe("ThreadSidebar", () => {
  const threads = [
    { thread_id: "t1", title: "Compare TCS and INFY", last_activity: "2026-11-27T06:30:00+00:00", steps: 9 },
    { thread_id: "t2", title: "IRCTC vs NIFTY", last_activity: "2026-11-20T06:30:00+00:00", steps: 5 },
  ];

  it("lists chats, marks the open one, and opens a chat on click", async () => {
    const onSelect = vi.fn();
    const onNew = vi.fn();
    render(<ThreadSidebar threads={threads} activeId="t1" onNew={onNew} onSelect={onSelect} />);
    expect(screen.getByRole("button", { name: /Compare TCS and INFY/ })).toHaveAttribute("aria-current", "page");
    await userEvent.click(screen.getByRole("button", { name: /IRCTC vs NIFTY/ }));
    expect(onSelect).toHaveBeenCalledWith("t2");
    await userEvent.click(screen.getByRole("button", { name: "+ New chat" }));
    expect(onNew).toHaveBeenCalled();
  });

  it("shows a time for today and a date for older chats", () => {
    const now = new Date("2026-11-27T12:00:00");
    expect(shortTime(new Date("2026-11-27T09:05:00").toISOString(), now)).toMatch(/09:05|9:05/);
    expect(shortTime(new Date("2026-11-20T09:05:00").toISOString(), now)).toMatch(/20/);
  });
});

describe("ChatWindow", () => {
  const props = { notice: "", llm: "groq / gpt-oss-120b", onSummarize: vi.fn(), onNew: vi.fn() };

  it("sends with Enter and clears the box", async () => {
    const onSend = vi.fn();
    render(<ChatWindow {...props} state={{ ...emptyState, threadId: "t1" }} onSend={onSend} />);
    const box = screen.getByRole("textbox", { name: "Your question" });
    await userEvent.type(box, "How did TCS do?{Enter}");
    expect(onSend).toHaveBeenCalledWith("How did TCS do?");
    expect(box).toHaveValue("");
  });

  it("offers example questions in an empty chat", async () => {
    const onSend = vi.fn();
    render(<ChatWindow {...props} state={{ ...emptyState, threadId: "t1" }} onSend={onSend} />);
    await userEvent.click(screen.getByRole("button", { name: EXAMPLES[0] }));
    expect(onSend).toHaveBeenCalledWith(EXAMPLES[0]);
  });

  it("blocks sending and summarising while an answer streams", () => {
    const state = {
      ...emptyState,
      threadId: "t1",
      busy: true,
      messages: [
        { ...answer(), id: "u1", role: "user" as const, text: "q" },
        answer({ id: "a1", status: "streaming" }),
      ],
    };
    render(<ChatWindow {...props} state={state} onSend={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Summarize now" })).toBeDisabled();
    expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("q");
  });

  it("shows the summary of earlier turns", () => {
    render(<ChatWindow {...props} state={{ ...emptyState, threadId: "t1", summary: "They compared banks." }} onSend={vi.fn()} />);
    expect(screen.getByText("They compared banks.")).toBeInTheDocument();
  });
});
