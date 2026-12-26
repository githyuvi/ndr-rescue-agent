import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link, Outlet, useLocation, useParams, useSearchParams } from "react-router";
import { api } from "../shared/api";
import { addDays, formatDateTime, formatFraction, humanise, isoDay } from "../shared/format";
import {
  CHANNELS, LANGUAGES, OUTCOMES, REASON_CODES, STATES,
  type Alert, type BrandConfig, type ConversationSummary, type Metrics, type Page,
} from "../shared/types";
import { ErrorNote, Loading, Reason } from "../shared/ui";
import { useLoad } from "../shared/useLoad";
import { useMe, useOpsEvents } from "./ConsoleApp";
import { conversationQuery, FILTER_NAMES, metricsQuery } from "./logic";

export function Select({ label, value, options, onChange }: {
  label: string; value: string; options: readonly string[]; onChange: (value: string) => void;
}) {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      <option value="">{label}: all</option>
      {options.map((o) => <option key={o} value={o}>{humanise(o)}</option>)}
    </select>
  );
}

export const useBrands = () => {
  const brands = useLoad(() => api.get<BrandConfig[]>("/api/brands"), "brands");
  return (brands.data ?? []).map((b) => b.brand).filter((b) => b !== "_default");
};

/** Loads the first ``pages`` pages again, so that a live update keeps what was expanded. */
async function loadPages(path: string, pages: number) {
  const items: ConversationSummary[] = [];
  let cursor: string | null = null;
  for (let i = 0; i < pages; i++) {
    const url: string = cursor ? `${path}${path.includes("?") ? "&" : "?"}cursor=${cursor}` : path;
    const page: Page<ConversationSummary> = await api.get(url);
    items.push(...page.items);
    cursor = page.next_cursor;
    if (!cursor) break;
  }
  return { items, more: cursor !== null };
}

export default function Conversations() {
  const me = useMe();
  const { id } = useParams();
  const { search } = useLocation();
  const [params, setParams] = useSearchParams();
  const brands = useBrands();
  const path = conversationQuery(params);
  const [shown, setShown] = useState({ path, pages: 1 });
  const pages = shown.path === path ? shown.pages : 1;

  const list = useLoad(() => loadPages(path, pages), `${path}#${pages}`);
  const today = isoDay(new Date());
  const metrics = useLoad(
    () => api.get<Metrics>(metricsQuery({ from: addDays(today, -29), to: today, brand: "", channel: "" })),
    today,
  );
  const alerts = useLoad(() => api.get<Alert[]>("/api/alerts"), "alerts");

  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);
  useOpsEvents((event) => {
    if (event === null || event.type?.startsWith("alert.")) void alerts.reload();
    // Many events arrive together: reload once.
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      void list.reload();
      void metrics.reload();
    }, 300);
  });

  // Keep the old rows while "Load more" fetches the longer list.
  const previous = useRef<{ path: string; data: typeof list.data }>({ path, data: undefined });
  if (list.data) previous.current = { path, data: list.data };
  const data = list.data ?? (previous.current.path === path ? previous.current.data : undefined);

  function filter(changes: Record<string, string>) {
    const next = new URLSearchParams(params);
    for (const [name, value] of Object.entries(changes)) {
      if (value) next.set(name, value);
      else next.delete(name);
    }
    setParams(next, { replace: true });
  }
  const value = (name: string) => params.get(name) ?? "";

  const chips: { label: string; set: Record<string, string> }[] = [
    { label: "All", set: {} },
    { label: "Needs ops", set: { needs_ops: "true" } },
    { label: "Human takeover", set: { mode: "human" } },
    { label: "Assigned to me", set: { assigned_to: String(me.id) } },
    { label: "Handed over", set: { state: "HANDED_OVER" } },
    { label: "New NDRs", set: { is_new: "true" } },
  ];
  const quick = ["needs_ops", "mode", "assigned_to", "state", "is_new"];
  const chipOn = (set: Record<string, string>) =>
    quick.every((name) => value(name) === (set[name] ?? ""));
  const pick = (set: Record<string, string>) =>
    filter(Object.fromEntries(quick.map((name) => [name, set[name] ?? ""])));

  function searchSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    filter({ q: String(new FormData(event.currentTarget).get("q") ?? "").trim() });
  }

  const m = metrics.data;
  const cards = [
    { label: "Attempted", value: m?.attempted, note: "conversations started", tone: "" },
    { label: "Replied", value: m?.replied, note: m ? `${m.contacted} contacted` : "", tone: "info" },
    { label: "Resolved", value: m?.resolved, note: "handovers not counted", tone: "warn" },
    { label: "Rescued", value: m?.rescued, note: m ? `${formatFraction(m.reattempt_success_rate)} success rate` : "", tone: "good" },
  ];

  return (
    <div className={id ? "split open" : "split"}>
      <section className="list" aria-label="Conversations">
        <ul className="kpis" aria-label="Last 30 days">
          {cards.map((card) => (
            <li key={card.label} className={`card kpi ${card.tone}`}>
              <span className="muted">{card.label} · 30 days</span>
              <strong>{card.value ?? "—"}</strong>
              <span>{card.note}</span>
            </li>
          ))}
        </ul>
        <ErrorNote error={metrics.error} />
        {alerts.data && alerts.data.length > 0 && (
          <ul className="alerts" aria-label="Active alerts">
            {alerts.data.map((alert) => (
              <li key={alert.kind}>
                <strong>{humanise(alert.kind)}</strong> since {formatDateTime(alert.since)}
              </li>
            ))}
          </ul>
        )}
        <div className="card">
          <h1>Conversations</h1>
          <form className="search" role="search" onSubmit={searchSubmit} key={value("q")}>
            <input name="q" type="search" maxLength={64} defaultValue={value("q")}
              aria-label="Search by exact AWB or NDR ID" placeholder="Search by exact AWB or NDR ID" />
            <button>Search</button>
          </form>
          <div className="chips" role="group" aria-label="Quick filters">
            {chips.map((chip) => (
              <button key={chip.label} className="chip" aria-pressed={chipOn(chip.set)} onClick={() => pick(chip.set)}>
                {chip.label}
              </button>
            ))}
          </div>
          <div className="filters">
            <Select label="State" value={value("state")} options={STATES} onChange={(v) => filter({ state: v })} />
            <Select label="Outcome" value={value("outcome")} options={OUTCOMES} onChange={(v) => filter({ outcome: v })} />
            <Select label="Reason" value={value("reason_code")} options={REASON_CODES} onChange={(v) => filter({ reason_code: v })} />
            <select aria-label="Brand" value={value("brand")} onChange={(e) => filter({ brand: e.target.value })}>
              <option value="">Brand: all</option>
              {brands.map((b) => <option key={b}>{b}</option>)}
            </select>
            <Select label="Language" value={value("language")} options={LANGUAGES} onChange={(v) => filter({ language: v })} />
            <Select label="Channel" value={value("channel")} options={CHANNELS} onChange={(v) => filter({ channel: v })} />
            {FILTER_NAMES.some((n) => params.has(n)) && (
              <button className="link" onClick={() => setParams({}, { replace: true })}>Clear filters</button>
            )}
          </div>
          <ErrorNote error={list.error} />
          {!data && !list.error && <Loading />}
          {data && data.items.length === 0 && <p className="muted pad">No conversations match.</p>}
          {data && data.items.length > 0 && (
            <table>
              <thead>
                <tr>
                  <th scope="col">AWB</th><th scope="col">Brand</th><th scope="col">Reason</th>
                  <th scope="col">State</th><th scope="col">Mode</th><th scope="col">Outcome</th>
                  <th scope="col">Updated</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((c) => (
                  <tr key={c.id} className={c.id === id ? "selected" : ""}>
                    <td data-label="AWB">
                      <Link to={{ pathname: `/console/conversations/${c.id}`, search }}
                        aria-current={c.id === id ? "true" : undefined}>{c.awb}</Link>
                    </td>
                    <td data-label="Brand">{c.brand}<small>{c.channel}</small></td>
                    <td data-label="Reason">
                      <Reason code={c.reason_code} understood={c.understood_reason} />
                      <small>{c.language ?? ""}</small>
                    </td>
                    <td data-label="State">
                      <span className={`pill s-${c.state}`}>{humanise(c.state)}</span>
                      {c.needs_ops && <span className="pill alert">Needs ops</span>}
                    </td>
                    <td data-label="Mode">{c.mode === "human" ? (c.assigned_to === me.id ? "You" : `User #${c.assigned_to}`) : "Agent"}</td>
                    <td data-label="Outcome">{c.outcome ? humanise(c.outcome) : "—"}</td>
                    <td data-label="Updated">{formatDateTime(c.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {data?.more && <button onClick={() => setShown({ path, pages: pages + 1 })}>Load more</button>}
        </div>
      </section>
      <Outlet />
    </div>
  );
}
