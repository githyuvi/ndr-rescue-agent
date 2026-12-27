import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { AlertLine, Pairs, Reason } from "./ui";

const text = (html: string) => html.replace(/<[^>]*>/g, "");

describe("Reason", () => {
  it("puts the agent's reading next to the raw code", () => {
    const shown = (code: string, understood: string | null) =>
      text(renderToStaticMarkup(<Reason code={code} understood={understood} />)).replace("&#x27;", "'");
    expect(shown("COD_NOT_READY", null)).toBe("Cod not ready");
    expect(shown("gibberish", "CUSTOMER_NOT_REACHABLE")).toBe("gibberish, read as customer not reachable");
    expect(shown("xx", "UNKNOWN")).toBe("xx, not understood");
    expect(shown("PARCEL_LOST", "NOT_FIXABLE")).toBe("PARCEL_LOST, customer can't fix it");
  });

  it("escapes the code and keeps the reading in sight when the code is very long", () => {
    const html = renderToStaticMarkup(<Reason code={"<img src=x onerror=alert(1)>\"".repeat(200)} understood="UNKNOWN" />);
    expect(html).not.toContain("<img");
    expect(text(html).length).toBeLessThan(400);
    expect(html).toContain("…</bdi>, not understood");
  });

  it("shows both raw values in full in the details", () => {
    const remark = "<b>Phone off</b> " + "x".repeat(3000);
    const html = renderToStaticMarkup(<Pairs values={{ reason_code: "<i>", courier_remark: remark }} />);
    expect(html).toContain("<dt>Courier remark</dt>");
    expect(html).toContain("&lt;i&gt;");
    expect(html).toContain("&lt;b&gt;Phone off&lt;/b&gt; " + "x".repeat(3000));
  });
});

describe("AlertLine", () => {
  const shown = (kind: string, detail: Record<string, unknown>) =>
    text(renderToStaticMarkup(<AlertLine alert={{ kind, since: "2026-12-27T05:00:00Z", detail }} />));

  it("says how many feed records could not be used, and which", () => {
    const some = shown("feed_items_parked", { count: 3, ndr_ids: ["NDR1", "NDR2"] });
    expect(some).toContain("Feed items parked since");
    expect(some).toContain("3 not contacted, the TMS record cannot be used. NDR IDs: NDR1, NDR2 and 1 more");
    expect(shown("feed_items_parked", { count: 1, ndr_ids: ["NDR1"] })).toMatch(/NDR IDs: NDR1$/);
    expect(shown("feed_items_parked", { count: 2, ndr_ids: [] })).toMatch(/used, without a readable NDR ID$/);
  });

  it("shows any other alert by name and time only", () => {
    expect(shown("writes_failed", { write_id: "01ABC" })).not.toContain("01ABC");
  });
});
