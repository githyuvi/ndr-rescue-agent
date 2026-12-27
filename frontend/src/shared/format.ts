import { REASON_CODES, type UsdRange } from "./types";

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

/** The API reports our costs in USD; the screens show rupees at this fixed rate (SD-83). */
export const USD_TO_INR = 92;

/** Order money, such as a COD amount. Our own costs are converted from USD: see formatCost. */
export const formatRupees = (value: string | number | null) =>
  value === null ? "—" : `₹${Number(value).toFixed(2)}`;

const rupees = (usd: string | number) => {
  const n = Number(usd) * USD_TO_INR;
  return `₹${n.toFixed(n > 0 && n < 1 ? 6 : 2)}`; // one model call costs a fraction of a rupee
};

/** A cost in rupees, from its lower to its upper limit. The API sends USD. */
export function formatCost(range: UsdRange | null): string {
  if (range === null) return "—";
  const low = rupees(range.low), high = rupees(range.high);
  return low === high ? low : `${low} – ${high}`;
}

/** A USD amount from the API, such as the cost target, in rupees. */
export const formatCostAmount = (usd: number) => rupees(usd);

/** reattempt_success_rate is a fraction. */
export const formatFraction = (value: number | null) => (value === null ? "—" : `${(value * 100).toFixed(1)}%`);
export const formatPercent = (value: number | null) => (value === null ? "—" : `${value.toFixed(1)}%`);

/** ``CUSTOMER_REFUSED`` or ``rescued_address`` as words. Text without any words comes back as it is. */
export function humanise(value: string): string {
  const words = value.replace(/[\s_.]+/g, " ").trim().toLowerCase();
  return words ? words.charAt(0).toUpperCase() + words.slice(1) : value;
}

export function shorten(value: string, limit: number): string {
  const chars = [...value]; // not value.slice: that can cut an emoji in half
  return chars.length <= limit ? value : `${chars.slice(0, limit - 1).join("")}…`;
}

/** A reason code of ours as words. Any other text stays exactly as the TMS sent it (SD-58). */
export function reasonName(code: string): string {
  if ((REASON_CODES as readonly string[]).includes(code)) return humanise(code);
  return code.trim() ? code : "(no code)";
}

/** What the agent made of a reason code that is not one of ours. Empty when it did not have to. */
export function reasonReading(understood: string | null): string {
  if (understood === null) return "";
  if (understood === "UNKNOWN") return "not understood";
  if (understood === "NOT_FIXABLE") return "customer can't fix it";
  return `read as ${humanise(understood).toLowerCase()}`;
}

export function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}
