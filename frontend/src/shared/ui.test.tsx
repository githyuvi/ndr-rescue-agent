import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { Pairs, Reason } from "./ui";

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
