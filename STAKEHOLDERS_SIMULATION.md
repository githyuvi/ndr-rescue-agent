# Stakeholder decisions (simulated)

This is a hackathon, so there are no real stakeholders to ask. This file stands in for those conversations. Each entry records the question we would have put to a stakeholder and the answer. The answer is given by the project owner (Yuvraj Singh), acting as that stakeholder. Stakeholder roles are the references in `PROJECT_REQUIREMENTS.md` §2.

Rules (from `CLAUDE.md` §4): Claude may propose, but only the project owner marks an entry **Decided**. Docs and code that depend on a decision cite its ID.

**Status key:** **Open**: question only. **Proposed**: a recommendation, not yet accepted. **Decided**: accepted, changed or rejected by the project owner.

| ID | Topic | Stakeholder | Status |
|---|---|---|---|
| SD-01 | What "rescued" means | Ops Head | Decided |
| SD-02 | What counts as re-attempt success | Ops Head | Decided |
| SD-03 | Re-attempt success: what it is divided by | Ops Head | Decided |
| SD-04 | Refusals: ask why before RTO | NDR Desk Lead | Decided |
| SD-05 | Personal data in AI prompts | Client (legal rule) | Decided |
| SD-06 | Which NDRs the 30-minute target covers | Ops Head | Decided |
| SD-07 | A new failure on the same shipment | TMS Engineering | Decided |
| SD-08 | STOP after a re-attempt is booked | Ops Head | Decided |
| SD-09 | STOP before anything is written | Ops Head | Decided |
| SD-10 | After a prepaid switch | Ops Head | Decided |
| SD-11 | After an address update | Ops Head | Decided |
| SD-12 | No reply | Ops Head | Decided |
| SD-13 | Slot change after booking | Ops Head | Decided |
| SD-14 | Opening language: no guess from pincode | NDR Desk Lead | Decided |
| SD-15 | Opening language when it is unknown | NDR Desk Lead | Decided |
| SD-16 | Customer channel | Client | Decided |
| SD-17 | Optional enhancements in scope | Client | Decided |
| SD-18 | Confirming COD orders before dispatch | Client | Decided |
| SD-19 | No writes after RTO | Ops Head | Decided |
| SD-20 | Opt-out write after RTO | Ops Head | Decided |

---

### SD-01: What "rescued" means
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** "Rescued" drives every cost metric. Does it mean the agent's write-back avoided RTO, or that the parcel was actually delivered?
- **Context and evidence:** No sample conversation, gold label, NDR event or sandbox field defines "rescued". The sandbox never records a delivery outcome: after a re-attempt the shipment shows `REATTEMPT_SCHEDULED`, and a booking whose slot passed a day ago still showed that status. The API has no delivered, paid or out-for-delivery status.
- **Options:** (a) a successful write-back that avoids RTO; (b) a delivery that actually succeeded.
- **Recommendation:** (a), because (b) can't be measured with the data we have.
- **Decision (stakeholder reply):** Rescued means the conversation ended in a successful TMS write-back that avoids RTO: a re-attempt booked, an address updated, or a switch to prepaid. We are not measuring delivery with any data. The delivery outcome is out of scope. A real deployment could later add a "delivered" metric from courier data. After a re-attempt the shipment shows `REATTEMPT_SCHEDULED`; whether and how that status changes later is not known yet.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2.1, §3 (out of scope), §9; `ARCHITECTURE.md` §5.2, §14 Q1.

### SD-02: What counts as re-attempt success
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** The target is "re-attempt success > 70%". Success of what?
- **Context and evidence:** The requirements give no formula. The delivery outcome can't be observed (SD-01).
- **Decision (stakeholder reply):** A booked re-attempt is a re-attempt success. A prepaid switch and an address update count as success as well.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §1, §2.1.

### SD-03: Re-attempt success: what it is divided by
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Re-attempt success is a percentage. Out of which shipments?
- **Context and evidence:** SD-02 defines the top of the fraction but not the bottom. Under SD-02, the top equals the rescued count (SD-01).
- **Options:** (a) attempted shipments (any shipment where the agent started a conversation, §2.1); (b) customers who replied; (c) all NDRs received.
- **Recommendation:** (a), so it matches the cost metrics in §2.1. It then equals the rescued rate.
- **Decision (stakeholder reply):** (a). Re-attempt success = successes (SD-02) ÷ attempted shipments.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2.1.

### SD-04: Refusals: ask why before RTO
- **Date:** 2026-12-24. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** M3 says "close politely on refusal", but the outcome table says to mark RTO when the customer insists. Which is it, and should the agent go straight to RTO?
- **Context and evidence:** In the NDR data, CUSTOMER_REFUSED splits into "Customer says not ordered" (130) and "Refused at door" (136). The second may be fixable. All 26 gold RTO samples are "refuse, agent confirms, customer says yes". All 20 gold "close politely" samples are abuse, not refusals.
- **Decision (stakeholder reply):**
  - Never go straight to RTO. If the conversation looks like it is heading for RTO, ask the customer whether they want to cancel.
  - "Refused at door" can be fixed. Ask why, and give options. The last option is "Should we cancel the order?". (Which options fit which answer is a design detail: the fixes in the outcome table, such as a new slot, an address fix or a prepaid switch.)
  - "Not ordered": confirm the cancellation with the customer before writing RTO.
  - Write RTO only after the customer confirms the cancellation.
  - "Close politely" is for abuse, with no write-back.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules, §3 M3 and outcome table, §6.2 example 3; `ARCHITECTURE.md` §4.4.

### SD-05: Personal data in AI prompts
- **Date:** 2026-12-24. **Stakeholder:** Client (legal rule). **Status:** Decided.
- **Question asked:** One rule says "mask PII in LLM prompts", another says "no phone numbers or addresses to third-party AI". May masked text go to a third-party AI?
- **Decision (stakeholder reply):** Yes. Phone numbers, addresses and other sensitive personal data go into AI prompts only as placeholders, for example: "Here is the customer's phone number [phone number] and address: [address]". Real values never go to the AI.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules, §3 M6, §4, §7; `ARCHITECTURE.md` §5.3, §14 Q2.

### SD-06: Which NDRs the 30-minute target covers
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** "First contact within 30 minutes of the failed attempt" can't be met for NDRs that are already hours or days old when we start. Does the target cover the backlog?
- **Context and evidence:** A fresh sandbox tenant's NDRs span the 5 days before it was created, so almost all are already past 30 minutes.
- **Decision (stakeholder reply):** The 30-minute target applies to new NDRs only, not to older backlog.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §1, §2, §4; `ARCHITECTURE.md` §4.1.

### SD-07: A new failure on the same shipment
- **Date:** 2026-12-24. **Stakeholder:** TMS Engineering. **Status:** Decided (an assumption we can't test).
- **Question asked:** If a re-attempt we booked fails again, how does it reach us?
- **Context and evidence:** The sandbox can't simulate it: `POST /v1/sandbox/ndr` ignores the AWB and always creates a new shipment.
- **Decision (stakeholder reply):** Assume a new failure arrives as a new NDR. We can't connect it to the earlier NDR or conversation, so it is handled as a fresh case.
- **Applied in:** `ARCHITECTURE.md` §4.4, §13.

### SD-08: STOP after a re-attempt is booked
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** A customer sends STOP after we booked a re-attempt. Opt-out stops our messages but leaves the booking in place. The API can't cancel a booking. Should we leave it, or write RTO?
- **Context and evidence:** Sandbox test: after opt-out the status stays `REATTEMPT_SCHEDULED` with the slot unchanged. The TMS refuses an RTO after opt-out (409 OPTED_OUT). RTO first and then opt-out both succeed.
- **Options:** (a) leave the booking; (b) write RTO.
- **Decision (stakeholder reply):** Write RTO. (Because of the 409, the agent writes RTO first and opt-out second.)
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 outcome table; `ARCHITECTURE.md` §4.4.

### SD-09: STOP before anything is written
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** SD-08 covers STOP after a booking. When the customer sends STOP before any write, do we write RTO as well, or only opt-out?
- **Context and evidence:** The client rule is "call the opt-out endpoint and never message the customer again". All 15 gold `opt_out` samples expect an opt-out with one confirmation, and none expects RTO.
- **Recommendation:** opt-out only, as the client rule and the samples say.
- **Decision (stakeholder reply):** Accepted. When nothing has been written, STOP writes the opt-out only, with no RTO.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 outcome table; `ARCHITECTURE.md` §4.4, §14 Q14.

### SD-10: After a prepaid switch
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** A prepaid switch leaves the NDR open in the TMS, with no re-attempt booked. Should the agent also book a re-attempt?
- **Context and evidence:** Sandbox test: after the switch, payment mode is `PREPAID_PENDING`, a payment link is sent, status stays `NDR`, and the NDR stays in the open feed.
- **Decision (stakeholder reply):** Assume that after the prepaid switch the TMS handles the status. The agent does not book a re-attempt.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 outcome table; `ARCHITECTURE.md` §3 (Ingestion), §4.4, §13.

### SD-11: After an address update
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** An address update also leaves the NDR open with no re-attempt booked. Should the agent ask for a slot and book a re-attempt?
- **Context and evidence:** Sandbox: status stays `NDR`, `next_attempt` null. No gold `address_update` sample includes a date or slot. SD-02 already counts an address update as a success.
- **Options:** (a) as SD-10: the TMS handles the next attempt, no re-attempt write; (b) ask for a slot and book a re-attempt.
- **Recommendation:** (a), consistent with SD-10 and the samples.
- **Decision (stakeholder reply):** Accepted. After an address update the TMS handles the next attempt, and the agent does not book a re-attempt.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 outcome table; `ARCHITECTURE.md` §4.4, §13, §14 Q7.

### SD-12: No reply
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** What happens when the customer never replies?
- **Decision (stakeholder reply):** Send one reminder, then hand the conversation to ops.
- **Follow-up asked:** How long do we wait? (`ARCHITECTURE.md` Q5.)
- **Follow-up reply:** Send a single reminder and then wait 12 hours. The 12 hours must be configurable. In the eval setup for the no-reply path, the wait is 5 minutes instead.
- **Second follow-up asked:** How long after the opening message is the reminder sent?
- **Second follow-up reply:** 12 hours. (Applied as the same configurable value, with 5 minutes in the eval setup, so the no-reply path fits in a test run.)
- **Still open:** how a grader sees a reminder the agent sends on its own, since the eval hooks only return messages in reply to a request (`ARCHITECTURE.md` Q13, kept open).
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2, §3, §10.2; `ARCHITECTURE.md` §3 (Scheduler), §4.4, §4.5, §14 Q5, Q13.

### SD-13: Slot change after booking
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** May a customer change the slot after a re-attempt is booked?
- **Context and evidence:** A second re-attempt write overwrites the slot but leaves two booking entries in the shipment timeline. Graders may count that as a double booking. No sample conversation changes a slot after confirming.
- **Decision (stakeholder reply):** No slot change.
- **Applied in:** `ARCHITECTURE.md` §3 (Write-back), §4.3, §4.4, §13 A7, §14 Q6.

### SD-14: Opening language: no guess from pincode
- **Date:** 2026-12-24. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** When `preferred_language` is missing (about 31% of NDRs), may we guess the language from the pincode region?
- **Decision (stakeholder reply):** No. Do not assume the language from the pincode.
- **Applied in:** `ARCHITECTURE.md` §4.1, §12.

### SD-15: Opening language when it is unknown
- **Date:** 2026-12-24. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** With no pincode guess (SD-14), which language does the first message use when `preferred_language` is missing?
- **Options:** (a) English, then switch to whatever the customer replies in; (b) a short bilingual opener; (c) ask the customer to pick a language.
- **Recommendation:** (a). A wrong first language costs one message, and the agent switches after the first reply.
- **Decision (stakeholder reply):** If there is no preferred language, start in English.
- **Applied in:** `ARCHITECTURE.md` §4.1, §12.

### SD-16: Customer channel
- **Date:** 2026-12-24. **Stakeholder:** Client. **Status:** Decided.
- **Question asked:** Do we onboard real WhatsApp, and what channel does the pilot use?
- **Decision (stakeholder reply):** Real WhatsApp onboarding is future scope and out of scope now, and so are WhatsApp/SMS consent and template rules. We will build a Telegram bot as the pilot channel.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3, §7; `ARCHITECTURE.md` §2, §3, §6, §12, §13, §14 Q3.

### SD-17: Optional enhancements in scope
- **Date:** 2026-12-24. **Stakeholder:** Client. **Status:** Decided.
- **Question asked:** Which optional enhancements do we build?
- **Decision (stakeholder reply):** B2 (pincode serviceability check) and B3 (Hindi and Tamil script replies) are in scope. B1 (voice call) is kept open for the future.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3, §8; `ARCHITECTURE.md` §3, §4.4, §6, §14 Q9.

### SD-18: Confirming COD orders before dispatch
- **Date:** 2026-12-24. **Stakeholder:** Client. **Status:** Decided.
- **Question asked:** Should we also confirm COD orders before dispatch, to prevent NDRs?
- **Decision (stakeholder reply):** Out of scope and not part of any requirement. It can be a "what next" idea.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 (out of scope).

### SD-19: No writes after RTO
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Once an RTO is confirmed, may anything write to that shipment again?
- **Context and evidence:** Sandbox test: a re-attempt written after an RTO is accepted (200), and it turns the status back from `RTO_CONFIRMED` to `REATTEMPT_SCHEDULED`. The TMS does not protect an RTO.
- **Decision (stakeholder reply):** Refuse any writes after RTO.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 outcome table; `ARCHITECTURE.md` §3 (Write-back), §4.4, §13 A7.

### SD-20: Opt-out write after RTO
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** SD-19 refuses any write after RTO. But SD-08 writes opt-out right after RTO (the TMS refuses the other order), and a customer can send STOP after a refusal ended in RTO. Is the opt-out write the one exception?
- **Context and evidence:** The client rule says STOP must "call the opt-out endpoint". Opt-out does not change the delivery: it only stops contact. Without the exception, SD-08 can't be carried out, and our suppression list alone would cover STOP.
- **Options:** (a) allow the opt-out write after RTO, and nothing else; (b) no exception: after RTO, STOP updates our suppression list only.
- **Recommendation:** (a), so SD-08 and the client's STOP rule both hold.
- **Decision (stakeholder reply):** (a). After RTO, the opt-out write is allowed. Nothing else is.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 outcome table; `ARCHITECTURE.md` §3 (Write-back), §4.4, §13 A7.
