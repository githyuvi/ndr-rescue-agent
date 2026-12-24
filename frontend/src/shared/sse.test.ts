import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { openStream, type EventSourceLike } from "./sse";

class FakeSource implements EventSourceLike {
  readyState = 0;
  closed = false;
  onopen: ((e: unknown) => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: ((e: unknown) => void) | null = null;
  listeners: Record<string, (e: unknown) => void> = {};
  addEventListener(type: string, listener: (e: unknown) => void) {
    this.listeners[type] = listener;
  }
  close() {
    this.closed = true;
    this.readyState = 2;
  }
  open() {
    this.readyState = 1;
    this.onopen?.({});
  }
  fail(readyState: number) {
    this.readyState = readyState;
    this.onerror?.({});
  }
}

function setup() {
  const sources: FakeSource[] = [];
  const onEvent = vi.fn();
  const onResync = vi.fn();
  const close = openStream({
    url: "/api/stream",
    create: () => {
      const source = new FakeSource();
      sources.push(source);
      return source;
    },
    onEvent,
    onResync,
    minDelayMs: 100,
    maxDelayMs: 400,
  });
  return { sources, onEvent, onResync, close };
}

describe("openStream", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("passes data events on and reloads on resync", () => {
    const { sources, onEvent, onResync } = setup();
    sources[0]!.onmessage!({ data: '{"type":"message.created","conversation_id":"c1"}' });
    sources[0]!.onmessage!({ data: "not json" });
    sources[0]!.onmessage!({ data: "" });
    expect(onEvent).toHaveBeenCalledTimes(1);
    expect(onEvent).toHaveBeenCalledWith({ type: "message.created", conversation_id: "c1" });
    sources[0]!.listeners.resync!({});
    expect(onResync).toHaveBeenCalledTimes(1);
  });

  it("leaves a dropped connection to the browser, which sends Last-Event-ID", () => {
    const { sources } = setup();
    sources[0]!.open();
    sources[0]!.fail(0);
    vi.advanceTimersByTime(10_000);
    expect(sources).toHaveLength(1);
    expect(sources[0]!.closed).toBe(false);
  });

  it("reconnects with backoff when the source gives up, then reloads", () => {
    const { sources, onResync } = setup();
    sources[0]!.fail(2);
    expect(onResync).toHaveBeenCalledTimes(1);
    vi.advanceTimersByTime(99);
    expect(sources).toHaveLength(1);
    vi.advanceTimersByTime(1);
    expect(sources).toHaveLength(2);
    sources[1]!.fail(2);
    vi.advanceTimersByTime(200);
    sources[2]!.fail(2);
    vi.advanceTimersByTime(400);
    sources[3]!.fail(2);
    vi.advanceTimersByTime(400); // capped
    expect(sources).toHaveLength(5);
    expect(onResync).toHaveBeenCalledTimes(1);
    sources[4]!.open();
    expect(onResync).toHaveBeenCalledTimes(2);
    sources[4]!.fail(2);
    vi.advanceTimersByTime(100); // the delay starts again after a good connection
    expect(sources).toHaveLength(6);
  });

  it("stops for good when closed", () => {
    const { sources, close } = setup();
    sources[0]!.fail(2);
    close();
    vi.advanceTimersByTime(10_000);
    expect(sources).toHaveLength(1);
  });
});
