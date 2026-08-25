import { describe, expect, it } from "vitest";

import { consumeSseStream } from "./chat";
import type { ChatStreamEvent } from "./chat";

describe("consumeSseStream", () => {
  it("preserves ordered events across arbitrary response chunks", async () => {
    const encoder = new TextEncoder();
    const chunks = [
      "id: 1\r",
      "\nevent: accepted\r\ndata: {\"run_id\":\"run-1\"}\r\n\r\nevent: answer_",
      "delta\ndata: {\"text\":\"Grounded \"}\n\nevent: answer_delta\ndata: {\"text\":\"answer\"}\n\n",
      "event: completed\ndata: {\"message_id\":\"message-1\"}\n\n",
    ];
    const stream = streamFrom(chunks, encoder);
    const events: ChatStreamEvent[] = [];

    await consumeSseStream(stream, (event) => {
      events.push(event);
    });

    expect(events.map((event) => event.event)).toEqual([
      "accepted",
      "answer_delta",
      "answer_delta",
      "completed",
    ]);
    expect(events[0]).toMatchObject({ id: "1", data: { run_id: "run-1" } });
  });

  it("ignores forward-compatible unknown events", async () => {
    const stream = streamFrom([
      "event: heartbeat\ndata: {}\n\nevent: cancelled\ndata: {\"run_id\":\"run-1\"}\n\n",
    ], new TextEncoder());
    const events: ChatStreamEvent[] = [];

    await consumeSseStream(stream, (event) => {
      events.push(event);
    });

    expect(events).toHaveLength(1);
    expect(events[0]?.event).toBe("cancelled");
  });
});

function streamFrom(chunks: readonly string[], encoder: TextEncoder): ReadableStream<Uint8Array> {
  return new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
}
