import { addDays } from "../shared/format";
import type { Mode, OpsUser } from "../shared/types";

/** What the server will allow (app/api/console.py, turn_service.desk_action). It still decides. */
export function permissions(conversation: { mode: Mode; assigned_to: number | null }, me: OpsUser) {
  const mine = conversation.assigned_to === me.id;
  const held = conversation.mode === "human";
  const lead = me.role === "ops_lead";
  return {
    canTakeover: !held,
    canHandback: held && (mine || lead),
    canReply: held && mine,
    canAct: lead || mine,
  };
}

export type DeskAction = "reattempt" | "address" | "prepaid" | "rto" | "opt_out";

export function actionPayload(action: DeskAction, form: Record<string, string>): Record<string, string> {
  const value = (name: string) => (form[name] ?? "").trim();
  switch (action) {
    case "reattempt":
      return { date: value("date"), slot: value("slot") };
    case "address": {
      const payload: Record<string, string> = {
        line1: value("line1"), landmark: value("landmark"), pincode: value("pincode"),
      };
      if (value("city")) payload.city = value("city");
      return payload;
    }
    case "rto":
      return value("reason") ? { reason: value("reason") } : {};
    default:
      return {};
  }
}

export const FILTER_NAMES = [
  "q", "state", "outcome", "reason_code", "brand", "language", "mode", "needs_ops", "is_new",
  "assigned_to", "channel",
] as const;

export function conversationQuery(params: URLSearchParams): string {
  const query = new URLSearchParams();
  for (const name of FILTER_NAMES) {
    const value = params.get(name)?.trim();
    if (value) query.set(name, value);
  }
  const text = query.toString();
  return "/api/conversations" + (text ? `?${text}` : "");
}

export interface MetricsFilter { from: string; to: string; brand: string; channel: string }

/** ``to`` is the last day to include; the API's window ends before its ``to``. */
export function metricsQuery(filter: MetricsFilter): string {
  const query = new URLSearchParams({ from: filter.from, to: addDays(filter.to, 1) });
  if (filter.brand) query.set("brand", filter.brand);
  if (filter.channel) query.set("channel", filter.channel);
  return `/api/metrics?${query}`;
}
