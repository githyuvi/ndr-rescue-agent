import { useState } from "react";
import { api } from "../shared/api";
import { addDays, formatDuration, formatCostAmount, formatFraction, formatCost, formatPercent, humanise, isoDay } from "../shared/format";
import { CHANNELS, type Figures, type Metrics } from "../shared/types";
import { ErrorNote, Loading } from "../shared/ui";
import { useLoad } from "../shared/useLoad";
import { useOpsEvents } from "./ConsoleApp";
import { Select, useBrands } from "./Conversations";
import { metricsQuery, type MetricsFilter } from "./logic";

const count = (f: Figures, outcome: string) => Number(f.by_outcome[outcome] ?? 0);
const handedOver = (f: Figures) => (f.by_outcome.handed_over ?? {}) as Record<string, number>;

function rows(figures: Figures[]): [string, (f: Figures) => string | number][] {
  const outcomes = [...new Set(figures.flatMap((f) => Object.keys(f.by_outcome)))].filter((o) => o !== "handed_over");
  const reasons = [...new Set(figures.flatMap((f) => Object.keys(handedOver(f))))];
  return [
    ["Open NDRs now, not handled by us", (f) => f.open_ndrs],
    ["Attempted", (f) => f.attempted],
    ["Contacted", (f) => f.contacted],
    ["Replied", (f) => f.replied],
    ["Resolved", (f) => f.resolved],
    ["Rescued", (f) => f.rescued],
    ["Re-attempt success rate", (f) => formatFraction(f.reattempt_success_rate)],
    ...outcomes.map((o): [string, (f: Figures) => number] => [`Outcome: ${humanise(o)}`, (f) => count(f, o)]),
    ...reasons.map((r): [string, (f: Figures) => number] => [`Handed over: ${humanise(r)}`, (f) => handedOver(f)[r] ?? 0]),
    ["First contact, new NDRs (p50)", (f) => formatDuration(f.time_to_first_contact.new_ndrs.p50)],
    ["First contact, new NDRs (p90)", (f) => formatDuration(f.time_to_first_contact.new_ndrs.p90)],
    ["New NDRs contacted within 30 min", (f) => formatPercent(f.time_to_first_contact.new_ndrs.within_30_min_pct)],
    ["First contact, backlog (p50)", (f) => formatDuration(f.time_to_first_contact.backlog.p50)],
    ["Time to resolve (p50)", (f) => formatDuration(f.time_to_resolve.p50)],
    ["Time to resolve (p90)", (f) => formatDuration(f.time_to_resolve.p90)],
    ["From failed attempt to resolved (p50)", (f) => formatDuration(f.time_to_resolve.from_failed_attempt_p50)],
    ["Cost, total", (f) => formatCost(f.cost.total)],
    ["Cost on rescued", (f) => formatCost(f.cost.rescued_cost)],
    ["Cost on not rescued", (f) => formatCost(f.cost.non_rescued_cost)],
    ["Average cost per attempt", (f) => formatCost(f.cost.avg_cost_per_attempt)],
    ["Effective cost per rescue", (f) => formatCost(f.cost.effective_cost_per_rescue)],
    ["Within cost target", (f) => (f.cost.target_met === null ? "—" : f.cost.target_met ? "Yes" : "No")],
  ];
}

export default function MetricsPage() {
  const brands = useBrands();
  const [filter, setFilter] = useState<MetricsFilter>(() => {
    const today = isoDay(new Date());
    return { from: addDays(today, -29), to: today, brand: "", channel: "" };
  });
  const valid = Boolean(filter.from && filter.to && filter.from <= filter.to);
  const path = valid ? metricsQuery(filter) : "";
  const metrics = useLoad(async () => (path ? api.get<Metrics>(path) : undefined), path);
  useOpsEvents((event) => {
    if (event === null) void metrics.reload();
  });
  const set = (change: Partial<MetricsFilter>) => setFilter((f) => ({ ...f, ...change }));

  const m = metrics.data;
  const columns: [string, Figures][] = m
    ? [
        [m.channel ? humanise(m.channel) : "All channels", m],
        ...Object.entries(m.by_channel).map(([name, f]): [string, Figures] => [humanise(name), f]),
      ]
    : [];

  return (
    <section className="page">
      <h1>Metrics</h1>
      <div className="filters card">
        <label>From<input type="date" value={filter.from} onChange={(e) => set({ from: e.target.value })} /></label>
        <label>To (included)<input type="date" value={filter.to} onChange={(e) => set({ to: e.target.value })} /></label>
        <select aria-label="Brand" value={filter.brand} onChange={(e) => set({ brand: e.target.value })}>
          <option value="">Brand: all</option>
          {brands.map((b) => <option key={b}>{b}</option>)}
        </select>
        <Select label="Channel" value={filter.channel} options={CHANNELS} onChange={(v) => set({ channel: v })} />
        <button onClick={metrics.reload} disabled={!valid}>Refresh</button>
      </div>
      {!valid && <p className="error" role="alert">Choose a start date on or before the end date.</p>}
      <ErrorNote error={metrics.error} />
      {valid && !m && !metrics.error && <Loading />}
      {m && (
        <div className="card wide">
          <p className="muted">
            Conversations opened in this window (India time). Open NDRs are counted now, whatever the window.
            {` Costs are in rupees (US dollars × 92), off-peak to peak. Target: at most ${formatCostAmount(m.cost.target_per_rescue)} per rescue.`}
          </p>
          <table className="figures">
            <thead>
              <tr><th scope="col">Metric</th>{columns.map(([name]) => <th scope="col" key={name}>{name}</th>)}</tr>
            </thead>
            <tbody>
              {rows(columns.map(([, f]) => f)).map(([label, value]) => (
                <tr key={label}>
                  <th scope="row">{label}</th>
                  {columns.map(([name, f]) => <td key={name}>{value(f)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
