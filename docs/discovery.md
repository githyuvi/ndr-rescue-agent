# Discovery Note: Dellivery NDR Rescue Agent

**Problem.** About 18% of cash-on-delivery (COD) orders fail first attempt (NDR). Each one that becomes an RTO costs the brand ₹150–200 in freight, and brands are leaving over it. Pilot brands sit at a 31% RTO rate.

## 1. Users

| User | Needs |
|---|---|
| End customer (Hindi, Hinglish, Tamil, English) | Fix the delivery in a few chat messages, in their own language |
| NDR desk (40 people) | See every conversation, take over hard cases |
| Ops Head | One screen: conversations, takeover, rescue counts, cost per rescue |
| TMS Engineering | A client that respects rate limits and never double-books |
| Brands (about 10) | Lower RTO; no unauthorised discounts or refund promises |

## 2. Today's process

The courier marks the attempt failed and the NDR lands in the TMS. The desk calls customers one by one from a spreadsheet and reaches only about 35%, usually after the courier has marked the shipment for return. Outcomes are keyed back by hand, with no consistent per-shipment record.

## 3. Success metrics (4-week pilot)

| Metric | Baseline | Target |
|---|---|---|
| RTO rate on pilot brands | 31% | **< 24%** |
| Re-attempt success | n/a | **> 70%** |
| Median time to resolve | n/a | < 2 hours |
| Time to first contact | n/a | ≤ 30 min |
| Effective cost per rescue | n/a | ≤ $0.111 (SD-49) |

Effective cost per rescue = total agent cost (including failed attempts) ÷ rescued shipments. "Rescued" means a conversation that ended in a successful TMS write-back avoiding RTO: a re-attempt booked, an address updated or a prepaid switch. The delivery outcome is out of scope and not measured; a real deployment could later add a "delivered" metric from courier data (see SD-01 in `STAKEHOLDERS_SIMULATION.md`). LLM costs are in US dollars from the model's published prices, as a range from off-peak to peak (SD-49); web chat messages cost nothing, and voice is not built.

Guardrails (target 0): double-bookings, opt-out violations, PII leaks.

## 4. Scope

**In scope:**
- A TMS client with retries, rate limiting, pagination and idempotent writes.
- A conversation agent for five reason codes in four languages, which confirms before writing.
- Write-back with a per-shipment timeline.
- An ops console with filters, takeover and metrics.
- Safety: PII masking, no promises, STOP.
- A WhatsApp-style web chat as the customer channel, in the same frontend as the ops console (SD-16).
- Stretch goals: eval harness, per-brand config, voice, pincode check, native-script replies.

**Out of scope:**
- Refunds, discounts or any concession.
- Courier-side changes and brand-facing dashboards.
- Payment processing (the TMS sends the link).
- Other languages.
- Production SLAs. The uptime commitment for a live instance is an open question (ARCHITECTURE.md Q12).

## 5. Risks

| Risk | Mitigation |
|---|---|
| Wrong reschedule ("parso", Sundays, +3-day cap) | Resolve dates in code, confirm back, log every write |
| Lost write response causes a double booking | Stable idempotency key; read shipment state before retrying |
| 30-min first contact vs 30 req/min | SLA-aware prioritisation: rank NDRs by time left to the 30-min deadline, spend the request budget on first contacts before follow-ups |
| Language null for about 31% of events | Detect from the first reply |
| Bad or unserved pincodes | Check the pincode endpoint before any address write |
| $0.111 per rescue limits LLM use | Templates for simple turns, few LLM calls, prompt and response caching for repeated prompts and queries, track cost per conversation |
| PII leak or false promise | Mask before prompts and logs; output guardrail |
| "Rescued" counts write-backs, not deliveries | Agreed definition (SD-01); add a "delivered" metric from courier data in a real rollout |

## 6. Open questions

- Unit prices for LLM tokens, messages and voice minutes.
- Hosting and uptime commitment for the live instance.
- First pilot brands, and any per-brand tone or action limits.
