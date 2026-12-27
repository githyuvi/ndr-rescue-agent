// Response shapes, copied from app/api/*.py (the code is the truth).

export type Mode = "agent" | "human";
export const STATES = [
  "NEW", "OPENED", "REMINDED", "COLLECTING", "CONFIRMING", "WRITING", "HANDED_OVER", "STOPPING", "CLOSED",
] as const;
export const OUTCOMES = [
  "rescued_reattempt", "rescued_address", "rescued_prepaid", "rto", "opted_out", "abuse_closed",
  "off_topic_closed", "closed_in_tms", "handed_over",
] as const;
export const REASON_CODES = [
  "CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "ADDRESS_ISSUE", "COD_NOT_READY", "CUSTOMER_REFUSED",
] as const;
export const LANGUAGES = ["en", "hinglish", "hi", "ta"] as const;
export const CHANNELS = ["webchat", "eval"] as const;
export const SLOTS = ["morning", "afternoon", "evening"] as const;
export const TONES = ["neutral", "warm", "formal"] as const;
export const FIXES = ["reattempt", "address", "prepaid"] as const;

export interface UsdRange { low: string | number; high: string | number }

export interface OpsUser { id: number; username: string; role: "desk" | "ops_lead" }

export interface ConversationSummary {
  id: string; ndr_id: string; awb: string; brand: string; channel: string;
  reason_code: string; // as the TMS sent it: any text
  understood_reason: string | null; // a reason code of ours, NOT_FIXABLE or UNKNOWN (SD-58)
  language: string | null; state: string; mode: Mode; assigned_to: number | null; outcome: string | null;
  needs_ops: boolean; needs_ops_reason: string | null; is_new: boolean; deadline_at: string;
  first_contact_at: string | null; last_message_at: string | null;
  cost_usd: UsdRange | null; version: number; updated_at: string;
}

export interface MessageView {
  id: string; direction: "in" | "out"; author: string; text: string | null; language: string | null;
  kind: string; delivery: string; block_reason: string | null; at: string;
}

export interface WriteActionView {
  id: string; action: string; payload: Record<string, unknown>; status: string; reject_code: string | null;
  attempts: number; replayed: boolean; source: string; created_at: string; settled_at: string | null;
}

export interface ConversationDetail extends ConversationSummary {
  customer: { name: string; phone: string; preferred_language: string | null; opted_out: boolean };
  ndr: {
    attempt_no: number; attempted_at: string; courier_remark: string | null; payment_mode: string;
    cod_amount: string | number | null; address: Record<string, unknown>; items: Record<string, unknown>[];
  };
  messages: MessageView[];
  writes: WriteActionView[];
  pending_details: Record<string, unknown>;
  tries: Record<string, number>;
  stop_plan: Record<string, unknown> | null;
}

export interface TimelineEvent {
  id: number; awb: string; type: string; source: string; at: string; details: Record<string, unknown>;
}

export interface Page<T> { items: T[]; next_cursor: string | null }
export interface Alert { kind: string; since: string; detail: Record<string, unknown> }

export interface Figures {
  attempted: number; contacted: number; replied: number; resolved: number; rescued: number;
  reattempt_success_rate: number | null; // a fraction, 0 to 1
  by_outcome: Record<string, number | Record<string, number>>;
  time_to_first_contact: {
    new_ndrs: { p50: number | null; p90: number | null; within_30_min_pct: number | null }; // 0 to 100
    backlog: { p50: number | null };
  };
  time_to_resolve: { p50: number | null; p90: number | null; from_failed_attempt_p50: number | null };
  cost: {
    currency: string; total: UsdRange | null; rescued_cost: UsdRange | null;
    non_rescued_cost: UsdRange | null; avg_cost_per_attempt: UsdRange | null;
    effective_cost_per_rescue: UsdRange | null; target_per_rescue: number; target_met: boolean | null;
  };
  open_ndrs: number; // open in the TMS and not handled by us, now: not limited to the window (SD-55)
}

export interface Metrics extends Figures {
  window: { from: string; to: string };
  brand: string | null;
  channel: string | null;
  by_channel: Record<string, Figures>;
}

export interface BrandConfig {
  brand: string; tone: string; languages: string[]; allowed_actions: string[]; ops_contact: string;
  updated_at: string; updated_by: string | null;
}

export interface ChatThread {
  id: string; brand: string; item: string; open: boolean; mode: Mode; last_text: string | null;
  last_at: string | null; unread: number;
}
export interface ChatMessage { id: string; mine: boolean; from_desk: boolean; text: string; at: string }
