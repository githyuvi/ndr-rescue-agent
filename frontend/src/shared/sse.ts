// The browser's EventSource reconnects by itself (sending Last-Event-ID) after a dropped connection.
// It gives up for good when the server answers with an error status; then we open a new one here.

export interface EventSourceLike {
  readyState: number;
  onopen: ((event: unknown) => void) | null;
  onmessage: ((event: { data: string }) => void) | null;
  onerror: ((event: unknown) => void) | null;
  addEventListener(type: string, listener: (event: unknown) => void): void;
  close(): void;
}

const CLOSED = 2;

export interface StreamOptions {
  url: string;
  create: (url: string) => EventSourceLike;
  onEvent: (data: Record<string, unknown>) => void;
  /** Events may have been missed: reload what is on screen. */
  onResync: () => void;
  onStatus?: (connected: boolean) => void;
  minDelayMs?: number;
  maxDelayMs?: number;
}

export function openStream(options: StreamOptions): () => void {
  const { url, create, onEvent, onResync, onStatus, minDelayMs = 1000, maxDelayMs = 30000 } = options;
  let source: EventSourceLike;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let delay = minDelayMs;
  let stopped = false;

  function connect() {
    source = create(url);
    source.onopen = () => {
      delay = minDelayMs;
      onStatus?.(true);
      // Also on the first open: something may have changed since the screen loaded.
      onResync();
    };
    source.onmessage = (event) => {
      if (!event.data) return;
      let data: Record<string, unknown>;
      try {
        data = JSON.parse(event.data);
      } catch {
        return;
      }
      onEvent(data);
    };
    source.addEventListener("resync", () => onResync());
    source.onerror = () => {
      onStatus?.(false);
      if (stopped || source.readyState !== CLOSED) return;
      source.close();
      // The first failure also reloads, so that an expired session is noticed and redirects.
      if (delay === minDelayMs) onResync();
      clearTimeout(timer);
      timer = setTimeout(connect, delay);
      delay = Math.min(delay * 2, maxDelayMs);
    };
  }

  connect();
  return () => {
    stopped = true;
    clearTimeout(timer);
    source.close();
  };
}

export const browserSource = (url: string): EventSourceLike => new EventSource(url) as unknown as EventSourceLike;
