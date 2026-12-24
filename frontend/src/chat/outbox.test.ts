import { describe, expect, it, vi } from "vitest";
import { newMessageId, Outbox, type Send } from "./outbox";

const flush = () => new Promise((resolve) => setTimeout(resolve, 0));

describe("Outbox", () => {
  it("retries a failed send with the same client_message_id", async () => {
    const send = vi.fn<Send>().mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce({ message_id: "m1" });
    let n = 0;
    const outbox = new Outbox(send, () => `id-${++n}`);
    expect(outbox.submit("t", "  parso subah  ")).toBe(true);
    await flush();
    expect(outbox.items("t")[0]).toMatchObject({ status: "failed", clientMessageId: "id-1" });
    outbox.retry("t", "id-1");
    await flush();
    expect(send.mock.calls.map((c) => c[1])).toEqual([
      { client_message_id: "id-1", text: "parso subah" },
      { client_message_id: "id-1", text: "parso subah" },
    ]);
    expect(outbox.items("t")[0]).toMatchObject({ status: "sent", messageId: "m1" });
    outbox.settle("t", new Set(["m1"]));
    expect(outbox.items("t")).toEqual([]);
  });

  it("sends nothing else while a send is in flight", async () => {
    let resolve!: (v: { message_id: string }) => void;
    const send = vi.fn<Send>(() => new Promise((r) => (resolve = r)));
    const outbox = new Outbox(send);
    expect(outbox.submit("t", "one")).toBe(true);
    expect(outbox.submit("t", "two")).toBe(false);
    expect(outbox.isSending("t")).toBe(true);
    outbox.retry("t", outbox.items("t")[0]!.clientMessageId);
    expect(send).toHaveBeenCalledTimes(1);
    resolve({ message_id: "m" });
    await flush();
    expect(outbox.submit("t", "two")).toBe(true);
  });

  it("ignores blank text, and can discard", async () => {
    const outbox = new Outbox(vi.fn<Send>().mockRejectedValue(new Error("x")));
    expect(outbox.submit("t", "   ")).toBe(false);
    outbox.submit("t", "hi");
    await flush();
    outbox.discard("t", outbox.items("t")[0]!.clientMessageId);
    expect(outbox.items("t")).toEqual([]);
  });

  it("makes UUIDs, also without randomUUID (insecure context)", () => {
    const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
    expect(newMessageId()).toMatch(uuid);
    const original = crypto.randomUUID;
    Object.defineProperty(crypto, "randomUUID", { value: undefined, configurable: true });
    try {
      expect(newMessageId()).toMatch(uuid);
    } finally {
      Object.defineProperty(crypto, "randomUUID", { value: original, configurable: true });
    }
  });
});
