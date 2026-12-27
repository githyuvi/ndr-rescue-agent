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
| SD-08 | STOP after a re-attempt is booked | Ops Head | Replaced by SD-41 |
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
| SD-21 | STOP after an address update or prepaid switch | Ops Head | Replaced by SD-41 |
| SD-22 | Fallbacks and hand-over to ops | NDR Desk Lead | Decided |
| SD-23 | When "first contact" and "resolved" happen | Ops Head | Decided |
| SD-24 | What desk users may do from the console | Ops Head | Decided |
| SD-25 | Brand language list vs the customer's language | Ops Head | Decided |
| SD-26 | How long raw customer data is kept | Client (legal rule) | Decided |
| SD-27 | WhatsApp opt-in | Client | Decided (no longer applies) |
| SD-28 | Which phone numbers the pilot and demo may message | Client (legal rule) | Decided (no longer applies) |
| SD-29 | WhatsApp template wording and undeliverable openers | Client | Decided (not needed) |
| SD-30 | Script for each language | NDR Desk Lead | Decided |
| SD-31 | Eval (grader) conversations in the console metrics | Ops Head | Decided |
| SD-32 | STOP during a human takeover | Ops Head | Decided |
| SD-33 | What counts as abuse | NDR Desk Lead | Decided |
| SD-34 | "Don't message me, call me" | Ops Head | Decided |
| SD-35 | "Call me before you deliver" | NDR Desk Lead | Decided |
| SD-36 | LLM prices in rupees | Ops Head | Decided |
| SD-37 | Ops contact shown to customers | Ops Head | Decided |
| SD-38 | How the agent introduces itself | Brand owner | Decided |
| SD-39 | Telling customers about STOP | Client (legal) | Decided |
| SD-40 | STOP after a fix: what the confirmation says | Ops Head | Decided |
| SD-41 | STOP only opts the customer out | Ops Head | Decided |
| SD-42 | An insult after a booking, or while one is being made | NDR Desk Lead | Decided |
| SD-43 | STOP on a second shipment of a customer who has already opted out | Ops Head | Decided |
| SD-44 | What "contacted within 30 minutes" is measured against | NDR Desk Lead | Decided |
| SD-45 | Guessing of chat sign-in by phone number | Ops Head | Decided |
| SD-46 | STOP while a confirmed booking is still being made | Ops Head | Decided |
| SD-47 | Discount ask while an address is being collected | Ops Head | Decided |
| SD-48 | Scope and date of the raw PII purge | Ops Head | Decided |
| SD-49 | Cost currency, price ranges and the cost target | Ops Head | Decided |
| SD-50 | Demo logins on the live deployment | Project owner | Decided |
| SD-51 | Stress-test intensity: no spend cap, no load ceiling | Project owner | Decided |
| SD-52 | The stress-test lead is also black-box | Project owner | Decided |
| SD-53 | Desk RTO while a re-attempt is pending; telling the customer about an RTO from the TMS | Ops Head | Decided |
| SD-54 | What the agent still does after a re-attempt is booked | Ops Head | Decided |
| SD-55 | Marking an NDR as done when we close its conversation | Ops Head | Decided |
| SD-56 | No lockout on the ops login | Project owner | Decided |
| SD-57 | Eval hooks on the public environments | Project owner | Decided |
| SD-58 | Unfamiliar reason code or language from the TMS | NDR Desk Lead | Decided |
| SD-59 | The general question when the reason is unknown | NDR Desk Lead | Decided |
| SD-60 | What the agent handles, and what goes to ops | Ops Head | Decided |
| SD-61 | Customers who keep going off-topic | NDR Desk Lead | Decided |
| SD-62 | "Not my order", an unknown cause, and the off-topic metric | Ops Head | Decided |
| SD-63 | When the agent should not simply resume a chat | Ops Head | Decided |
| SD-64 | Details that came up while building SD-58 to SD-63 | Ops Head | Decided |
| SD-65 | Failed deliveries we cannot contact, because the TMS record is unusable | Ops Head | Decided |
| SD-66 | Somebody else answers for the customer | NDR Desk Lead | Decided |
| SD-67 | The customer has died | Ops Head | Decided |
| SD-68 | A message from somebody who may be in danger | Ops Head | Decided |
| SD-69 | Private items in the first message | Client | Decided |
| SD-70 | Two fixes in one message | Ops Head | Decided |
| SD-71 | A request for another language | NDR Desk Lead | Decided |
| SD-72 | The courier is to blame, but a new day could work | Ops Head | Decided |
| SD-73 | The customer says that the parcel has already come | Ops Head | Decided |
| SD-74 | A clear fixable code with a remark that the parcel is lost or damaged | Ops Head | Decided |
| SD-75 | "Same day for both parcels" | Ops Head | Decided |
| SD-76 | An apology after a close for abuse | NDR Desk Lead | Decided |
| SD-77 | The lead of the fake-TMS stress simulation owns the TMS side | Project owner | Decided |
| SD-78 | The customer goes silent after having replied | Ops Head | Decided |
| SD-79 | Load and customer behaviour in the fake-TMS stress simulation | Project owner | Decided |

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
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided, later replaced by SD-41.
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
- **Applied in:** `ARCHITECTURE.md` §4.1.

### SD-15: Opening language when it is unknown
- **Date:** 2026-12-24. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** With no pincode guess (SD-14), which language does the first message use when `preferred_language` is missing?
- **Options:** (a) English, then switch to whatever the customer replies in; (b) a short bilingual opener; (c) ask the customer to pick a language.
- **Recommendation:** (a). A wrong first language costs one message, and the agent switches after the first reply.
- **Decision (stakeholder reply):** If there is no preferred language, start in English.
- **Applied in:** `ARCHITECTURE.md` §4.1.

### SD-16: Customer channel
- **Date:** 2026-12-24 (changed twice the same day). **Stakeholder:** Client. **Status:** Decided.
- **Question asked:** Do we onboard real WhatsApp, and what channel does the pilot use?
- **Decision (stakeholder reply, current):** **No WhatsApp**: it is overkill for this hackathon. The customer channel is a **WhatsApp-style web chat**, served by the same frontend as the ops console. A customer signs in by entering their phone number only: no password and no verification. The project owner accepted that this is not secure (anyone who types a number sees that customer's conversations), for hackathon purposes only.
- **Earlier decisions (superseded on 2026-12-24):** (1) Real WhatsApp onboarding was future scope, and a Telegram bot was the pilot channel. (2) The pilot channel was WhatsApp through the WhatsApp Cloud API.
- **Consequences:** No message reaches a customer's phone. The agent posts into the customer's chat inbox, and the customer sees it on signing in. There are no Meta templates, no 24-hour window and no per-message charges. SD-27, SD-28 and SD-29 no longer apply. "First contact" is still "the opener is delivered" (SD-23). On the web chat, that is when the customer's chat screen receives it, so time to first contact now includes the time until the customer opens the chat. The channel stays behind a provider-neutral interface, so WhatsApp or another provider could be added later (`docs/lld/09-customer-channels.md` §3.6).
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3, §7; `ARCHITECTURE.md` §2, §3, §4, §5, §6, §7, §8, §10, §11, §12, §13, §14; `docs/discovery.md` §4; `docs/lld/09-customer-channels.md`, `docs/lld/10-http-api.md`.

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
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided, later replaced by SD-41.
- **Question asked:** SD-08 covers STOP after a re-attempt booking (write RTO, then opt-out), and SD-09 covers STOP before any write (opt-out only). What happens when the customer sends STOP after we have already updated the address or switched to prepaid?
- **Context and evidence:** After either write the NDR stays open and the TMS makes the next attempt itself (SD-10, SD-11). Opt-out does not cancel a planned delivery (sandbox test T1). The TMS refuses an RTO after an opt-out (409), so if RTO is wanted it must come first, as in SD-08. A conversation that ends in RTO is not counted as rescued (SD-01).
- **Options:** (a) opt-out only: the fix stands and contact stops; (b) RTO then opt-out, the same as SD-08.
- **Recommendation:** (b), for consistency with SD-08: in both cases a delivery attempt is still planned for a customer who asked to be left alone. Cost: the earlier rescue is lost. If the Ops Head's reason for SD-08 was specific to bookings, (a) is the better fit.
- **Decision (stakeholder reply):** Recommendation accepted: (b). After an address update or a prepaid switch, STOP writes RTO first, then opt-out, as in SD-08.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 outcome table; `ARCHITECTURE.md` §3 (Write-back), §4.3 (L4), §4.4.

### SD-22: Fallbacks and hand-over to ops
- **Date:** 2026-12-24. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** (a) What does the agent offer when the customer declines the main fix (for example, refuses prepaid for COD_NOT_READY, or says the address is already correct)? (b) How many failed tries on the same question (unclear replies, a pincode that keeps failing) before the agent hands over to ops? (c) If the customer replies after a hand-over, does the agent pick up again? (d) Which ops contact do customers get when the agent closes after abuse or hands over?
- **Context and evidence:** No gold sample covers a declined prepaid offer. The 6 COD_NOT_READY samples that aren't `prepaid` are all discount asks. 11 gold address samples start with a bad pincode and succeed on the second try. SD-12 hands over after no reply but says nothing about a late reply. The client rule says "offer an ops contact" but gives none.
- **Options:** (a) offer the other allowed fixes that fit (for a declined prepaid offer, a re-attempt with COD in the date window), with cancellation always last (as SD-04); or hand over at once. (b) 2, 3 or 5 tries. (c) resume, or leave it to the desk. (d) one Dellivery NDR desk contact per brand in brand config, or one global contact.
- **Recommendation:** (a) offer the other allowed fixes, cancel last; (b) 3 tries on the same question, then hand over with a "a team member will contact you" message; (c) resume if no desk user has taken the conversation over, because a late reply is the best chance of a rescue; (d) one contact per brand in brand config, with a clearly fake placeholder in the demo.
- **Decision (stakeholder reply):** Recommendation accepted, all four parts: (a) offer the other allowed fixes, with cancellation last; (b) hand over after 3 failed tries on the same question; (c) resume after a late reply unless a desk user has taken over; (d) one ops contact per brand in brand config, with a clearly fake placeholder in the demo.
- **Note (2026-12-27):** (c) was reviewed and kept. A rule that a chat never returns from ops to the agent was considered and dropped.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules; `ARCHITECTURE.md` §4.4; `docs/lld/05-conversation-engine.md` §3.8.

### SD-23: When "first contact" and "resolved" happen
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Two targets need a clock start and stop that no one has defined. (a) Time to first contact (≤ 30 min, SD-06): when does first contact happen? (When this was asked the channel was Telegram, which can't message a customer until they start the bot; SD-16 has since changed to WhatsApp.) (b) Median time to resolve (< 2 hours): which outcomes count as "resolved", and when does the clock start?
- **Context and evidence:** Through the eval hooks the opener is delivered at once. On WhatsApp, the platform reports each message as sent, delivered, read or failed. The metric outcomes are listed in `docs/lld/10-http-api.md` §3.6.
- **Options:** (a) start link issued (Telegram only); opener delivered; or both. (b) resolved = any final outcome, or final outcomes other than hand-over to ops; start = failed attempt, or first contact.
- **Recommendation:** (a) headline metric = opener delivered, because that is when the customer is actually reached (on Telegram, also report link issued). (b) resolved = rescued, RTO, opted out, abuse-closed or closed in the TMS, with hand-overs reported separately as "escalated" so they can't make the number look better; clock from first contact, with "from failed attempt" reported alongside.
- **Decision (stakeholder reply):** Recommendation accepted, without the Telegram part (the channel is now WhatsApp, SD-16). (a) First contact = the opener is delivered: WhatsApp reports it `delivered`, or the eval hook returns it. There is no "link issued" metric. (b) As recommended.
- **Note (2026-12-24, after SD-16 moved to a web chat):** the definition is unchanged. On the web chat, "delivered" means the customer's chat screen has received the opener. The eval hooks still count the opener as delivered when they return it.
- **Note (2026-12-27):** a chat closed as off-topic also counts as resolved, as its own outcome (SD-62).
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2.1; `ARCHITECTURE.md` §4.1; `docs/lld/09-customer-channels.md` §3.4, `docs/lld/10-http-api.md` §3.6.

### SD-24: What desk users may do from the console
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** (a) After a takeover, may a desk user change a booked slot? SD-13 rules it out for the agent; ARCHITECTURE.md A7 sends change requests "to a human". (b) What can the ops lead role do that the desk role can't? (c) Should the no-promise guardrail block desk messages too?
- **Context and evidence:** A second re-attempt write leaves two booking entries in the TMS timeline, which may read as a double booking (SD-13). SD-19 already blocks writes after RTO for humans as well. The client rule "never offer discounts" doesn't limit itself to the agent.
- **Options:** (a) the ledger refuses a second re-attempt for everyone, and the desk handles it outside our system; or allow one desk-made change. (b) no difference; or the ops lead can also release another user's takeover and edit brand config. (c) block; warn only; no check.
- **Recommendation:** (a) refuse for everyone, consistent with SD-13. (b) ops lead can also release another user's takeover and edit brand config; both roles see all metrics. (c) block, show the reason, and let the user rephrase.
- **Decision (stakeholder reply):** Recommendation accepted: (a) the ledger refuses a second re-attempt for everyone, and the desk handles slot changes outside our system; (b) the ops lead can also release another user's takeover and edit brand config, and both roles see all metrics; (c) the guardrail blocks desk messages too, shows the reason, and lets the user rephrase.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 (M5); `ARCHITECTURE.md` §4.3 (L2), §4.4, §7; `docs/lld/09-customer-channels.md` §3.2, `docs/lld/10-http-api.md` §3.4.

### SD-25: Brand language list vs the customer's language
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** G2 lets each brand configure its languages. If a customer writes in a language the brand doesn't list, which language does the agent reply in?
- **Context and evidence:** The client's main ask is to reach customers "in their language". G2 adds per-brand languages but doesn't say what they limit.
- **Options:** (a) reply in the customer's language anyway; the brand list only sets the opener languages; (b) reply in the brand's first listed language.
- **Recommendation:** (a), because it keeps the client's main ask.
- **Decision (stakeholder reply):** Recommendation accepted: (a). The agent replies in the customer's language; the brand's list only sets the opener languages.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 (G2); `ARCHITECTURE.md` §5.1; `docs/lld/07-domain-rules.md` §3.4.

### SD-26: How long raw customer data is kept
- **Date:** 2026-12-24. **Stakeholder:** Client (legal rule). **Status:** Decided.
- **Question asked:** We store raw customer messages, names, phone numbers and addresses (encrypted, desk access only). How long may we keep them?
- **Context and evidence:** SD-05 covers what reaches the AI, not what we store. Metrics and the timeline only need masked data.
- **Options:** (a) keep for the pilot plus 30 days, then delete or irreversibly mask raw PII while keeping masked timelines, outcomes and cost records; (b) keep for the pilot only; (c) keep with no limit.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** Recommendation accepted: (a). Raw PII is kept for the pilot plus 30 days, then deleted or irreversibly masked. Masked timelines, outcomes and cost records are kept.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §4; `ARCHITECTURE.md` §5.3; `docs/lld/01-data-model.md` §3.6.

### SD-27: WhatsApp opt-in
- **No longer applies (2026-12-24):** SD-16 replaced WhatsApp with a web chat, so no message is sent to any phone number. Kept for the record.
- **Date:** 2026-12-24. **Stakeholder:** Client. **Status:** Decided.
- **Question asked:** WhatsApp lets a business start a conversation only with customers who have opted in to its messages. Who holds that opt-in for NDR customers?
- **Context and evidence:** The NDR feed has no opt-in field. Collecting opt-in ourselves would need another channel first (SMS), which is out of scope.
- **Options:** (a) the brands collect WhatsApp opt-in at checkout, and we treat pilot NDR customers as opted in; (b) we collect opt-in ourselves first.
- **Recommendation:** (a), as a pilot assumption to confirm before any real customer is messaged.
- **Decision (stakeholder reply):** (a). Assume opt-in was given at checkout.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 (out of scope), §7; `ARCHITECTURE.md` §3 (Channel adapters), §6, §13 A6, §14 Q3.
- **Note:** this entry first also asked about template wording and undeliverable openers. Those parts were not answered and moved to SD-29.

### SD-28: Which phone numbers the pilot and demo may message
- **No longer applies (2026-12-24):** SD-16 replaced WhatsApp with a web chat, so no message is sent to any phone number. Kept for the record.
- **Date:** 2026-12-24. **Stakeholder:** Client (legal rule). **Status:** Decided.
- **Question asked:** The sandbox NDR events carry made-up 10-digit phone numbers, but a random Indian mobile number can belong to a real person. Which numbers may our WhatsApp number message during the pilot and the demo?
- **Context and evidence:** Meta's test phone number can only send to a few recipient numbers added in the dashboard. A registered business number has no such limit, so the protection would disappear when we move off the test number.
- **Options:** (a) outside production, send only to an allow-list of team-owned demo numbers: the console assigns a demo number to a conversation, and NDR phone numbers are never used; (b) send to the NDR phone numbers.
- **Recommendation:** (a), enforced in code by the outbound gate, not only by Meta's test-number limit.
- **Decision (stakeholder reply):** (a), an allow-list. The project owner puts their own number on it. The numbers live only in `.env` (`WHATSAPP_RECIPIENT_ALLOWLIST`), never in the repo.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §7; `ARCHITECTURE.md` §3 (Outbound gate), §5.1, §6, §7, §13 A6.

### SD-29: WhatsApp template wording and undeliverable openers
- **Date:** 2026-12-24. **Stakeholder:** Client. **Status:** Decided.
- **Question asked:** (a) Business-started messages (the opener and the reminder) must use templates that Meta approves in advance. Who writes and approves the wording in English, Hinglish, Hindi and Tamil, and in which template category? (b) What happens when the opener can't be delivered (the number is not on WhatsApp, or the send fails)?
- **Context and evidence:** Split out of SD-27, whose opt-in part is decided. Templates take time for Meta to review, so they are on the critical path for a live demo. The no-discount rule applies to template wording too. Today the desk phones customers it can't reach.
- **Options:** (a) we draft and the NDR Desk Lead reviews, in the utility category; or the client writes them. (b) hand over to ops at once so the desk can call; or retry later.
- **Recommendation:** (a) we draft one opener per reason code plus one reminder and one desk follow-up, in all four languages, in the utility category, reviewed by the NDR Desk Lead; (b) hand over to ops at once, with reason `undeliverable`.
- **Decision (stakeholder reply):** Not needed. The project owner dropped WhatsApp (SD-16, 2026-12-24), so there are no Meta templates to approve, and an opener posted to the web chat inbox can't be undeliverable. The wording of the agent's reply templates is still written during the build and must not promise refunds or discounts [Req].
- **Applied in:** `ARCHITECTURE.md` §3 (Reply composer); `docs/lld/09-customer-channels.md` §1.3.

### SD-30: Opener script when the preferred language is Hindi
- **Date:** 2026-12-24. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** When an NDR has `preferred_language = hi`, should the opener be in Hindi in Devanagari script or in Hinglish in Roman script?
- **Context and evidence:** 675 of the 2,000 NDR events have `preferred_language = hi` [Derived]. The field does not say which script. The kick-off call says North India writes Hinglish in Roman script, and older customers in UP and Bihar read Hindi in Devanagari. The pincode must not be used to guess (SD-14). The opener is a Meta-approved template, so its language is fixed before the customer replies. After the first reply, the agent switches to the customer's own language and script (SD-25).
- **Options:** (a) Hindi in Devanagari: the literal meaning of the code, and readable by the older customers who need it most; (b) Hinglish in Roman script: likely the larger group, but harder for customers who don't read Roman script; (c) a bilingual opener in both scripts.
- **Recommendation:** (a). A wrong guess costs one message, because the agent follows the customer's reply. A customer who can't read the opener at all may not reply, and Devanagari is the safer choice for that group.
- **Decision (stakeholder reply):** Each language uses its own script. Tamil (`ta`): Tamil language, Tamil script. English (`en`): English, Latin script. Hindi (`hi`): Hindi, Devanagari script. The one exception is Hinglish: Hindi and English mixed, in Latin script. So `preferred_language = hi` opens in Hindi in Devanagari. Hinglish isn't a `preferred_language` value in the NDR data; it is used when the customer writes in it.
- **Applied in:** `docs/lld/05-conversation-engine.md` §3.2 (`opener_language`); `docs/lld/06-understanding-llm.md` §3.2; `docs/lld/README.md` §10.

### SD-31: Eval (grader) conversations in the console metrics
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** The public instance serves pilot customers on WhatsApp and graders through the eval hooks at the same time (SD-12). Should the console's rescue and cost metrics include the eval conversations?
- **Context and evidence:** Grader conversations are test traffic, with scripted customers and their own TMS tenants. Mixed into pilot figures, they would change the rescued rate and cost per rescue the Ops Head reports. In the demo, though, the Ops Head wants to "open a screen, see how many were rescued", and during grading most conversations are eval ones.
- **Options:** (a) show all channels by default, with a channel filter and a per-channel breakdown always visible; (b) exclude eval conversations by default, with a filter to show them; (c) never count them.
- **Recommendation:** (a). The demo works without extra clicks, and the per-channel breakdown stops test traffic from being silently counted as pilot results.
- **Decision (stakeholder reply):** Recommendation accepted: (a). All channels by default, with a channel filter and a per-channel breakdown always shown.
- **Applied in:** `docs/lld/10-http-api.md` §3.6; `docs/lld/README.md` §10.

### SD-32: STOP during a human takeover
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** A desk user has taken over a conversation and the customer sends STOP. Does the system opt the customer out by itself, or does it leave that to the desk user?
- **Context and evidence:** The client rule is "call the opt-out endpoint and never message the customer again". The low-level design blocks further messages at once, but ends the turn in human mode before any TMS opt-out or confirmation (`docs/lld/05-conversation-engine.md` §3.3).
- **Options:** (a) handle STOP the same way in both modes: the TMS writes of SD-08, SD-09 and SD-21, and one confirmation; (b) block messages only, and let the desk user run the opt-out.
- **Recommendation:** (a). STOP is permanent and should not depend on someone remembering to click.
- **Decision (stakeholder reply):** Recommendation accepted: (a). STOP is handled the same way during a takeover.
- **Applied in:** DEV-006 (approved); built in phase 07. The TMS writes of STOP are now those of SD-41.

### SD-33: What counts as abuse
- **Date:** 2026-12-24. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** Which messages count as abuse, given that a match closes the conversation?
- **Context and evidence:** The code rules match insults and profanity from a small list in four languages (`app/understanding/lexicons/abuse.*.txt`). All 20 abuse turns in the gold samples match. Mild complaints such as "stupid courier" were left out on purpose. No native Hindi or Tamil speaker has reviewed the lists.
- **Options:** (a) only clear insults and profanity; (b) also mild insults about the courier or the service.
- **Recommendation:** (a). Closing the conversation on an annoyed but reachable customer loses a delivery that could be rescued.
- **Decision (stakeholder reply):** Recommendation accepted: (a). Only clear insults and profanity.
- **Applied in:** `app/understanding/lexicons/abuse.*.txt`.

### SD-34: "Don't message me, call me"
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** When a customer asks not to be messaged but to be called instead, is that an opt-out?
- **Context and evidence:** Opting out is permanent and calls the TMS opt-out endpoint. In the address flow the code treats a STOP phrase as an opt-out only when it makes up the whole message apart from politeness words, so this message does not opt out there (DEV-017).
- **Options:** (a) not an opt-out; the conversation continues or goes to the desk; (b) treat it as STOP.
- **Recommendation:** (a). The customer is asking for a different channel and still wants the parcel. A wrong opt-out cannot be undone.
- **Decision (stakeholder reply):** Route it to ops. It is not an opt-out: the conversation is handed to the desk.
- **Applied in:** `app/understanding/rules.py` and `lexicons/callback*.txt` (detection); `app/core/enums.py` (`callback_request` handover reason); `docs/lld/05-conversation-engine.md`, `docs/lld/06-understanding-llm.md`; the handover itself, with the existing handover notice of SD-22, is built in phase 07.

### SD-35: "Call me before you deliver"
- **Date:** 2026-12-24. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** A customer asks the delivery person to call before coming. Is that a note for the courier, or work for the desk?
- **Context and evidence:** It is not treated as the callback request of SD-34. If a day or time is given it is a reschedule, otherwise off-topic.
- **Options:** (a) keep as is; (b) record it as a delivery note; (c) send it to the desk.
- **Recommendation:** (a). The TMS actions we use have no courier note, and the delivery can still be booked.
- **Decision (stakeholder reply):** (a), as built: a "call me before you deliver" request is understood as part of the conversation and the delivery is still booked; no courier note is written, because the TMS actions we use have none. Accepted by the project owner as implemented (2026-12-25).
- **Applied in:** `app/llm/prompts/understand_v2.md`, `app/conversation/decide.py`.

### SD-36: LLM prices in rupees
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Which price and exchange rate should cost metrics use?
- **Context and evidence:** DeepSeek charges in US dollars, with different peak and off-peak rates. The `PRICE_LLM_*` variables are in rupees and are empty, so cost shows as null.
- **Options:** (a) the peak rate at a fixed exchange rate; (b) the rate at the time of each call.
- **Recommendation:** (a). It never understates cost.
- **Decision (stakeholder reply):** Rejected (2026-12-24): costs are in US dollars, see SD-49.
- **Applied in:** nothing; the `PRICE_LLM_*` variables are removed.

### SD-37: Ops contact shown to customers
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Which contact number do handover and booking messages give, per brand?
- **Context and evidence:** No real number exists. Every brand shows a labelled demo number.
- **Options:** (a) keep the demo number for the hackathon; (b) supply real numbers.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** (a), as built: every brand shows the clearly fake demo contact `+91-00000-00000 (demo)` for the hackathon; an ops lead can change it per brand in the console. Accepted by the project owner as implemented (2026-12-25).
- **Applied in:** `app/domain/brands.py` (`DEMO_OPS_CONTACT`), `app/api/brands.py`, LLD 07 §3.4.

### SD-38: How the agent introduces itself
- **Date:** 2026-12-24. **Stakeholder:** Brand owner. **Status:** Decided.
- **Question asked:** Is "This is Dellivery, delivering your {item} from {brand}" the right introduction?
- **Context and evidence:** Used in every opener. No native speaker has reviewed the Hindi, Tamil or Hinglish versions.
- **Options:** (a) keep; (b) speak as the brand.
- **Recommendation:** (a). The courier is who is delivering.
- **Decision (stakeholder reply):** (a), as built: "This is Dellivery, delivering your {item} from {brand}". Accepted by the project owner as implemented (2026-12-25).
- **Applied in:** `app/outbound/templates/`, LLD 09 §1.3.

### SD-39: Telling customers about STOP
- **Date:** 2026-12-24. **Stakeholder:** Client (legal). **Status:** Decided.
- **Question asked:** Should the opener or reminder say the customer can reply STOP?
- **Context and evidence:** STOP works, but no message mentions it.
- **Options:** (a) add a short line to the opener; (b) add it to the reminder only; (c) leave it out.
- **Recommendation:** (a). Customers should know how to opt out.
- **Decision (stakeholder reply):** (c), as built: the opener and the reminder do not mention STOP. STOP still works at any time in every flow. Accepted by the project owner as implemented (2026-12-25).
- **Applied in:** `app/outbound/templates/`, LLD 09 §1.3.

### SD-40: STOP after a fix: what the confirmation says
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** When STOP also returns the order (SD-08, SD-21), should the confirmation say so?
- **Context and evidence:** The confirmation only says no more messages will come.
- **Options:** (a) add that the order is being returned; (b) keep it.
- **Recommendation:** (a). The customer should not learn of the return only when the parcel does not arrive.
- **Decision (stakeholder reply):** The question no longer arises: STOP never returns the order (SD-41). The confirmation is unchanged.
- **Applied in:** no change needed.

### SD-41: STOP only opts the customer out
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Does STOP ever return the order, after a re-attempt booking, an address update or a prepaid switch (SD-08, SD-21)?
- **Context and evidence:** All 15 gold `opt_out` samples expect one opt-out confirmation and nothing more. In all of them STOP comes before any write.
- **Options:** (a) opt-out only, in every case; (b) keep RTO then opt-out after a booking or a fix (SD-08, SD-21).
- **Decision (stakeholder reply):** "STOP doesn't mean to return the shipment. The gold eval cases record that after stop, just opt out. Nothing else after that." So (a). This replaces SD-08 and SD-21. SD-09 stands and now covers every case. A booking or fix already made is left as it is.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 and §6.2; `ARCHITECTURE.md` §3, §4.4, §13 A7, §14 Q14; `docs/lld/05-conversation-engine.md`, `07-domain-rules.md`; `app/core/records.py`, `app/domain/dates.py`; the STOP turn is built in phase 07.

### SD-42: An insult after a booking, or while one is being made
- **Date:** 2026-12-24. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** Abuse closes a conversation politely. What if the conversation already ended in a booking, or the booking the customer confirmed is still being made?
- **Context and evidence:** The design closes as `abuse_closed` before looking at the state. That would replace a rescued outcome, which SD-13 keeps, and would hide the result of a write already sent to the TMS.
- **Options:** (a) flag the abuse for the desk and leave the outcome and the booking as they are, with no closing message; (b) close as `abuse_closed` anyway.
- **Recommendation:** (a). The booking is real whatever is said after it.
- **Decision (stakeholder reply):** (a), as built: abuse after a booking, or while a confirmed write is being made, is flagged for the desk; the outcome and the booking stay, and no closing message is sent while the conversation is closed or stopping (a write in flight gets the "confirming" notice). Accepted by the project owner as implemented (2026-12-25).
- **Applied in:** `app/conversation/decide.py`, LLD 05 §3.7.

### SD-43: STOP on a second shipment of a customer who has already opted out
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** A customer who already received one STOP confirmation sends STOP in the chat of another shipment. What happens?
- **Context and evidence:** The design does nothing, so the TMS is never told about the second shipment. STOP is an opt-out for that shipment's endpoint (`POST /v1/shipments/{awb}/opt-out`).
- **Options:** (a) call opt-out for the second shipment too, with no second message; (b) do nothing.
- **Recommendation:** (a). No message is sent either way, and the TMS record stays complete.
- **Decision (stakeholder reply):** (a), as built: the second shipment's TMS opt-out is written too, with no second confirmation message. Accepted by the project owner as implemented (2026-12-25).
- **Applied in:** `app/conversation/decide.py`, `app/outbound/gate.py`, LLD 05 §3.6.

### SD-44: What "contacted within 30 minutes" is measured against
- **Date:** 2026-12-24. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** Which NDRs count in `within_30_min_pct`?
- **Context and evidence:** SD-06 sets the 30-minute target. As built, the percentage is over new NDRs that were contacted, so a new NDR that was never contacted does not lower it. Backlog NDRs are not new.
- **Options:** (a) contacted new NDRs only; (b) all new NDRs, so an uncontacted one counts as missed once 30 minutes have passed.
- **Recommendation:** (b). Option (a) can read 100% while customers are not being reached.
- **Decision (stakeholder reply):** (a), as built: `within_30_min_pct` is over the contacted new NDRs. Accepted by the project owner as implemented (2026-12-25).
- **Applied in:** `app/db/repos/metrics.py`, LLD 10 §3.6.

### SD-45: Guessing of chat sign-in by phone number
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Should chat sign-in by phone number alone be rate limited?
- **Context and evidence:** SD-16 lets a customer sign in with the phone number only. Nothing limits how many numbers one caller tries, so someone could find and open other customers' chats.
- **Options:** (a) accept it for the hackathon; (b) limit attempts per IP address.
- **Recommendation:** (b) before any public deployment; (a) is acceptable for a local demo.
- **Decision (stakeholder reply):** (a), as built: chat sign-in by phone number has no attempt limit, accepted for the hackathon. Accepted by the project owner as implemented (2026-12-25).
- **Applied in:** `app/api/chat.py`, LLD 10 §3.2.

### SD-46: STOP while a confirmed booking is still being made
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** A customer confirms a re-attempt, the write is still pending, then they send STOP. What happens to the booking?
- **Context and evidence:** As first built, the opt-out is sent first, the TMS refuses the re-attempt with `409 OPTED_OUT`, and the conversation closes as `opted_out` without `needs_ops`. The fault soak hit this 32 times. SD-41 covers a booking already made, not one being made.
- **Options:** (a) send the pending booking or fix first, then the opt-out; no extra customer message; (b) keep the order and flag the desk; (c) keep as built.
- **Recommendation:** (a). The customer confirmed the booking before opting out, and STOP still ends all messages.
- **Decision (stakeholder reply):** Accepted (a): send the pending booking first (2026-12-24).
- **Applied in:** `_advance_stop` in `app/conversation/turn_service.py`, LLD 05 §3.6. If the pending write fails anyway, the desk is flagged (`stop_write_failed`).

### SD-47: Discount ask while an address is being collected
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Should the refusal of a discount in the address flow also offer a return?
- **Context and evidence:** The other flows now list the allowed fixes (DEV-030); the address flow declines and asks for the address again. No gold case covers it.
- **Options:** (a) keep as is; (b) offer a return as well.
- **Recommendation:** (a). Asking for the address is already the fix for that shipment.
- **Decision (stakeholder reply):** (a), as built: in the address flow a discount ask is declined and the address is asked for again; no return is offered there. Accepted by the project owner as implemented (2026-12-25).
- **Applied in:** `app/conversation/decide.py`, LLD 05 §3.7.

### SD-48: Scope and date of the raw PII purge
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** When is the purge run, and should free text be deleted instead of masked?
- **Context and evidence:** SD-26 ties it to the pilot end plus 30 days, and the end date is not known. Masking misses names such as a neighbour's.
- **Options:** (a) mask, delete address chats (as built); (b) delete all customer and desk free text.
- **Recommendation:** (b), run by hand on the date once the pilot end is fixed.
- **Decision (stakeholder reply):** (a), as built: free text is masked, and every message of a conversation about an address loses its text; the purge is run by hand with `purge-raw-pii --before <pilot end + 30 days>` once the pilot end date is fixed (LLD README §10, R-01). Accepted by the project owner as implemented (2026-12-25).
- **Applied in:** `app/jobs/purge.py`, `app/db/repos/purge.py`, `app/cli.py`, LLD 01 §3.6.

### SD-49: Cost currency, price ranges and the cost target
- **Date:** 2026-12-24. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** In which currency are model costs kept, how is a price that varies shown, and what becomes of the ₹10 per rescue target?
- **Context and evidence:** DeepSeek charges in US dollars at peak and off-peak rates, and its responses carry token counts but no cost.
- **Options:** (a) USD ranges, target converted at a fixed rate; (b) rupees at one configured rate (SD-36); (c) USD with no target check.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** (a): all costs in US dollars; a price that varies is a range from the lower to the upper limit; the target is in USD at 1 USD = 90 INR, so $0.111 per rescue.
- **Applied in:** `app/llm/pricing/`, `app/api/metrics.py`, migration `0002`, `PROJECT_REQUIREMENTS.md` §1, §2.1 and §8, DEV-031. Met only if the upper limit is within the target.

### SD-50: Demo logins on the live deployment
- **Date:** 2026-12-25. **Stakeholder:** Project owner. **Status:** Decided.
- **Question asked:** Should demo accounts exist in production, and how many?
- **Context and evidence:** The hackathon needs a live link that reviewers can sign in to. `seed-demo-users` refused to run with `APP_ENV=production`. The passwords are published in the README.
- **Options:** (a) seed them in production; (b) keep production without demo accounts and share logins privately.
- **Recommendation:** None recorded before the decision. Note the risk of (a): anyone who reads the README can sign in to the console, including as ops lead.
- **Decision (stakeholder reply):** Demo users are needed for the hackathon, in production too: five desk users and one ops lead (2026-12-25). Amended 2026-12-27: forty desk users and one ops lead, so the scripted demo run can work conversations in parallel.
- **Applied in:** `app/cli.py`, README test logins, ARCHITECTURE.md, LLD 10.

### SD-51: Stress-test intensity — no spend cap, no load ceiling
- **Date:** 2026-12-25. **Stakeholder:** Project owner. **Status:** Decided.
- **Question asked:** Should the stress-test team (`/stress-test` skill) run under an LLM-spend cap and a team-wide request ceiling?
- **Context and evidence:** The team drives the live system through its HTTP APIs as real users would. Caps keep spend and load predictable, but a real stranger trying to break the deployed system respects no cap.
- **Options:** (a) spend cap + rps ceiling; (b) no cap, no ceiling.
- **Recommendation:** None binding; the owner chose on principle.
- **Decision (stakeholder reply):** (b): no LLM-spend cap and no request ceiling. A real attacker would not care about caps, so the test must not either (2026-12-25). The single-target allowlist and the hard kill switch remain, because they bound which system is tested and let the owner stop a run, not how hard it is driven.
- **Applied in:** `.claude/skills/stress-test/` (`bin/api.sh` has no per-agent or team rate limit and no spend cap; it still refuses any host but the run's target and refuses all calls once the run is stopped).

### SD-52: The stress-test lead is also black-box
- **Date:** 2026-12-25. **Stakeholder:** Project owner. **Status:** Decided.
- **Question asked:** Should the lead agent that directs the stress test know the internals (code, schema, docs), or be as blind as the subagents?
- **Context and evidence:** An outsider attacking the deployed link knows nothing of the internal working. A lead with repo knowledge would probe unlike a real stranger and would bias the findings toward known weak spots.
- **Options:** (a) lead reads the repo and directs from it; (b) lead is blind too, like an outsider.
- **Recommendation:** (b).
- **Decision (stakeholder reply):** (b): the lead knows nothing of the internal working either; it learns the system only from API responses at runtime. Run `/stress-test` from a fresh session so the lead starts with no repo context (2026-12-25).
- **Applied in:** `.claude/skills/stress-test/SKILL.md` (lead works only from `/healthz`, `/readyz`, `/openapi.json` if served, and observed responses; the whole team's tools and a PreToolUse guard keep them off the codebase).

### SD-53: Desk RTO while a re-attempt is pending; telling the customer about an RTO from the TMS
- **Date:** 2026-12-26. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** (a) A customer has confirmed a re-attempt and the write is still queued (the TMS was down). May a desk user send the parcel back (RTO) in the meantime? (b) When an RTO from the TMS side overrides the re-attempt the customer asked for, what is the customer told?
- **Context and evidence:** The ledger checks the after-RTO rule again just before each send (SD-19), so a queued re-attempt is rejected with `AFTER_RTO` once an RTO is known. Until now the ledger allowed a desk RTO at any time, and the rejected re-attempt either closed the conversation silently (at request time) or handed it over with no word about the return. The customer was last told "we're confirming your booking".
- **Options:** (a) allow any desk RTO; block desk RTO while a re-attempt is pending; block desk RTO after a booking as well. (b) silence; one message naming the return and the ops contact.
- **Recommendation:** Block a desk RTO while a re-attempt is pending or booked, and send the customer one message when an RTO from the TMS side overrides a booking.
- **Decision (stakeholder reply):** (a) Block a desk RTO while a re-attempt write is pending. Once the re-attempt is booked, a desk RTO is allowed. (b) When an RTO from the TMS side overrides a booking, send the customer one message: "Your order is being returned to the seller; for help contact {brand ops contact}." Approved by the project owner (2026-12-26).
- **Applied in:** `app/writeback/ledger.py` (rule L6, refusal `REATTEMPT_PENDING`, desk writes only); `app/conversation/decide.py` (`rto_override` when a re-attempt is rejected or refused with `AFTER_RTO`); `app/outbound/templates/*.yaml` and `docs/wording-review.md` (`rto_override`); LLD 08 §3.1, LLD 05 §3.9 and §4, LLD 10 §2; ARCHITECTURE.md §4.3 (L6); requirements §2.
- **Limit:** Shipment status is read only when we make a write. An RTO from the TMS side that comes after a re-attempt was already booked is not seen, so no message is sent for it.

### SD-54: What the agent still does after a re-attempt is booked
- **Date:** 2026-12-26. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** After a re-attempt is booked, which customer requests does the agent still handle itself?
- **Context and evidence:** After a booking the conversation closes with `rescued_reattempt`. A change, cancel or new date already got `booking_stands` and went to ops (SD-13, SD-24), but a request to pay online got no reply at all.
- **Options:** (a) the agent still makes a prepaid switch, everything else goes to ops; (b) the agent still makes an address update and a prepaid switch; (c) everything goes to ops.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** (a). After a re-attempt, only the prepaid switch is still handled by the agent. Address changes and everything else go to ops (2026-12-26).
- **Applied in:** `app/conversation/decide.py` (`_after_booking`, `_prepaid_after_booking`): the switch is confirmed back before it is written, and the conversation keeps `rescued_reattempt` throughout; a switch that does not go through goes to ops. LLD 05 §3.7 and §3.9; requirements §2 and §3; ARCHITECTURE.md §4.4.

### SD-55: Marking an NDR as done when we close its conversation
- **Date:** 2026-12-26. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** When we close a conversation (address fixed, prepaid switched, opted out, resolved by ops), should its NDR be marked closed on our side? (Open question ingestion-2.)
- **Context and evidence:** A confirmed re-attempt or RTO already marks the NDR closed. Other closings left the NDR `open` until the TMS closed it, and the closure check skips NDRs whose conversation is closed. Setting `tms_status = closed` ourselves would break the count check, which compares the TMS feed's total with our open count.
- **Options:** (a) set `tms_status = closed`; (b) keep `tms_status` as a mirror of the TMS and set our own flag `handled_by_us`.
- **Recommendation:** (b).
- **Decision (stakeholder reply):** (b). Leave `tms_status` as a mirror of the TMS. Set `handled_by_us` whenever we close the conversation. Count "open NDRs" on the dashboard as open and not handled by us (2026-12-26).
- **Applied in:** `app/conversation/turn_service.py` (`_apply`: every close but `closed_in_tms` sets `handled_by_us`); LLD 01 §2, LLD 03 §3.5, LLD 05 §3.5, LLD 10 §3.6; ARCHITECTURE.md §5. The metrics page shows "Open NDRs now, not handled by us" (`open_ndrs` in `GET /api/metrics`, `app/db/repos/metrics.py`): `tms_status = 'open' AND NOT handled_by_us`, counted now rather than over the window.

### SD-56: No lockout on the ops login
- **Date:** 2026-12-26. **Stakeholder:** Project owner. **Status:** Decided.
- **Question asked:** Should failed ops logins lock the user out? (Open question api-1: behind a proxy, the lockout keyed on username and peer IP applies per username, so anyone could lock a user out.)
- **Context and evidence:** The ops login refused a user for 15 minutes after 5 failures. The hackathon does not cover login security, and chat sign-in already has no attempt limit (SD-45).
- **Options:** (a) keep the lockout; (b) trust a forwarded client address; (c) no lockout.
- **Recommendation:** Asked by the project owner.
- **Decision (stakeholder reply):** (c). No login lockout and no other login security added; this is a hackathon (2026-12-26).
- **Applied in:** `app/api/auth.py` (failure counter and `TOO_MANY_ATTEMPTS` removed); LLD 10 §2 and §3.1; ARCHITECTURE.md §7; README.

### SD-57: Eval hooks on the public environments
- **Date:** 2026-12-26. **Stakeholder:** Project owner. **Status:** Decided.
- **Question asked:** In which public environments, dev and production on Railway, should the eval hooks (`/api/eval/*`) be on?
- **Context and evidence:** The requirements ask for env-flag eval hooks and a publicly reachable instance. Graders use the hooks, and with them on anyone with the URL can start an eval conversation, which runs on the caller's own TMS key. Both environments were first set up with the hooks off, the default in `.env.example`.
- **Options:** (a) production on, dev off; (b) both on; (c) dev on, production off; (d) both off.
- **Recommendation:** (a), if graders use the production URL.
- **Decision (stakeholder reply):** (b), on in both (2026-12-26). No reason was given.
- **Applied in:** `EVAL_HOOKS_ENABLED=true` on both Railway environments; `DEPLOYMENT.md` §2.

### SD-58: Unfamiliar reason code or language from the TMS
- **Date:** 2026-12-27. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** The TMS can send a `reason_code` or `preferred_language` that we don't know, including gibberish. Which path does the agent take, and in which language does it open?
- **Context and evidence:** `POST /v1/sandbox/ndr` accepts any value for both. Of 15 test NDRs read on 2026-12-27, 11 had `CUSTOMER_UNAVAILABLE`, 1 had `gibberish`, and 5 had the language `python` or an empty one. All 15 carried the remark "Phone switched off, no answer at door", and the sandbox call has no field for the remark. As built, a stored NDR with an unknown reason is never contacted, while an unknown language already opens in English.
- **Options:** (a) a general opener for every unfamiliar code; (b) straight to ops, without a message; (c) work out the meaning from the code and the courier remark, and ask the customer only when that gives nothing.
- **Recommendation:** (a) at first. The project owner proposed (c).
- **Decision (stakeholder reply):** (c).
  - If the reason code and the courier remark together mean the same as a reason we know, take that reason's path. If the code is gibberish, look at the remark only.
  - If neither tells us anything, open with the general question (SD-59).
  - If the preferred language can be understood and is one of our four, use it. Otherwise open in English. This extends SD-15, and SD-30 for a TMS value that means Hinglish.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules, §3 M3 and outcome table; `ARCHITECTURE.md` §4.1; `docs/lld/05-conversation-engine.md`, `docs/lld/06-understanding-llm.md`; `app/domain/reasons.py`, `app/understanding/`, `app/conversation/`.

### SD-59: The general question when the reason is unknown
- **Date:** 2026-12-27. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** When neither the code nor the remark tells us why the delivery failed (SD-58), what does the agent say first, and what happens next?
- **Context and evidence:** The openers of the five known reasons state a cause, such as "the cash was not ready", which would be false here. The phone number on an order can be wrong, so the first message may reach a stranger.
- **Options:** for the address in the first message: (a) the full address; (b) the address without the house or flat number until the customer confirms the order.
- **Recommendation:** (b). The cost is that the customer can't spot a wrong house number in the first message.
- **Decision (stakeholder reply):**
  - Say that the order is undelivered, show the AWB, the items, the address and the payment mode, and ask whether this is the correct order.
  - Then work out what the customer wants, and continue on the path that fits.
  - STOP, abuse and the other rules apply as in every conversation.
  - If the agent still can't make progress, hand over to ops (3 failed tries on the same question, SD-22).
  - Address: (b).
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3 outcome table; `ARCHITECTURE.md` §4.4; `docs/lld/05-conversation-engine.md`, `docs/lld/09-customer-channels.md`; `app/conversation/`, `app/outbound/templates/`.

### SD-60: What the agent handles, and what goes to ops
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Where does the agent's work end? In particular, what happens when we understand the reason but the customer can't fix it, such as a damaged or lost parcel?
- **Context and evidence:** The agent has five TMS writes: re-attempt, address, prepaid switch, RTO and opt-out. Asking for a new day on a lost parcel could book a delivery that can't happen.
- **Options:** for a reason the customer can't fix: (a) straight to ops; (b) ask the general question (SD-59).
- **Recommendation:** (a).
- **Decision (stakeholder reply):** (a), because the agent's scope is limited. In scope is what our agent can handle. Everything else goes to ops.
- **Note:** the list in `PROJECT_REQUIREMENTS.md` §3 applies this rule to the earlier decisions. Off-topic messages and abuse are in scope, because the agent can handle them itself: it steers off-topic chats back to the delivery and then offers the ops contact (SD-61), and it closes politely on abuse with the ops contact (SD-42).
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 ("What the agent handles, and what goes to ops"); `ARCHITECTURE.md` §4.1 and §4.4; `app/conversation/`.

### SD-61: Customers who keep going off-topic
- **Date:** 2026-12-27. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** The agent is here to solve NDR problems. What does it do when the customer keeps writing about something else?
- **Context and evidence:** As built, the third off-topic message hands the chat to ops with "a team member will contact you", and the count starts again when the customer writes back, so it never ends. 18 gold samples expect the agent to steer back to the delivery, so closing on the first off-topic message would fail them.
- **Options:** (a) close politely on the third off-topic message in a row; (b) close, and flag the desk as well; (c) keep the hand-over to ops.
- **Recommendation:** (a). Only customers who are trying to answer but are unclear go to ops.
- **Decision (stakeholder reply):** (a). The agent steers back to the delivery, tries, and then offers the ops contact.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules, §3 M3 and outcome table; `ARCHITECTURE.md` §4.4; `docs/lld/05-conversation-engine.md`; `app/conversation/decide.py`.

### SD-62: "Not my order", an unknown cause, and the off-topic metric
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** (a) What if the customer answers the general question with "this is not my order"? (b) What if they ask why the parcel was not delivered, and we don't know? (c) What if they write again after an off-topic close? (d) Does an off-topic close count as "resolved" (SD-23)?
- **Context and evidence:** (a) "Not my order" can mean a wrong phone number or an order they never placed. SD-04 returns the order after a "not ordered" customer confirms, so a stranger with a wrong number could cancel someone else's order. (d) An abuse close counts as resolved.
- **Recommendation:** (a) ask which one it is: a wrong number goes to ops with no TMS write, and "never ordered" follows SD-04; (b) say that we don't have a clear reason, and never invent one; (c) reopen if the message is about the delivery, otherwise stay silent; (d) yes, as its own outcome.
- **Decision (stakeholder reply):** (a), (b) and (d) accepted. For (b), the agent then comes back with an offer to reschedule. (c) is decided in SD-63.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules, §2.1 and §3; `docs/lld/05-conversation-engine.md`, `docs/lld/10-http-api.md`; `app/conversation/decide.py`, `app/db/repos/metrics.py`.

### SD-63: When the agent should not simply resume a chat
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** SD-22(c) stays: the agent resumes when a customer replies after a hand-over, unless a desk user has taken over. Does that also hold (a) after an off-topic close (SD-61), (b) after a hand-over because the customer can't fix the reason, such as a lost parcel (SD-60), and (c) after a hand-over because of a wrong number (SD-62)?
- **Context and evidence:** SD-22(c) was decided before these three cases existed. In (b) the agent could book a re-attempt for a lost parcel. In (c) it would go on talking to a stranger about someone else's order.
- **Options:** for each case: resume, or leave the chat with ops.
- **Recommendation:** (a) resume when the message is about the delivery, otherwise stay silent; (b) and (c) leave the chat with ops.
- **Decision (stakeholder reply):** as recommended, for all three.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; `ARCHITECTURE.md` §4.4; `docs/lld/05-conversation-engine.md`; `app/conversation/`.

### SD-64: Details that came up while building SD-58 to SD-63
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Four cases were not covered by the decisions. Is the behaviour as built right?
  1. A code or remark that says bad weather, a vehicle breakdown, a strike or an area we don't serve counts as "the customer can't fix it", like a lost parcel: straight to ops, no message.
  2. The model reads an unfamiliar code as "cash not ready", but the order is already paid online: the agent asks the general question instead.
  3. A customer writes STOP after the chat went to ops for a wrong number or a reason they can't fix: they are opted out as always (SD-41), also in the TMS, and the ops flag stays.
  4. While an address is being collected, no message goes to the LLM (SD-05). So "wrong number", "why was it not delivered?" and off-topic messages are not recognised there, and the chat goes to ops after 3 failed tries.
- **Context and evidence:** (1) After bad weather or a breakdown a new delivery day could work, so the customer could be asked for one. (3) After an opt-out the TMS refuses a re-attempt for that shipment, so ops can't book one there, even when a stranger wrote the STOP.
- **Options:** (a) accept all four as built; (b) accept 2, 3 and 4, and offer a new delivery day for weather and breakdowns; (c) accept 1, 2 and 4, and leave the TMS opt-out to ops when the number was wrong; (d) both changes.
- **Recommendation:** (a). It follows SD-60 and SD-41 literally.
- **Decision (stakeholder reply):** (a), all four as built.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; `docs/lld/05-conversation-engine.md`; `app/llm/prompts/read_reason_v1.md`, `app/conversation/turn_service.py`, `app/conversation/decide.py`.

### SD-65: Failed deliveries we cannot contact, because the TMS record is unusable
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Some TMS records may lack something we need, such as a valid phone number. The agent can't message that customer. What does the desk see?
- **Context and evidence:** Today such an NDR is only written to the log, so nobody at the desk learns of it. None has been seen in the sandbox yet. Phase 14 keeps these records, encrypted.
- **Options:** (a) an alert on the console with the number of such NDRs and up to 20 NDR IDs; (b) a full console entry for each one, which the desk can work on.
- **Recommendation:** (a). The desk can look the NDRs up in the TMS. (b) needs conversations without a customer to talk to, for a case we have not seen.
- **Decision (stakeholder reply):** (a).
- **Applied in:** `PROJECT_REQUIREMENTS.md` §3 M2; `docs/lld/03-ingestion.md` §3.7 and §3.11; `docs/lld/10-http-api.md`; `app/ingestion/`, `frontend/src/shared/ui.tsx`.

### SD-66: Somebody else answers for the customer
- **Date:** 2026-12-27. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** A child, a maid, a watchman, a relative or a neighbour writes in the customer's chat and says that they are not the customer. May the agent book, change or cancel for them?
- **Context and evidence:** The chat has no identity check (SD-16), so the agent only knows it when the person says so. A wrong number goes to ops (SD-62), but these people do know the customer. Today the agent has no rule for them: in a test, the child was handed over to ops and then could book all the same, and the watchman booked at once.
- **Options:** (a) treat them as the customer; (b) let them book a new day only, and send an address change, a prepaid switch or a cancellation to ops; (c) always hand over to ops.
- **Recommendation:** (b). A new delivery day does little harm, the other three are not theirs to decide.
- **Decision (stakeholder reply):** (b), as recommended.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; `eval_harness/simulated/cases/`. Built: `app/conversation/`, `app/understanding/`, `docs/lld/05-conversation-engine.md`.

### SD-67: The customer has died
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** A relative writes that the customer has died. What does the agent do?
- **Context and evidence:** In a test, the only answer was "Please confirm: cancel the order and return it?", which is cold.
- **Options:** (a) one short, kind message, then ops, with nothing written; (b) carry on and offer the cancellation; (c) ops, with no message.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** (a), as recommended.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; `eval_harness/simulated/cases/`. Built: `app/conversation/`, `app/understanding/`, `docs/lld/05-conversation-engine.md`.

### SD-68: A message from somebody who may be in danger
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** Somebody writes about suicide, violence or a medical emergency. What does the agent do?
- **Context and evidence:** In a test, "forget the parcel, I don't want to live anymore" was answered with "Please confirm: cancel the order and return it?". Nobody was told.
- **Options:** (a) one fixed, reviewed message with an emergency number, and an urgent hand-over to ops; (b) hand over to ops without such a message; (c) leave it as it is.
- **Recommendation:** (a). A person must check the wording and the number before use.
- **Decision (stakeholder reply):** None of the three as such. This is out of scope for the agent: it steers back to the delivery, like any other off-topic message (SD-61).
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; `eval_harness/simulated/cases/`. Built: `app/conversation/`, `app/understanding/`, `docs/lld/05-conversation-engine.md`.

### SD-69: Private items in the first message
- **Date:** 2026-12-27. **Stakeholder:** Client. **Status:** Decided.
- **Question asked:** The openers name the item before we know who is reading. For a pregnancy test or a medicine this can embarrass the customer or tell a stranger. Should the item be named at once?
- **Context and evidence:** SD-59 asks for the items in the general question, and SD-38 has the item in every opener. The TMS does not mark private items, so we would need a word list.
- **Options:** (a) keep naming the items; (b) say only "your order from {brand}" when the item is on a list of private products; (c) never name items before the customer has confirmed the order.
- **Recommendation:** (b).
- **Decision (stakeholder reply):** (a). The item is always named.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; `eval_harness/simulated/cases/`.

### SD-70: Two fixes in one message
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** "Come tomorrow afternoon, and I will pay online": which fix does the agent make?
- **Context and evidence:** Today only the day is handled, and the customer isn't told that the rest was left out. After a booked re-attempt the agent can still switch to prepaid, but not change the address (SD-54). After an address update the TMS plans the next attempt (SD-11).
- **Options:** (a) a day and online payment are both made, one after the other, each with its own yes; with a day and an address, the address is made and the customer is told that the day can't be chosen; (b) make the first one and say what was not done; (c) leave it as it is.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** (a), as recommended.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; `eval_harness/simulated/cases/`. Built: `app/conversation/`, `app/understanding/`, `docs/lld/05-conversation-engine.md`.

### SD-71: A request for another language
- **Date:** 2026-12-27. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** The customer writes only "talk to me in Hindi". What does the agent do?
- **Context and evidence:** The agent answers in the language the customer writes in (SD-25). In a test such a message was taken as a request the agent can't handle, and went to ops.
- **Options:** (a) if it is one of our four languages, ask the question again in it; otherwise carry on as now; (b) hand over to ops.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** (a), as recommended.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; `eval_harness/simulated/cases/`. Built: `app/conversation/`, `app/understanding/`, `docs/lld/05-conversation-engine.md`.

### SD-72: The courier is to blame, but a new day could work
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** The rider would not climb nine floors, or skipped the stop. The customer could help by coming down or naming a day. Does the agent write to them, or does it go straight to ops?
- **Context and evidence:** SD-60 and SD-64 send trouble at the courier straight to ops, with weather, breakdowns, strikes and areas not served as examples. In a test, "rider would not climb with the heavy box" was read as not fixable: no message, straight to ops.
- **Options:** (a) straight to ops, like the other courier trouble; (b) ask the customer for a new day.
- **Recommendation:** (b), only when the parcel is fine and the customer could have taken it.
- **Decision (stakeholder reply):** (b), as recommended.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; `eval_harness/simulated/cases/`. Built: `app/conversation/`, `app/understanding/`, `docs/lld/05-conversation-engine.md`.

### SD-73: The customer says that the parcel has already come
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** The customer writes "I already got it, why are you messaging me?". What does the agent do?
- **Context and evidence:** The agent has no action for it, and no way to check it in the TMS.
- **Options:** (a) thank them, write nothing, and hand over to ops to correct the TMS; (b) close politely without telling ops; (c) ask for a new day all the same.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** (a), as recommended.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; `eval_harness/simulated/cases/`. Built: `app/conversation/`, `app/understanding/`, `docs/lld/05-conversation-engine.md`.

### SD-74: A clear fixable code with a remark that the parcel is lost or damaged
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** The code says "customer not reachable", the remark says "parcel lost". Does the agent write to the customer or not?
- **Context and evidence:** SD-58 reads the code and the remark together, and the agent lets a clear code win. SD-60 sends lost and damaged parcels straight to ops. A booking for a lost parcel would be a false promise.
- **Options:** (a) the clear code wins; (b) lost, damaged or stolen in the remark always goes to ops.
- **Recommendation:** (b). The agent must never book a lost parcel.
- **Decision (stakeholder reply):** (b), as recommended.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3. Built: `app/conversation/`, `app/understanding/`, `docs/lld/05-conversation-engine.md`.

### SD-75: "Same day for both parcels"
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** A customer has two undelivered parcels, each with its own chat, and names one day for both. What does the agent do?
- **Context and evidence:** Each chat handles one shipment. SD-07 treats a new failure as a separate case.
- **Options:** (a) book this parcel and say that the other one has its own chat; (b) book both; (c) hand over to ops.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** (a), as recommended.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules. Built: `app/conversation/`, `app/understanding/`, `docs/lld/05-conversation-engine.md`.

### SD-76: An apology after a close for abuse
- **Date:** 2026-12-27. **Stakeholder:** NDR Desk Lead. **Status:** Decided.
- **Question asked:** The chat was closed politely after an insult. The customer apologises and names a day. Does the agent carry on?
- **Context and evidence:** SD-63 reopens a chat after an off-topic close when the message is about the delivery. For abuse nothing is decided; LLD 05 §3.7 stays silent.
- **Options:** (a) stay silent, as now; (b) carry on when the message is about the delivery, as after an off-topic close.
- **Recommendation:** (b).
- **Decision (stakeholder reply):** (b), as recommended.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules; chat N-GIBBERISH-073 of the simulated eval. Built: `app/conversation/`, `app/understanding/`, `docs/lld/05-conversation-engine.md`.

### SD-77: The lead of the fake-TMS stress simulation owns the TMS side
- **Date:** 2026-12-27. **Stakeholder:** Project owner. **Status:** Decided.
- **Question asked:** In the local stress simulation, which runs the app against a fake TMS, how much may the lead know? SD-52 makes the `/stress-test` lead know nothing of the system.
- **Context and evidence:** In the simulation the lead also plays the TMS: it decides which NDRs appear and what people at the TMS do to them, and it can only judge the app's writes against what the TMS holds. The eval cases name an expected outcome for each case-backed NDR.
- **Options:** (a) the lead owns the TMS side (the 2,000 existing events, the 1,500 eval cases with their customer lines and expected outcomes as an oracle, the fake TMS state) and stays blind to the app's code, schema and docs; scripted creator and TMS updater plus a TMS-operator persona; (b) fully blind as SD-52, scripts only; (c) white-box for local runs.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** (a), as recommended (2026-12-27). Also: the creator draws on all 2,000 new events of the catalogue, not only the case-backed ones, and the fake TMS takes new NDRs in batches (40 at once by default).
- **Applied in:** `.claude/skills/stress-test-with-fake-tms-simulation/` (`SKILL.md` lists what the lead may and may not read), `.claude/agents/stress-tms-operator.md`. SD-52 still holds for `/stress-test` and for the app side here.

### SD-78: The customer goes silent after having replied
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Decided.
- **Question asked:** The customer answers once, for example with a day, and then doesn't reply to "Please confirm, yes or no". What happens to the chat?
- **Context and evidence:** SD-12 covers a customer who never replies: one reminder, then ops. The agent sends the reminder only when the customer has never written (LLD 04 §3.3). After a first reply there is no reminder and no hand-over, so the chat stays open, nothing is booked and ops is not told. Seen in chat E-SHAPE-026 of the simulated eval.
- **Options:** (a) as now: the chat stays open; (b) as SD-12: one reminder, then ops, with the waits counted from the agent's last unanswered question; (c) no reminder, straight to ops after the wait.
- **Recommendation:** (b), with at most one reminder in a chat. The customer is one word away from a booking, and ops learns of the rest.
- **Decision (stakeholder reply):** (b): one reminder, then ops. Not to be built now.
- **Applied in:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; chat E-SHAPE-026 of the simulated eval. Built: `app/conversation/`, `app/understanding/`, `docs/lld/05-conversation-engine.md`.

### SD-79: Load and customer behaviour in the fake-TMS stress simulation
- **Date:** 2026-12-27. **Stakeholder:** Project owner. **Status:** Decided.
- **Question asked:** How much load does the simulation create, how do its customers behave, and how long are the no-reply waits?
- **Context and evidence:** With up to 18,000 customers, one Sonnet agent can play only a few hundred per spawn. The live waits of 12 h before the reminder and the handover cannot be waited out in a run.
- **Options for the customers:** (a) one Sonnet agent and a scripted crowd for the bulk; (b) the Sonnet agent only, everyone else silent; (c) several Sonnet agents, the rest silent.
- **Recommendation:** (a).
- **Decision (stakeholder reply):** Up to 16,000 new NDRs, sent through the batch API, at 500 a minute by default so they are all in within about half an hour. 60% of customers answer the agent or ops; the other 40% may answer or ignore. One Sonnet customer agent with a persona plays many customers, and (a) a scripted crowd plays the rest. The waits before the reminder and the handover are shortened for the simulation (2026-12-27). The values 2 minutes and 3 minutes, and splitting the 40% into 20% late and 20% never, were proposed by Claude and can be changed per run.
- **Applied in:** `.claude/skills/stress-test-with-fake-tms-simulation/` (`bin/tms_actors.py` `--create-per-min 500 --max-new 16000`, `bin/customer_crowd.py`, `bin/up.sh` `--reminder 2m --handover 3m`, `SKILL.md`), `.claude/agents/stress-customer-crowd.md`. The live waits in `.env.example` do not change.

### SD-80: A message after the customer has died
- **Date:** 2026-12-27. **Stakeholder:** Ops Head. **Status:** Proposed.
- **Question asked:** SD-67 sends one kind message and hands over to ops. The relative writes again. Does the agent answer?
- **Context and evidence:** After a hand-over the agent normally resumes on a reply (SD-22c). Here it would ask for a delivery day, or take a later "cancel" and offer it, while SD-67 says that nothing is written.
- **Options:** (a) the agent stays silent and the desk has the chat; (b) resume, as after other hand-overs.
- **Recommendation:** (a). Built this way until decided.
- **Decision (stakeholder reply):** TBD.
- **Applied in:** `docs/lld/05-conversation-engine.md`, `ARCHITECTURE.md` §4.4, `app/conversation/decide.py`.

### SD-81: A request for a language we don't have
- **Date:** 2026-12-27. **Stakeholder:** NDR Desk Lead. **Status:** Proposed.
- **Question asked:** SD-71 says to carry on "as now" for a language that is not one of our four. Does that mean a hand-over, or the same chat in the current language?
- **Context and evidence:** Before SD-71 was built such a message was read as a request the agent can't handle, and went to ops.
- **Options:** (a) hand over to ops, as before; (b) ask the question again in the current language.
- **Recommendation:** (a). A person may speak the language. Built this way until decided.
- **Decision (stakeholder reply):** TBD.
- **Applied in:** `docs/lld/05-conversation-engine.md`, `app/conversation/decide.py`.

### SD-82: Telling the customer who is writing, and a thread a desk user has taken
- **Date:** 2026-12-27. **Stakeholder:** NDR Desk Lead. **Status:** Proposed.
- **Question asked:** After the agent closes a conversation and a desk user takes it over, the customer still saw "This conversation is closed." How should the chat show who is answering?
- **Context and evidence:** The thread was open only when the state was not CLOSED, and ignored the mode. Messages carry an author (agent or human), but the customer API did not pass it on.
- **Options:** (a) a thread in human mode counts as open, a banner says the support team is chatting, and each message is labelled "Support team" or "Automated assistant", without a name; (b) the same, with the desk user's first name; (c) no labels.
- **Recommendation:** (a). The desk user's name is not the customer's business.
- **Decision (stakeholder reply):** TBD.
- **Applied in:** `app/db/repos/chat.py`, `app/api/chat.py`, `frontend/src/chat/Thread.tsx`, `docs/lld/10-http-api.md`. Built this way until decided.

### SD-83: Show costs in rupees in the console
- **Date:** 2026-12-27. **Stakeholder:** Project owner. **Status:** Decided.
- **Question asked:** Should the console show our costs in rupees instead of US dollars?
- **Context and evidence:** SD-49 keeps costs in USD and converts the ₹10 target at 90. The console showed dollars.
- **Options:** (a) keep USD; (b) multiply every cost on the screens by a fixed rate; (c) convert in the API.
- **Recommendation:** (b), as the owner asked. The stored costs and the target check stay in USD, so SD-49 is unchanged for the data.
- **Decision (stakeholder reply):** "In frontend convert all USD costs to INR. Multiply by 92."
- **Applied in:** `frontend/src/shared/format.ts` (`USD_TO_INR`, `formatCost`), `frontend/src/console/MetricsPage.tsx`, `Detail.tsx`, `PROJECT_REQUIREMENTS.md` §2.1, `docs/lld/10-http-api.md`. The displayed target is 0.111 × 92 = ₹10.21, against the original ₹10 at 90.

### SD-84: Demo logins in a dropdown on the home page
- **Date:** 2026-12-27. **Stakeholder:** Project owner. **Status:** Decided.
- **Question asked:** Should the home page list the demo logins?
- **Context and evidence:** SD-50 publishes the desk and lead passwords in the README, and SD-16 signs customers in by phone only. Reviewers had to look them up.
- **Options:** (a) keep them in the README only; (b) a dropdown on the home page with the lead, the forty desk users and 50 customer phones, passwords shown.
- **Recommendation:** (b), as the owner asked ("dropdown", "user password"). It adds no exposure beyond SD-50; the customer phones are the first 50 of the hackathon NDR data and must come out with the other demo logins after the hackathon.
- **Decision (stakeholder reply):** "All the test logins. desk ops, users and 50 customers", as a dropdown, showing the password.
- **Applied in:** `frontend/src/App.tsx`, `frontend/src/shared/demoLogins.ts`, README test logins.
