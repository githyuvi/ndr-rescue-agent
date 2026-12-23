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
| SD-21 | STOP after an address update or prepaid switch | Ops Head | Decided |
| SD-22 | Fallbacks and hand-over to ops | NDR Desk Lead | Decided |
| SD-23 | When "first contact" and "resolved" happen | Ops Head | Decided |
| SD-24 | What desk users may do from the console | Ops Head | Decided |
| SD-25 | Brand language list vs the customer's language | Ops Head | Decided |
| SD-26 | How long raw customer data is kept | Client (legal rule) | Decided |
| SD-27 | WhatsApp opt-in | Client | Decided |
| SD-28 | Which phone numbers the pilot and demo may message | Client (legal rule) | Decided |
| SD-29 | WhatsApp template wording and undeliverable openers | Client | Proposed |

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
- **Date:** 2026-12-24 (changed the same day). **Stakeholder:** Client. **Status:** Decided.
- **Question asked:** Do we onboard real WhatsApp, and what channel does the pilot use?
- **Decision (stakeholder reply, current):** The pilot channel is **WhatsApp, through the WhatsApp Cloud API**, set up by following the WhatsApp Cloud API onboarding guide (Meta app, business portfolio, phone number, system-user token, webhook). This replaces the Telegram bot.
- **Earlier decision (superseded on 2026-12-24):** Real WhatsApp onboarding was future scope, and so were WhatsApp/SMS consent and template rules; a Telegram bot was to be the pilot channel.
- **Consequences:** WhatsApp only lets a business start a conversation with a Meta-approved template, and only with a customer who has opted in. Outside the 24-hour window after the customer's last message, only templates can be sent. So the opener and the reminder are templates, and template and opt-in rules are no longer out of scope. Who holds the opt-in is SD-27, which numbers may be messaged is SD-28, and who writes and approves the templates is SD-29 (proposed). The Telegram start link is gone, which answers `ARCHITECTURE.md` Q3.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3, §7; `ARCHITECTURE.md` §2, §3, §4.1, §4.4, §5.1, §5.3, §6, §7, §8, §9, §10, §11, §12, §13, §14; `docs/discovery.md` §4; `docs/hld/HLD.md`.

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

### SD-21: STOP after an address update or prepaid switch
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** SD-08 covers STOP after a re-attempt booking (write RTO, then opt-out), and SD-09 covers STOP before any write (opt-out only). What happens when the customer sends STOP after we have already updated the address or switched to prepaid?
- **Context and evidence:** After either write the NDR stays open and the TMS makes the next attempt itself (SD-10, SD-11). Opt-out does not cancel a planned delivery (sandbox test T1). The TMS refuses an RTO after an opt-out (409), so if RTO is wanted it must come first, as in SD-08. A conversation that ends in RTO is not counted as rescued (SD-01).
- **Options:** (a) opt-out only: the fix stands and contact stops; (b) RTO then opt-out, the same as SD-08.
- **Recommendation:** (b), for consistency with SD-08: in both cases a delivery attempt is still planned for a customer who asked to be left alone. Cost: the earlier rescue is lost. If the Ops Head's reason for SD-08 was specific to bookings, (a) is the better fit.
- **Decision (stakeholder reply):** Recommendation accepted: (b). After an address update or a prepaid switch, STOP writes RTO first, then opt-out, as in SD-08.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 outcome table; `ARCHITECTURE.md` §3 (Write-back), §4.4, §13 A7; `docs/hld/HLD.md` §3.6.

### SD-22: Fallbacks and hand-over to ops
- **Date:** 2026-12-24. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** (a) What does the agent offer when the customer declines the main fix (for example, refuses prepaid for COD_NOT_READY, or says the address is already correct)? (b) How many failed tries on the same question (unclear replies, a pincode that keeps failing) before the agent hands over to ops? (c) If the customer replies after a hand-over, does the agent pick up again? (d) Which ops contact do customers get when the agent closes after abuse or hands over?
- **Context and evidence:** No gold sample covers a declined prepaid offer. The 6 COD_NOT_READY samples that aren't `prepaid` are all discount asks. 11 gold address samples start with a bad pincode and succeed on the second try. SD-12 hands over after no reply but says nothing about a late reply. The client rule says "offer an ops contact" but gives none.
- **Options:** (a) offer the other allowed fixes that fit (for a declined prepaid offer, a re-attempt with COD in the date window), with cancellation always last (as SD-04); or hand over at once. (b) 2, 3 or 5 tries. (c) resume, or leave it to the desk. (d) one Dellivery NDR desk contact per brand in brand config, or one global contact.
- **Recommendation:** (a) offer the other allowed fixes, cancel last; (b) 3 tries on the same question, then hand over with a "a team member will contact you" message; (c) resume if no desk user has taken the conversation over, because a late reply is the best chance of a rescue; (d) one contact per brand in brand config, with a clearly fake placeholder in the demo.
- **Decision (stakeholder reply):** Recommendation accepted, all four parts: (a) offer the other allowed fixes, with cancellation last; (b) hand over after 3 failed tries on the same question; (c) resume after a late reply unless a desk user has taken over; (d) one ops contact per brand in brand config, with a clearly fake placeholder in the demo.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules; `ARCHITECTURE.md` §3 (Conversation orchestrator), §4.4; `docs/hld/HLD.md` §2.4, §2.5, §3.2, §3.5, §4.13.

### SD-23: When "first contact" and "resolved" happen
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Two targets need a clock start and stop that no one has defined. (a) Time to first contact (≤ 30 min, SD-06): when does first contact happen? (When this was asked the channel was Telegram, which can't message a customer until they start the bot; SD-16 has since changed to WhatsApp.) (b) Median time to resolve (< 2 hours): which outcomes count as "resolved", and when does the clock start?
- **Context and evidence:** Through the eval hooks the opener is delivered at once. On WhatsApp, the platform reports each message as sent, delivered, read or failed. The metric outcomes are listed in `docs/hld/HLD.md` §2.4.
- **Options:** (a) start link issued (Telegram only); opener delivered; or both. (b) resolved = any final outcome, or final outcomes other than hand-over to ops; start = failed attempt, or first contact.
- **Recommendation:** (a) headline metric = opener delivered, because that is when the customer is actually reached (on Telegram, also report link issued). (b) resolved = rescued, RTO, opted out, abuse-closed or closed in the TMS, with hand-overs reported separately as "escalated" so they can't make the number look better; clock from first contact, with "from failed attempt" reported alongside.
- **Decision (stakeholder reply):** Recommendation accepted, without the Telegram part (the channel is now WhatsApp, SD-16). (a) First contact = the opener is delivered: WhatsApp reports it `delivered`, or the eval hook returns it. There is no "link issued" metric. (b) As recommended.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2.1; `ARCHITECTURE.md` §4.1, §5.2; `docs/hld/HLD.md` §3.1, §4.4 (Metrics), §5.1.

### SD-24: What desk users may do from the console
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** (a) After a takeover, may a desk user change a booked slot? SD-13 rules it out for the agent; ARCHITECTURE.md A7 sends change requests "to a human". (b) What can the ops lead role do that the desk role can't? (c) Should the no-promise guardrail block desk messages too?
- **Context and evidence:** A second re-attempt write leaves two booking entries in the TMS timeline, which may read as a double booking (SD-13). SD-19 already blocks writes after RTO for humans as well. The client rule "never offer discounts" doesn't limit itself to the agent.
- **Options:** (a) the ledger refuses a second re-attempt for everyone, and the desk handles it outside our system; or allow one desk-made change. (b) no difference; or the ops lead can also release another user's takeover and edit brand config. (c) block; warn only; no check.
- **Recommendation:** (a) refuse for everyone, consistent with SD-13. (b) ops lead can also release another user's takeover and edit brand config; both roles see all metrics. (c) block, show the reason, and let the user rephrase.
- **Decision (stakeholder reply):** Recommendation accepted: (a) the ledger refuses a second re-attempt for everyone, and the desk handles slot changes outside our system; (b) the ops lead can also release another user's takeover and edit brand config, and both roles see all metrics; (c) the guardrail blocks desk messages too, shows the reason, and lets the user rephrase.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 (M5); `ARCHITECTURE.md` §3 (Write-back), §4.4, §7, §13 A7; `docs/hld/HLD.md` §3.4 (L2), §3.7, §4.4, §6 (T10).

### SD-25: Brand language list vs the customer's language
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** G2 lets each brand configure its languages. If a customer writes in a language the brand doesn't list, which language does the agent reply in?
- **Context and evidence:** The client's main ask is to reach customers "in their language". G2 adds per-brand languages but doesn't say what they limit.
- **Options:** (a) reply in the customer's language anyway; the brand list only sets the opener languages; (b) reply in the brand's first listed language.
- **Recommendation:** (a), because it keeps the client's main ask.
- **Decision (stakeholder reply):** Recommendation accepted: (a). The agent replies in the customer's language; the brand's list only sets the opener languages.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 (G2); `ARCHITECTURE.md` §3 (Domain rules); `docs/hld/HLD.md` §4.9 (brand config), §5.1.

### SD-26: How long raw customer data is kept
- **Date:** 2026-12-24. **Stakeholder:** Client (legal rule). **Status:** Decided.
- **Question asked:** We store raw customer messages, names, phone numbers and addresses (encrypted, desk access only). How long may we keep them?
- **Context and evidence:** SD-05 covers what reaches the AI, not what we store. Metrics and the timeline only need masked data.
- **Options:** (a) keep for the pilot plus 30 days, then delete or irreversibly mask raw PII while keeping masked timelines, outcomes and cost records; (b) keep for the pilot only; (c) keep with no limit.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** Recommendation accepted: (a). Raw PII is kept for the pilot plus 30 days, then deleted or irreversibly masked. Masked timelines, outcomes and cost records are kept.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §4; `ARCHITECTURE.md` §5.3, §7; `docs/hld/HLD.md` §3.9, §5.1.

### SD-27: WhatsApp opt-in
- **Date:** 2026-12-24. **Stakeholder:** Client. **Status:** Decided.
- **Question asked:** WhatsApp lets a business start a conversation only with customers who have opted in to its messages. Who holds that opt-in for NDR customers?
- **Context and evidence:** The NDR feed has no opt-in field. Collecting opt-in ourselves would need another channel first (SMS), which is out of scope.
- **Options:** (a) the brands collect WhatsApp opt-in at checkout, and we treat pilot NDR customers as opted in; (b) we collect opt-in ourselves first.
- **Recommendation:** (a), as a pilot assumption to confirm before any real customer is messaged.
- **Decision (stakeholder reply):** (a). Assume opt-in was given at checkout.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 (out of scope), §7; `ARCHITECTURE.md` §3 (Channel adapters), §6, §13 A6, §14 Q3.
- **Note:** this entry first also asked about template wording and undeliverable openers. Those parts were not answered and moved to SD-29.

### SD-28: Which phone numbers the pilot and demo may message
- **Date:** 2026-12-24. **Stakeholder:** Client (legal rule). **Status:** Decided.
- **Question asked:** The sandbox NDR events carry made-up 10-digit phone numbers, but a random Indian mobile number can belong to a real person. Which numbers may our WhatsApp number message during the pilot and the demo?
- **Context and evidence:** Meta's test phone number can only send to a few recipient numbers added in the dashboard. A registered business number has no such limit, so the protection would disappear when we move off the test number.
- **Options:** (a) outside production, send only to an allow-list of team-owned demo numbers: the console assigns a demo number to a conversation, and NDR phone numbers are never used; (b) send to the NDR phone numbers.
- **Recommendation:** (a), enforced in code by the outbound gate, not only by Meta's test-number limit.
- **Decision (stakeholder reply):** (a), an allow-list. The project owner puts their own number on it. The numbers live only in `.env` (`WHATSAPP_RECIPIENT_ALLOWLIST`), never in the repo.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §7; `ARCHITECTURE.md` §3 (Outbound gate), §5.1, §6, §7, §13 A6; `docs/hld/HLD.md` §2.2 (I9), §3.1, §4.2, §4.4, §4.13.

### SD-29: WhatsApp template wording and undeliverable openers
- **Date:** 2026-12-24. **Stakeholder:** Client. **Status:** Proposed.
- **Question asked:** (a) Business-started messages (the opener and the reminder) must use templates that Meta approves in advance. Who writes and approves the wording in English, Hinglish, Hindi and Tamil, and in which template category? (b) What happens when the opener can't be delivered (the number is not on WhatsApp, or the send fails)?
- **Context and evidence:** Split out of SD-27, whose opt-in part is decided. Templates take time for Meta to review, so they are on the critical path for a live demo. The no-discount rule applies to template wording too. Today the desk phones customers it can't reach.
- **Options:** (a) we draft and the NDR Desk Lead reviews, in the utility category; or the client writes them. (b) hand over to ops at once so the desk can call; or retry later.
- **Recommendation:** (a) we draft one opener per reason code plus one reminder and one desk follow-up, in all four languages, in the utility category, reviewed by the NDR Desk Lead; (b) hand over to ops at once, with reason `undeliverable`.
- **Decision (stakeholder reply):** Not yet decided. Until it is, the design follows the recommendation.
- **Applied in:** proposed in `ARCHITECTURE.md` §3 (Reply composer, Channel adapters), §4.1, §8; `docs/hld/HLD.md` §2.4, §3.1, §4.2.
