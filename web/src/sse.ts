// Reading a Server-Sent Events stream from a fetch() response.
//
// The browser's built-in EventSource only does GET requests, but our chat endpoint is a POST (the
// question is in the body). So we read the response body ourselves. The wire format is simple:
//
//     event: route
//     data: {"next": "analyst", "task": "..."}
//                                              <- an empty line ends one event
//
// Network chunks can end anywhere (even mid-line), so SseParser keeps the unfinished part in a buffer.

import type { ServerEvent } from "./types";

export class SseParser {
  private buffer = "";

  /** Add a chunk of text; get back every event that is now complete. */
  feed(chunk: string): ServerEvent[] {
    this.buffer += chunk.replace(/\r\n?/g, "\n");
    const events: ServerEvent[] = [];
    let end: number;
    while ((end = this.buffer.indexOf("\n\n")) !== -1) {
      const block = this.buffer.slice(0, end);
      this.buffer = this.buffer.slice(end + 2);
      const event = parseBlock(block);
      if (event) events.push(event);
    }
    return events;
  }
}

function parseBlock(block: string): ServerEvent | null {
  let name = "message";
  const data: string[] = [];
  for (const line of block.split("\n")) {
    if (!line || line.startsWith(":")) continue; // ":" lines are comments / keep-alive pings
    const colon = line.indexOf(":");
    const field = colon === -1 ? line : line.slice(0, colon);
    const value = colon === -1 ? "" : line.slice(colon + 1).replace(/^ /, "");
    if (field === "event") name = value;
    else if (field === "data") data.push(value);
  }
  if (!data.length) return null;
  const text = data.join("\n");
  try {
    return { event: name, data: JSON.parse(text) };
  } catch {
    return { event: name, data: text };
  }
}

/** Yield the events of a streaming response as they arrive. */
export async function* readEvents(response: Response): AsyncGenerator<ServerEvent> {
  if (!response.body) return;
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  const parser = new SseParser();
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    yield* parser.feed(value);
  }
  yield* parser.feed("\n\n"); // a last event without its closing empty line
}
