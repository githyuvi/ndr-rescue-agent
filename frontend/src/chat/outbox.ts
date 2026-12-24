// The customer's messages that are on their way. A retry reuses the client_message_id, so the
// server stores the message once even if the first attempt reached it.

export interface Pending {
  clientMessageId: string;
  text: string;
  status: "sending" | "sent" | "failed";
  messageId?: string;
  error?: unknown;
}

export type Send = (thread: string, body: { client_message_id: string; text: string }) => Promise<{ message_id: string }>;

export function newMessageId(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6]! & 0x0f) | 0x40;
  bytes[8] = (bytes[8]! & 0x3f) | 0x80;
  const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

const EMPTY: readonly Pending[] = [];

export class Outbox {
  private threads = new Map<string, readonly Pending[]>();
  private listeners = new Set<() => void>();

  constructor(
    private readonly send: Send,
    private readonly makeId: () => string = newMessageId,
  ) {}

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  items = (thread: string): readonly Pending[] => this.threads.get(thread) ?? EMPTY;

  isSending = (thread: string) => this.items(thread).some((p) => p.status === "sending");

  /** False when the text is blank or a send is already in flight in this thread. */
  submit(thread: string, text: string): boolean {
    const trimmed = text.trim();
    if (!trimmed || this.isSending(thread)) return false;
    const item: Pending = { clientMessageId: this.makeId(), text: trimmed, status: "sending" };
    this.set(thread, [...this.items(thread), item]);
    void this.deliver(thread, item);
    return true;
  }

  retry(thread: string, clientMessageId: string): void {
    const item = this.items(thread).find((p) => p.clientMessageId === clientMessageId);
    if (!item || item.status !== "failed" || this.isSending(thread)) return;
    this.update(thread, clientMessageId, { status: "sending", error: undefined });
    void this.deliver(thread, item);
  }

  discard(thread: string, clientMessageId: string): void {
    this.set(thread, this.items(thread).filter((p) => p.clientMessageId !== clientMessageId));
  }

  /** Forget the messages that the server now lists. */
  settle(thread: string, messageIds: ReadonlySet<string>): void {
    const rest = this.items(thread).filter((p) => !(p.messageId && messageIds.has(p.messageId)));
    if (rest.length !== this.items(thread).length) this.set(thread, rest);
  }

  clear(): void {
    this.threads.clear();
    this.listeners.forEach((l) => l());
  }

  private async deliver(thread: string, item: Pending): Promise<void> {
    try {
      const { message_id } = await this.send(thread, { client_message_id: item.clientMessageId, text: item.text });
      this.update(thread, item.clientMessageId, { status: "sent", messageId: message_id });
    } catch (error) {
      this.update(thread, item.clientMessageId, { status: "failed", error });
    }
  }

  private update(thread: string, id: string, change: Partial<Pending>) {
    this.set(thread, this.items(thread).map((p) => (p.clientMessageId === id ? { ...p, ...change } : p)));
  }

  private set(thread: string, items: readonly Pending[]) {
    this.threads.set(thread, items);
    this.listeners.forEach((l) => l());
  }
}
