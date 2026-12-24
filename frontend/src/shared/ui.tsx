import { ApiError } from "./api";
import { formatValue, humanise } from "./format";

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
