import { describe, expect, it, vi } from "vitest";
import { actionPayload, conversationQuery, metricsQuery, permissions } from "../console/logic";
import { coalesce } from "./coalesce";
import { addDays, formatDuration, formatFraction, formatRupees, formatUsd, humanise, isoDay } from "./format";

const desk = { id: 1, username: "d", role: "desk" as const };
const lead = { id: 2, username: "l", role: "ops_lead" as const };

describe("permissions", () => {
  it("follows the server's rules", () => {
    const agent = { mode: "agent" as const, assigned_to: null };
    const mine = { mode: "human" as const, assigned_to: 1 };
    const theirs = { mode: "human" as const, assigned_to: 9 };
    expect(permissions(agent, desk)).toEqual({ canTakeover: true, canHandback: false, canReply: false, canAct: false });
    expect(permissions(mine, desk)).toEqual({ canTakeover: false, canHandback: true, canReply: true, canAct: true });
    expect(permissions(theirs, desk)).toEqual({ canTakeover: false, canHandback: false, canReply: false, canAct: false });
    expect(permissions(theirs, lead)).toEqual({ canTakeover: false, canHandback: true, canReply: false, canAct: true });
  });
});

describe("queries and payloads", () => {
  it("builds the desk action payloads", () => {
    expect(actionPayload("reattempt", { date: "2026-12-26", slot: "morning" })).toEqual({ date: "2026-12-26", slot: "morning" });
    expect(actionPayload("address", { line1: " 4 A ", landmark: "temple", city: " ", pincode: "560001" }))
      .toEqual({ line1: "4 A", landmark: "temple", pincode: "560001" });
    expect(actionPayload("prepaid", {})).toEqual({});
    expect(actionPayload("rto", {})).toEqual({});
  });

  it("keeps only known, non-empty filters", () => {
    expect(conversationQuery(new URLSearchParams("needs_ops=true&q=%20AB1%20&state=&zzz=1")))
      .toBe("/api/conversations?q=AB1&needs_ops=true");
    expect(conversationQuery(new URLSearchParams())).toBe("/api/conversations");
  });

  it("includes the last day of the metrics window", () => {
    expect(metricsQuery({ from: "2026-12-01", to: "2026-12-31", brand: "boAt", channel: "" }))
      .toBe("/api/metrics?from=2026-12-01&to=2027-01-01&brand=boAt");
  });
});

describe("format", () => {
  it("formats values", () => {
    expect(formatDuration(null)).toBe("—");
    expect(formatDuration(59)).toBe("59s");
    expect(formatDuration(3700)).toBe("1h 1m");
    expect(formatDuration(90000)).toBe("1d 1h");
    expect(formatFraction(0.256)).toBe("25.6%");
    expect(formatRupees("1.5")).toBe("₹1.50");
    expect(formatUsd(null)).toBe("—");
    expect(formatUsd({ low: "0.00007620", high: "0.00015240" })).toBe("$0.000076 – $0.000152");
    expect(formatUsd({ low: 2, high: 2 })).toBe("$2.00");
    expect(humanise("CUSTOMER_REFUSED")).toBe("Customer refused");
    expect(addDays("2026-03-01", -1)).toBe("2026-02-28");
    expect(isoDay(new Date("2026-12-24T20:00:00Z"))).toBe("2026-12-25"); // India time
  });
});

describe("coalesce", () => {
  it("runs once more for any number of calls made while running", async () => {
    const releases: (() => void)[] = [];
    const task = vi.fn(() => new Promise<void>((r) => releases.push(r)));
    const run = coalesce(task);
    const done = run();
    void run();
    void run();
    expect(task).toHaveBeenCalledTimes(1);
    releases[0]!();
    await vi.waitFor(() => expect(task).toHaveBeenCalledTimes(2));
    releases[1]!();
    await done;
    expect(task).toHaveBeenCalledTimes(2);
  });
});
