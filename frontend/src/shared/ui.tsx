import { ApiError } from "./api";
import { formatDateTime, formatValue, humanise, reasonName, reasonReading, shorten } from "./format";
import type { Alert } from "./types";

export function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    const fields = Object.entries(error.fields)
      .map(([name, value]) => `${name}: ${value}`)
      .join(", ");
    return `${error.message} (${error.code}${fields ? "; " + fields : ""})`;
  }
  return "Something went wrong.";
}

export function ErrorNote({ error }: { error: unknown }) {
  return (
    <div role="alert">
      {error ? <p className="error">{errorText(error)}</p> : null}
    </div>
  );
}

export function Loading() {
  return <p className="muted pad">Loading…</p>;
}

/** The code can be any text of any length: ``bdi`` keeps right-to-left text from reordering what follows. */
export function Reason({ code, understood }: { code: string; understood: string | null }) {
  const reading = reasonReading(understood);
  return (
    <span className="any">
      <bdi title={code}>{shorten(reasonName(code), 60)}</bdi>{reading && `, ${reading}`}
    </span>
  );
}

/** Feed records we could not use have no conversation, so their alert says how many and which (SD-65). */
export function AlertLine({ alert }: { alert: Alert }) {
  const { count, ndr_ids: ids } = alert.detail;
  const listed = alert.kind === "feed_items_parked" && Array.isArray(ids) ? ids : null;
  const more = listed ? Number(count) - listed.length : 0;
  return (
    <>
      <strong>{humanise(alert.kind)}</strong> since {formatDateTime(alert.since)}
      {listed && (
        <span className="any">
          : {formatValue(count)} not contacted, the TMS record cannot be used
          {listed.length > 0 && `. NDR IDs: ${listed.join(", ")}`}
          {more > 0 && (listed.length > 0 ? ` and ${more} more` : ", without a readable NDR ID")}
        </span>
      )}
    </>
  );
}

export function Pairs({ values }: { values: Record<string, unknown> }) {
  const entries = Object.entries(values).filter(([, v]) => v !== null && v !== undefined && v !== "");
  if (!entries.length) return <p className="muted">None.</p>;
  return (
    <dl className="pairs">
      {entries.map(([name, value]) => (
        <div key={name}>
          <dt>{humanise(name)}</dt>
          <dd>{formatValue(value)}</dd>
        </div>
      ))}
    </dl>
  );
}
