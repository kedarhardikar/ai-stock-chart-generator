import { describe, expect, it } from "vitest";

import { SseParser, readEvents } from "./sse";

describe("SseParser", () => {
  it("parses complete events", () => {
    const events = new SseParser().feed('event: route\ndata: {"next": "data"}\n\nevent: done\ndata: {}\n\n');
    expect(events).toEqual([
      { event: "route", data: { next: "data" } },
      { event: "done", data: {} },
    ]);
  });

  it("waits for the rest of an event split across network chunks", () => {
    const parser = new SseParser();
    expect(parser.feed('event: tok')).toEqual([]);
    expect(parser.feed('en\ndata: {"text": "TC')).toEqual([]);
    expect(parser.feed('S"}\n')).toEqual([]);
    expect(parser.feed("\n")).toEqual([{ event: "token", data: { text: "TCS" } }]);
  });

  it("handles Windows line endings, comments and multi-line data", () => {
    const events = new SseParser().feed(': ping\r\n\r\nevent: x\r\ndata: "a\r\ndata: b"\r\n\r\n');
    expect(events).toEqual([{ event: "x", data: '"a\nb"' }]); // not JSON once joined: kept as text
  });

  it("uses 'message' when there is no event name", () => {
    expect(new SseParser().feed("data: 1\n\n")).toEqual([{ event: "message", data: 1 }]);
  });
});

describe("readEvents", () => {
  it("reads events from a streaming fetch response", async () => {
    const body = new ReadableStream({
      start(controller) {
        const enc = new TextEncoder();
        controller.enqueue(enc.encode('event: token\ndata: {"text": "Hi"}\n\nevent: do'));
        controller.enqueue(enc.encode("ne\ndata: {}")); // last event without its empty line
        controller.close();
      },
    });
    const events = [];
    for await (const e of readEvents(new Response(body))) events.push(e.event);
    expect(events).toEqual(["token", "done"]);
  });
});
