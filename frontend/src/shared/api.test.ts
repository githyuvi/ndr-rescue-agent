import { describe, expect, it, vi } from "vitest";
import { ApiError, createApi, fetchAllPages, takeover } from "./api";

const reply = (status: number, body?: unknown) =>
  new Response(body === undefined ? null : JSON.stringify(body), { status });
const envelope = (code: string, fields?: object) => ({ error: { code, message: "msg " + code, fields } });

describe("api client", () => {
  it("raises the error envelope", async () => {
    const api = createApi(async () => reply(422, envelope("GUARDRAIL_BLOCKED", { term: "off" })), vi.fn());
    await expect(api.post("/api/conversations/1/messages", { text: "x" })).rejects.toMatchObject({
      status: 422, code: "GUARDRAIL_BLOCKED", message: "msg GUARDRAIL_BLOCKED", fields: { term: "off" },
    });
  });

  it.each([
    ["/api/chat/threads", "chat"],
    ["/api/conversations", "console"],
  ])("redirects a 401 on %s to the %s login", async (path, area) => {
    const onUnauthorized = vi.fn();
    const api = createApi(async () => reply(401, envelope("UNAUTHENTICATED")), onUnauthorized);
    await expect(api.get(path)).rejects.toBeInstanceOf(ApiError);
    expect(onUnauthorized).toHaveBeenCalledWith(area);
  });

  it("does not redirect a failed login", async () => {
    const onUnauthorized = vi.fn();
    const api = createApi(async () => reply(401, envelope("BAD_CREDENTIALS")), onUnauthorized);
    await expect(api.post("/api/auth/login", {})).rejects.toMatchObject({ code: "BAD_CREDENTIALS" });
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("copes with empty bodies, other error bodies and network failures", async () => {
    await expect(createApi(async () => reply(204), vi.fn()).post("/api/x")).resolves.toBeUndefined();
    await expect(createApi(async () => new Response("oops", { status: 502 }), vi.fn()).get("/api/x"))
      .rejects.toMatchObject({ code: "HTTP_502" });
    await expect(createApi(async () => { throw new TypeError("down"); }, vi.fn()).get("/api/x"))
      .rejects.toMatchObject({ code: "NETWORK" });
  });

  it("sends If-Match on takeover and reports a version conflict", async () => {
    const fetcher = vi.fn(async (_path: string, _init: RequestInit) => reply(409, envelope("VERSION_CONFLICT", { version: 4 })));
    const api = createApi(fetcher, vi.fn());
    await expect(takeover(api, "c1", 3)).rejects.toMatchObject({ code: "VERSION_CONFLICT", fields: { version: 4 } });
    expect(fetcher.mock.calls[0]![0]).toBe("/api/conversations/c1/takeover");
    expect((fetcher.mock.calls[0]![1].headers as Record<string, string>)["If-Match"]).toBe('"3"');
  });

  it("follows cursors to the last page", async () => {
    const get = vi.fn()
      .mockResolvedValueOnce({ items: [1], next_cursor: "a b" })
      .mockResolvedValueOnce({ items: [2], next_cursor: null });
    await expect(fetchAllPages(get, "/api/t?limit=200", "cursor")).resolves.toEqual([1, 2]);
    expect(get.mock.calls[1]![0]).toBe("/api/t?limit=200&cursor=a%20b");
  });
});
