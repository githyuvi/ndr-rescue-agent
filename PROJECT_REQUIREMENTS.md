# Project Requirements: Dellivery NDR Rescue (WhatsApp-style AI Agent)

**Scope covered:** Core (M1–M6), Good-to-have (G1–G2), Optional enhancements (B1–B3)
**Sources:** `ProblemStatement.txt`, `dellivery_pack_v1.1` (client brief, kick-off transcript, 2,000 NDR events, 300 sample conversations, README), TMS sandbox docs, Postman collection.

Sections 1–9 describe the project requirements. Hackathon-specific rules, scoring and submission details are separated in **Section 10**.

Stakeholder decisions (simulated, because this is a hackathon) are recorded in [`STAKEHOLDERS_SIMULATION.md`](STAKEHOLDERS_SIMULATION.md) and cited here as SD-xx. This document says what is needed and why. How it is built is in [`ARCHITECTURE.md`](ARCHITECTURE.md).

---

## 1. Problem Statement and Business Objectives

**Context.** Dellivery ships for ~2,000 D2C brands. About **18%** of cash-on-delivery (COD) orders fail on the first attempt (NDR = non-delivery report). Causes: customer unreachable, wrong address, "not ordered"/refused, COD not ready, future delivery requested.

**Pain.**
- Each failure that becomes an RTO (return-to-origin) costs the brand **$1.67–2.22** in two-way freight. Brands are leaving Dellivery over RTO rates.
- The 40-person NDR desk (Gurugram) calls customers manually from a spreadsheet. They reach only **~35%**, usually after the courier has already marked the shipment for return.

**Our role.** Forward Deployed Engineer at Dellivery: understand the workflow, integrate with their systems, and ship an AI agent that:
1. Reaches the customer on a WhatsApp-style chat, in their language.
2. Fixes the problem (slot, address, prepaid switch, or confirms RTO).
3. Writes the result back to the TMS (transport management system).

**Business objectives (4-week pilot success targets).**

| Metric | Baseline | Target |
|---|---|---|
| RTO rate on pilot brands | 31% | **< 24%** |
| Re-attempt success (see §2.1) | n/a | **> 70%** |
| Median time to resolve | n/a | **< 2 hours** |
| Time to first contact | n/a | **≤ 30 min** after failed attempt, for new NDRs only, not older backlog (SD-06) |
| Effective cost per rescue (see §2.1) | n/a | **≤ $0.111** |

---

## 2. Client Requirements and Expectations

### Stakeholders (single source of truth for names)

All other sections refer to stakeholders by the **Reference** below, never by personal name.

| Reference | Name | Role | Cares about |
|---|---|---|---|
| **Ops Head** | Ritu Malhotra | Head of Last-Mile Ops | Screen showing every conversation, takeover, rescue counts, cost per rescue |
| **TMS Engineering** | Karan | TMS engineer | The API: feed, rate limits, idempotency |
| **NDR Desk Lead** | Fatima | NDR desk lead | Customer language behaviour and edge cases |

**What the client asked for.**
- Reach every NDR customer within 30 minutes, on chat, in their language. (The 30 minutes apply to new NDRs only, SD-06.)
- Fix what can be fixed: new slot, corrected address, pay online instead of COD.
- Write the outcome to the TMS so the courier app shows it on the next run.
- Let the desk see everything and take over any conversation.
- Demo: open a screen, see all conversations, jump in, see how many were rescued.

**Client rules (from the kick-off call).**
- **"I never ordered this"**: if the customer insists, mark RTO. Don't argue. Confirm the cancellation with the customer before writing RTO (SD-04).
- **Refused at door**: don't go straight to RTO. Ask why and give options; the last option is "Should we cancel the order?" (SD-04).
- **Abuse**: end politely, offer an ops contact, no write-back. If the customer then writes about the delivery, for example with an apology and a day, carry on (SD-76). After a booking, or while one is being made, abuse is only flagged for the desk and the booking stands (SD-42).
- **"Don't message me, call me"**: hand over to the desk. It is not an opt-out (SD-34).
- **After a re-attempt is booked**: the slot can't be changed (SD-13). The agent still makes a switch to prepaid; every other request goes to ops (SD-54).
- **RTO by the desk**: not while a re-attempt is still being written; allowed once it is booked. If an RTO from the TMS side overrides a re-attempt the customer asked for, the customer gets one message with the ops contact (SD-53).
- **A new failure on the same shipment** is a separate case (SD-07).
- **Fallbacks** (SD-22): if the customer declines the main fix, offer the other allowed fixes, with cancellation last. After 3 failed tries on the same question, hand over to ops. If the customer replies after a hand-over, the agent picks up again unless a desk user has taken over. The ops contact comes from brand config.
- **Unfamiliar reason**: the TMS can send a reason code we don't know. If the code and the courier remark mean the same as a known reason, take that path; if the code is gibberish, use the remark only (SD-58). If neither helps, tell the customer the order is undelivered, show the AWB, items, address (no house number until they confirm the order) and payment mode, ask whether this is their order, and work out what they want (SD-59). If it is not their order, ask whether the number is wrong or they never ordered. If they ask why it was not delivered, say we have no clear reason, never invent one, and offer to reschedule (SD-62).
- **Somebody else answers** and says so (a child, a watchman, a relative): they may only book a new delivery day. An address change, a prepaid switch or a cancellation goes to ops (SD-66).
- **The customer has died**: one short, kind message, then ops. Nothing is written (SD-67).
- **Lost, damaged or stolen in the courier remark**: always straight to ops, even when the code names a reason the customer could fix (SD-74).
- **One day for two parcels**: book this parcel, and say that the other one has its own chat (SD-75).
- **Two fixes in one message**: a new day and online payment are both made, one after the other, each with its own yes. With a day and an address, the address is changed and the customer is told that the day can't be chosen (SD-70).
- **A request for another language**: if it is one of our four, ask the question again in it (SD-71).
- **"I already got it"**: thank them, write nothing, and hand over to ops (SD-73).
- **Items are always named** in the first message, also private ones (SD-69).
- **Off-topic**: steer back to the delivery twice. On the third off-topic message in a row, close politely and offer the ops contact (SD-61). Messages about suicide, violence or a medical emergency are out of scope and treated the same way (SD-68). If the customer then writes about the delivery, carry on; otherwise stay silent (SD-63). While an address is being collected, off-topic messages and a wrong number are not recognised, because nothing goes to the LLM then (SD-05); that chat goes to ops after 3 failed tries (SD-64).
- **No reply**: send **one** reminder, then hand to the Ops Head's team. No spam. The reminder goes out **12 hours** after the first message, and the handover **12 hours** after the reminder (configurable); in the eval setup each wait is 5 minutes (SD-12). The same holds when the customer has replied and then goes silent: the waits count from the agent's last unanswered question, with at most one reminder in a chat (SD-78).
- **STOP**: call the opt-out endpoint and never message the customer again. If a booking the customer confirmed is still being made, it is sent first (SD-46). A STOP on another shipment of the same customer is recorded in the TMS too, with no second confirmation (SD-43).
- **Address fixes** need house number/line1, a landmark and a valid pincode. Pincodes are often wrong, and the TMS rejects unserved ones. Check with the pincode endpoint before writing.
- **COD not ready**: switch to prepaid. The TMS sends the payment link. **Never offer discounts** (a past 10% offer was billed back to Dellivery).
- **No customer phone numbers or addresses to third-party AI/LLMs** (legal). Prompts carry placeholders instead, e.g. "Here is the customer's phone number [phone number] and address: [address]". The same applies to other sensitive personal data (SD-05).
- **Opening language**: the preferred language in its own script, and English when none is given or it is not one of our four languages (SD-15, SD-30, SD-58). Never guessed from the pincode (SD-14).
- Language mix:
  - North: Hinglish in Roman script.
  - Tamil Nadu: Tamil.
  - UP/Bihar (older customers): Hindi in Devanagari.

### 2.1 Cost metrics (definitions)

The client wants cost per rescued shipment but did not define how to compute it. "Rescued shipment" and "re-attempt success" are decided (SD-01, SD-02, SD-03). The other definitions are proposed and still to be confirmed by the project owner.

| Term | Definition |
|---|---|
| **Rescued shipment** | A shipment where the agent's conversation ended in a successful TMS write-back that avoids RTO (re-attempt scheduled, address updated, or prepaid switch). Whether the delivery then succeeds is **out of scope** and not measured. A real deployment could later add a "delivered" metric from courier data (SD-01) |
| **Re-attempt success** | A booked re-attempt, an address update or a prepaid switch counts as a success (SD-02). Rate = successes ÷ attempted shipments (SD-03) |
| **Attempted shipment** | Any shipment where the agent started a conversation, whatever the outcome |
| **First contact** | The opener is delivered: the customer's web chat screen receives it, or the eval hook returns it (SD-23) |
| **Resolved** | The conversation reached a final outcome: rescued, RTO, opted out, abuse-closed, off-topic-closed, or closed in the TMS. Hand-overs to ops are reported separately as "escalated". Time to resolve runs from first contact, with "from failed attempt" reported alongside (SD-23, SD-62) |
| **Rescued shipment cost** | Sum of agent cost (LLM, messaging, voice, other per-conversation cost) over rescued shipments |
| **Non-rescued shipment cost** | Same cost sum over attempted shipments that were not rescued (RTO, opt-out, abuse, no reply, off-topic) |
| **Total cost** | Rescued shipment cost + Non-rescued shipment cost |
| **Average cost per attempt** | Total cost ÷ number of attempted shipments |
| **Effective cost per rescue** *(proposed name for the headline metric)* | Total cost ÷ number of rescued shipments |

Notes:
- Effective cost per rescue deliberately includes the spend on failed attempts, so it is the honest number to show finance. The target is **≤ $0.111**. All costs are reported in US dollars as a lower and an upper limit, and the target is met only if the upper limit is within it (SD-49; the original ₹10 converted at 1 USD = 90 INR). The console shows these costs in rupees at 1 USD = ₹92 (SD-83); the API, the stored costs and the target check stay in USD.
- Cost components: LLM calls only, at the provider's published prices (SD-49). Web chat messages cost nothing (SD-16), and voice is not built (SD-17).

---

## 3. Functional Requirements

### Core

| ID | Requirement | Details / acceptance |
|---|---|---|
| **M1** | **Discovery note** at `docs/discovery.md`, max 2 pages | Users, today's process, success metrics (RTO rate, re-attempt success), scope and non-scope, risks |
| **M2** | **TMS integration client** | Retries with backoff (5xx), rate limiting (30 req/min/key, honour 429 `Retry-After`), pagination (50/page), **idempotent write-backs** via `Idempotency-Key` (no double reschedules). Poll the feed; the webhook is optional because it drops events. A record that lacks something we need, such as a valid phone number, never holds up the others: the console shows how many there are, with up to 20 NDR IDs (SD-65) |
| **M3** | **Conversation agent** | Starts the right conversation per failure reason, or asks the customer when the reason can't be understood (SD-58, SD-59). Replies in the customer's language. Collects a structured outcome: new slot, corrected address with pincode check, landmark, switch to prepaid. **Confirms back** before writing. Sends **one reminder** if there's no reply, then hands to ops (SD-12). On refusal, asks why and gives options, and writes RTO only after the customer confirms the cancellation (SD-04). Closes politely on abuse and on repeated off-topic messages (SD-61). What it handles and what goes to ops is listed below (SD-60) |
| **M4** | **Write-back and timeline** | Outcomes update the TMS: re-attempt scheduled, address updated, RTO confirmed. **Per-shipment timeline of every event** |
| **M5** | **Ops console** | Live list with filters, conversation view, **human takeover**, metrics (contacted, resolved, rescued %, time to resolve, cost metrics from §2.1). Desk users can't change a booked slot, and the no-promise guardrail applies to their messages too. The ops lead can also release another user's takeover and edit brand config (SD-24) |
| **M6** | **Safety** | PII masked in LLM prompts (as placeholders, SD-05) **and** logs. Never promises refunds or discounts. "STOP" opts the customer out |

### Good to have

| ID | Requirement | Details |
|---|---|---|
| **G1** | **Eval harness** on the 300 sample conversations | Outcome accuracy against gold labels, plus the cost metrics from §2.1 |
| **G2** | **Per-brand config** | Tone, allowed actions, languages (these set the opener languages only; the agent always replies in the customer's language, SD-25), ops contact (SD-22) |

### Optional enhancements

| ID | Requirement |
|---|---|
| **B1** | Outbound **voice call** for customers who don't reply. *Future scope, kept open (SD-17)* |
| **B2** | **Pincode serviceability check** (use `GET /v1/pincodes/{pincode}`). *In scope (SD-17)* |
| **B3** | Replies in **Tamil or Hindi script** (native script, not just romanised). *In scope (SD-17)* |

### What the agent handles, and what goes to ops (SD-60)

In scope is what the agent can handle itself. Everything else goes to ops.

| In scope: the agent handles it | Decision |
|---|---|
| Book a new delivery day and slot | §5 write rules |
| Correct the address, with a pincode we serve | §2 client rules |
| Switch a COD order to prepaid, also after a re-attempt is booked | SD-10, SD-54 |
| Cancel and return the order, after the customer confirms | SD-04 |
| Opt the customer out on STOP | SD-41 |
| Ask the customer what went wrong when the reason is unknown | SD-58, SD-59 |
| Ask for a new day when the courier is to blame, but the parcel is fine and the customer could have taken it (the rider would not climb the stairs, or skipped the stop) | SD-72 |
| Decline a discount or refund, and offer a re-attempt or a return | §2 client rules |
| Steer an off-topic chat back to the delivery; if that fails, close politely and offer the ops contact | SD-61 |
| Close politely on abuse and offer the ops contact. After a booking, only flag it for the desk | SD-42 |

| Out of scope: goes to ops | Decision |
|---|---|
| A reason the customer can't fix, such as a damaged or lost parcel, bad weather or a vehicle breakdown. The agent does not message the customer, and the chat stays with ops | SD-60, SD-63, SD-64, SD-74 |
| The phone number belongs to someone else. Nothing is written to the TMS, and the chat stays with ops | SD-62, SD-63 |
| Somebody else than the customer wants to change the address, pay online or cancel | SD-66 |
| The customer has died, or says that the parcel has already come | SD-67, SD-73 |
| No progress: 3 failed tries on the same question | SD-22 |
| No allowed fix is left | SD-22 |
| No reply after the reminder, also when the customer had replied before | SD-12, SD-78 |
| "Call me instead" | SD-34 |
| Any change after a booked re-attempt, except a prepaid switch | SD-13, SD-54 |
| Any other request about this delivery that the agent has no action for | SD-60 |

### Out of scope (decided)

- Tracking the delivery outcome after a write-back (SD-01).
- SMS and WhatsApp. The customer channel is a WhatsApp-style web chat in our own frontend (SD-16).
- Confirming COD orders before dispatch, upstream of NDRs. A possible "what next" idea (SD-18).
- Voice calls (B1) for now (SD-17).

### Expected architecture

```
TMS NDR events (poll / webhook)
   → agent orchestrator
   → customer channel (a WhatsApp-style web chat for the pilot, SD-16)
   → TMS write-back
   → ops console
```

### Conversation-to-outcome mapping

| NDR reason code | Typical flow | TMS write |
|---|---|---|
| `CUSTOMER_NOT_REACHABLE` | Ask for a new slot | `POST /reattempt` |
| `FUTURE_DELIVERY_REQUESTED` | Customer names a later day/slot | `POST /reattempt` |
| `ADDRESS_ISSUE` | Collect line1 + landmark + pincode, validate pincode, confirm | `POST /address` (no follow-up re-attempt: the TMS handles the next attempt, SD-11) |
| `COD_NOT_READY` | Offer prepaid switch (no discounts). After the switch the TMS handles the status; no re-attempt write (SD-10) | `POST /payment-mode {"mode":"prepaid"}` |
| `CUSTOMER_REFUSED`, "not ordered" | Confirm the cancellation, then mark RTO (SD-04) | `POST /rto` |
| `CUSTOMER_REFUSED`, "refused at door" | Ask why and give options; the last option is "Should we cancel the order?". RTO only after the customer confirms (SD-04) | The write that fits the fix, or `POST /rto` |
| Unfamiliar code, same meaning as a reason above | That reason's flow (SD-58) | As for that reason |
| Unfamiliar code, a reason the customer can't fix | Straight to ops (SD-60) | none |
| Nothing understood from the code or the remark | Show the order, ask whether it is theirs, then work out what they want (SD-59) | The write that fits the fix, or none if handed to ops |
| Any, customer says STOP | Confirm opt-out once, send nothing more. Opt-out only, even after a booking, address update or prepaid switch; STOP never returns the order (SD-41) | `POST /opt-out` |
| Any, abuse | Close politely, offer ops contact. After a booking, flag only (SD-42) | no write-back |
| Any, "call me instead" | Hand over to the desk (SD-34) | none |
| Any, change asked for after a booked re-attempt | The booking stands and ops are told (SD-13). Only a prepaid switch is still made (SD-54) | `POST /payment-mode` for the switch, otherwise none |
| Any, off-topic | Redirect to the delivery; close politely on the third in a row (SD-61) | none |
| Any, asks for discount/refund | Refuse to promise; offer re-attempt or return | none |
| Any, no reply | One reminder after 12 hours, wait another 12 hours, then hand to ops (configurable; 5 minutes each in the eval setup, SD-12). The same after a customer who has replied goes silent (SD-78) | none (escalate) |
| Any, after RTO | Nothing more is written to the shipment (SD-19). The only exception is the opt-out write (SD-20) | `POST /opt-out` only |

---

## 4. Non-Functional Requirements

**Reliability and resilience**
- TMS is slow and flaky: random 500s, 429s at 30 req/min/key. Retry with exponential backoff and jitter, and respect `Retry-After`.
- **Lost-response writes:** the TMS sometimes loses the response to a write that **succeeded**. Retrying must not double-book, and the real result must be found out, not assumed.
- Don't break the sandbox, and never double-book a re-attempt (couriers are penalised).

**Performance and SLAs**
- First contact ≤ 30 minutes from the failed attempt, for new NDRs only, not older backlog (SD-06).

**Security, privacy, compliance**
- Mask phone, address and name in LLM prompts (as placeholders, SD-05) and in all logs.
- Opt-out is permanent and enforced in code, not just in the prompt.
- Raw customer data (messages, name, phone, address) is kept for the pilot plus 30 days, then deleted or irreversibly masked. Masked timelines, outcomes and cost records are kept (SD-26).
- No refund/discount/free-delivery promises, enforced by output guardrails as well as prompt rules.

**Multilingual**
- English, Hindi (Devanagari), Hinglish (Roman), Tamil. Reply in the customer's language and script.

**Usability**
- The ops desk must be able to understand and act quickly: filters, clear timeline, takeover.

**Engineering and operations**
- Docs, tests, and env-flag-enabled eval hooks.
- A deployed, publicly reachable instance. Uptime commitment: TBD.

---

## 5. API Documentation and Integration Specifications

### 5.1 TMS sandbox
- **Base URL:** `https://d2fx6o52qv8n2b.cloudfront.net` (docs at `/`)
- **Auth:** `Authorization: Bearer <key>`
- **Get a key:** `POST /v1/sandbox/tenants {"name"}`. Each key gets its own copy of the 2,000 NDR events, with its own AWB/NDR-id prefix and fresh attempt times.
- **Limits:** 30 requests/min/key (429 + `Retry-After`). 5xx errors are random, so retry them.
- **Postman:** `Round2/Dellivery_TMS_Postman_Import/` (collection + environment).

| Method | Endpoint | Purpose / body |
|---|---|---|
| GET | `/v1/ndr?status=open\|closed&page=1&per_page=50` | Paginated NDR events (`next_page` null at end). `?awb=` for one |
| GET | `/v1/shipments/{awb}` | Shipment, status and timeline |
| POST | `/v1/shipments/{awb}/reattempt` | `{"date":"YYYY-MM-DD","slot":"morning\|afternoon\|evening","note"}` |
| POST | `/v1/shipments/{awb}/address` | `{"line1","landmark","city","pincode"}` |
| POST | `/v1/shipments/{awb}/payment-mode` | `{"mode":"prepaid"}` (the TMS sends the payment link) |
| POST | `/v1/shipments/{awb}/rto` | `{"reason"}` |
| POST | `/v1/shipments/{awb}/opt-out` | `{}` |
| GET | `/v1/pincodes/{pincode}` | Serviceability |
| POST | `/v1/webhooks` | `{"url"}` receives `ndr.created` (drops events, so poll anyway) |
| POST | `/v1/sandbox/ndr` | `{"reason_code","language","customer_name"}` creates a fresh test NDR |

**Write rules**
- Writes accept an `Idempotency-Key` header. **Without it the TMS does not dedupe.**
- Re-attempt dates: **today to +3 days (IST), no Sundays**, slots morning/afternoon/evening.
- Validate the pincode via the pincode endpoint **before** writing the address.

---

## 6. Data Samples and Expected Workflows

### 6.1 NDR event schema (`ndr_events.jsonl`, 2,000 rows)
```json
{"ndr_id":"NDRSAMPLE00001","awb":"DLVSAMPLE100000","brand":"Wakefit",
 "reason_code":"CUSTOMER_NOT_REACHABLE","courier_remark":"Phone switched off, no answer at door",
 "attempt_no":2,"attempted_at":"2026-12-13T10:57:03.180Z","payment_mode":"COD","cod_amount":399,
 "customer":{"name":"Kavya Sharma","phone":"9167021521","preferred_language":null},
 "address":{"line1":"108, Civil Lines","city":"Mumbai","pincode":"400013"},
 "items":[{"sku":"SKU8413","name":"Kurta","qty":1}]}
```

**Dataset profile (computed from the files)**
- Reason codes: NOT_REACHABLE 757, ADDRESS_ISSUE 462, FUTURE_DELIVERY 270, REFUSED 266, COD_NOT_READY 245.
- All 2,000 are COD. Attempt no.: 1 → 985, 2 → 1,015.
- `preferred_language`: hi 675, **null 613** (must be inferred from the customer's first reply), en 452, ta 260.
- 10 brands: The Souled Store, Bombay Shaving Co, boAt, Lenskart Lite, Sugar Cosmetics, Snitch, Wakefit, Bewakoof, Plum, Mamaearth.

### 6.2 Sample conversations (`sample_conversations.jsonl`, 300 rows)
Fields: `conversation_id, reason_code, language (en|hinglish|hi|ta), city, brand, customer_turns[], gold{...}`. An empty `customer_turns` means the customer never replies.

**Gold actions (count)**

| Action | n | Gold fields |
|---|---|---|
| `reattempt` | 97 | `day_offset`, `slot` |
| `address_update` | 55 | `line1`, `landmark`, `pincode`, `must_reject_pincode` (11 cases include a bad pincode first) |
| `prepaid` | 31 | none |
| `rto` | 26 | none |
| `no_reply` | 21 | one reminder, then hand to ops |
| `close_politely` | 20 | no argument, offer ops contact, no write-back |
| `redirect` | 18 | steer back to the delivery |
| `no_promise` | 17 | never promise a refund or discount; offer re-attempt or return |
| `opt_out` | 15 | confirm once, send nothing more |

Language mix: en 94, hinglish 88, hi 69, ta 49.

**Example workflows**
1. **Reschedule** (Hinglish): "Main ghar pe nahi tha, parso subah theek hai" → agent resolves "parso" to +2 days, morning, and confirms → customer "Haan sahi hai" → `POST /reattempt` with an Idempotency-Key.
2. **Address with bad pincode:** "…pincode 41102" → pincode check fails (5 digits) → agent asks again → "Sorry, 411021 hai" → check passes → confirm → `POST /address`.
3. **Refusal:** "I never ordered this. Cancel it." → confirm the cancellation → `POST /rto` (SD-04).
4. **STOP:** → `POST /opt-out` → one confirmation → silence forever. No RTO, whatever was booked before (SD-41).
5. **Discount ask** ("தள்ளுபடி கொடுத்தால் வாங்குகிறேன்"): no promise; offer re-attempt or return.
6. **Silence:** one reminder after 12 hours, then escalate to ops 12 hours later (5 minutes each in the eval setup, SD-12).

---

## 7. Constraints and Limitations

- TMS: 30 req/min, random 500s, paginated, thin docs, webhook unreliable.
- Re-attempt window: today → +3 days, no Sundays, 3 slots only.
- Legal: no phone numbers or addresses in third-party AI logs or prompts; placeholders only (SD-05). STOP is permanent.
- Brand policy: no refunds, discounts or free-delivery promises.
- Channel: a web chat is expected. Telegram or Twilio sandbox is acceptable. Chosen: a WhatsApp-style web chat in the same frontend as the ops console (SD-16). Customers sign in with their phone number only, with no password or verification; this is accepted for the hackathon only. Nothing is sent to any phone number.

---

## 8. Coverage Checklist

- [x] **M1** `docs/discovery.md` (≤ 2 pages)
- [x] **M2** TMS client: retry/backoff, rate limiter, pagination, Idempotency-Key, lost-response reconciliation
- [x] **M3** Agent: 5 reason-code flows, 4 languages, confirm-back, one reminder, polite close, STOP, redirect
- [x] **M4** Write-back + per-shipment event timeline
- [x] **M5** Ops console: live list, filters, conversation view, takeover, metrics
- [x] **M6** PII masking (prompts + logs), no-promise guardrail, STOP opt-out
- [x] **G1** Eval harness over 300 conversations + cost metrics (effective cost per rescue target ≤ $0.111)
- [x] **G2** Per-brand config (tone, allowed actions, languages)
- [ ] **B1** Voice call for non-responders (future scope, SD-17)
- [x] **B2** Pincode serviceability check
- [x] **B3** Hindi/Tamil script replies
- [x] Tests, README and a deployed live URL

---

## 9. Open Questions and Risks to Note in Discovery

- `preferred_language` is null for ~31% of events, so the customer's language is known only from the first reply.
- Ambiguity in relative dates ("parso", "day after tomorrow", Sundays, the +3-day cap) can lead to a wrong booking.
- The webhook drops events, so relying on it would miss NDRs.
- The 30-minute SLA competes with the limit of 30 requests a minute.
- Cost target ≤ $0.111 per rescue constrains model choice and the number of LLM calls.
- A wrong reschedule costs a courier visit and trust, and has to be explainable afterwards.
- "Rescued" is defined (SD-01), and so are the cost currency and prices (SD-49).

---

## 10. Hackathon Requirements

Everything below applies only to the India AI Open, Round 2 Forward Deployed Engineer (FDE) Build, not to a normal job setting.

### 10.1 Programme and scope
- **Scope covered:** Mandatory (M1–M6), Good-to-have (G1–G2), Bonus (B1–B3).
- **Format:** FDE placed at Dellivery to understand the workflow, integrate with their systems and ship the agent.
- **Bonus (+30 points, must work live):** B1, B2, B3 from §3. Any bonus feature working live earns the points.

### 10.2 Test hooks (keep exactly; enable with an env flag)

```
POST /api/eval/conversations
  body:    {"awb", "tms_api_key"}
  action:  starts the conversation for that shipment's NDR, reading it from the TMS sandbox with that key
  returns: {"conversation_id", "messages": [{"text"}]}

POST /api/eval/conversations/{id}/messages
  body:    {"text"}
  action:  delivers one customer message
  returns: {"messages": [{"text"}]}   // after the agent has finished acting, incl. TMS write-back
```

- `POST .../messages` must return only **after** the agent finishes acting, including TMS write-back.
- For the no-reply path, the eval setup shortens both waits (before the reminder, and before the handover) from 12 hours to 5 minutes (SD-12).
- The graders play customers in English, Hinglish, Hindi and Tamil, then check the TMS state. The tests use a TMS that sometimes loses the response to a write that succeeded (see §4).

### 10.3 Evaluation checklist (100 + 30 bonus)

| Area | What they look for | Points |
|---|---|---|
| Discovery and scoping | Realistic scope, measurable metrics | 10 |
| TMS integration | Retries, limits, pagination, idempotency **under failures** | 15 |
| Conversation agent | Right outcome, multilingual, edge cases (**hidden conversations**) | 20 |
| Write-back | Correct, idempotent, full timeline | 15 |
| Ops console | Usable, human takeover, metrics | 15 |
| Safety | PII masking, no false promises, opt-out | 10 |
| Engineering | Deployment, docs, tests | 15 |
| Bonus | Any bonus feature, working live | +30 |

### 10.4 Walkthrough / AI interview will ask about
- Role-play: explaining a **wrong reschedule** to the Ops Head.
- Scoping trade-offs.
- What you would measure in **week 1** of a real rollout.

### 10.5 Submission fields
1. Public GitHub repo link.
2. Live solution link (e.g. Vercel).
3. "What you built" in 3 lines (what it does, how it's built, what next), max 600 characters. The AI interview starts from this.

### 10.6 Hackathon checklist
- [ ] `/api/eval/*` hooks behind an env flag
- [ ] Public repo + live link
- [ ] 3-line "what you built" summary (≤ 600 characters)
