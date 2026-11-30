import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError, NOT_RUNNING, api } from "./api";

afterEach(() => vi.restoreAllMocks());
const respond = (response: Response | Error) =>
  vi.spyOn(globalThis, "fetch").mockImplementation(async () => {
    if (response instanceof Error) throw response;
    return response;
  });

describe("api errors", () => {
  it("says how to start the backend when nothing answers", async () => {
    respond(new TypeError("Failed to fetch"));
    await expect(api.listThreads()).rejects.toThrow(NOT_RUNNING);
  });

  it("says the same when Vite's proxy can't reach the backend", async () => {
    respond(new Response("", { status: 500 }));
    await expect(api.health()).rejects.toThrow(NOT_RUNNING);
  });

  it("passes on FastAPI's own error message", async () => {
    respond(new Response(JSON.stringify({ detail: "This conversation is still answering the previous question." }), { status: 409 }));
    const error = await api.chat("t1", "hi").next().catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 409, message: "This conversation is still answering the previous question." });
  });
});

describe("api.chat", () => {
  it("POSTs the question and yields the streamed events", async () => {
    const fetch = respond(new Response('event: token\ndata: {"text": "Hi"}\n\nevent: done\ndata: {}\n\n'));
    const events = [];
    for await (const e of api.chat("chat-1", "How did TCS do?")) events.push(e);
    expect(events.map((e) => e.event)).toEqual(["token", "done"]);
    const [url, init] = fetch.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/threads/chat-1/chat");
    expect(init).toMatchObject({ method: "POST", body: JSON.stringify({ message: "How did TCS do?" }) });
  });
});
