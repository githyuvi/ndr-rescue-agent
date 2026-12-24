import type { UsdRange } from "./types";

const zone = "Asia/Kolkata";
const timeFormat = new Intl.DateTimeFormat("en-IN", { hour: "numeric", minute: "2-digit", timeZone: zone });
const dayFormat = new Intl.DateTimeFormat("en-IN", { day: "numeric", month: "short", year: "numeric", timeZone: zone });
const isoDayFormat = new Intl.DateTimeFormat("en-CA", { year: "numeric", month: "2-digit", day: "2-digit", timeZone: zone });

export const formatTime = (iso: string) => timeFormat.format(new Date(iso));
export const formatDay = (iso: string) => dayFormat.format(new Date(iso));
export const formatDateTime = (iso: string | null) => (iso ? `${formatDay(iso)}, ${formatTime(iso)}` : "—");
/** YYYY-MM-DD in India time. */
export const isoDay = (date: Date) => isoDayFormat.format(date);

export function addDays(day: string, days: number): string {
  const date = new Date(day + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

export function formatDuration(seconds: number | null): string {
  if (seconds === null) return "—";
  const total = Math.round(seconds);
  if (total < 60) return `${total}s`;
  if (total < 3600) return `${Math.floor(total / 60)}m ${total % 60}s`;
  if (total < 86400) return `${Math.floor(total / 3600)}h ${Math.floor((total % 3600) / 60)}m`;
  return `${Math.floor(total / 86400)}d ${Math.floor((total % 86400) / 3600)}h`;
}

/** Order money, such as a COD amount. Our own costs are in USD: see formatUsd. */
export const formatRupees = (value: string | number | null) =>
  value === null ? "—" : `₹${Number(value).toFixed(2)}`;

const dollars = (value: string | number) => {
  const n = Number(value);
  return `$${n.toFixed(n > 0 && n < 1 ? 6 : 2)}`; // one model call costs a fraction of a cent
};

/** A cost from its lower to its upper limit. */
export function formatUsd(range: UsdRange | null): string {
  if (range === null) return "—";
  const low = dollars(range.low), high = dollars(range.high);
  return low === high ? low : `${low} – ${high}`;
}

/** reattempt_success_rate is a fraction. */
export const formatFraction = (value: number | null) => (value === null ? "—" : `${(value * 100).toFixed(1)}%`);
export const formatPercent = (value: number | null) => (value === null ? "—" : `${value.toFixed(1)}%`);

/** ``CUSTOMER_REFUSED`` or ``rescued_address`` as words. */
export function humanise(value: string): string {
  const words = value.replace(/[_.]+/g, " ").toLowerCase();
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}
