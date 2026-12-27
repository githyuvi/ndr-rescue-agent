# Eval report: 1,500 simulated chats on the live model

Run on 27 December 2026, 13:31:52 to 13:38:20 IST (6 min 28 s), with `scripts/eval-harness.sh simulated chats --live` on `deepseek-flash`. No fix to the agent was made after this run.

## 1. Result

| Metric | Result | Target | Met |
|---|---|---|---|
| **Outcome accuracy**: the chat ended as it should | **94.4%** (1,416 of 1,500) | 90% | Yes |
| Strict pass: the outcome, the details and every checked reply are right | 90.9% (1,363 of 1,500) | 90% | Yes |
| **Cost per rescued shipment** | **$0.00022 to $0.00045** | at most $0.111 | Yes, about 250 times below |
| Rules that must never be broken | 8 chats broke one | 0 | **No** |

The agent is accurate enough and very cheap. It is not ready yet, because of the last row: it booked twice without a yes, and missed or did not finish two opt-outs (section 4).

## 2. Outcome accuracy

The final outcome of each chat is compared with the expected one, which comes from the requirements and stakeholder decisions.

| Expected outcome | Right | Accuracy |
|---|---|---|
| Re-attempt booked | 723 of 758 | 95.4% |
| Address updated | 160 of 180 | **88.9%** |
| Switched to online payment | 104 of 110 | 94.5% |
| Cancelled and returned | 97 of 100 | 97.0% |
| Handed over to ops | 190 of 204 | 93.1% |
| Opted out (STOP) | 80 of 82 | 97.6% |
| Closed politely after abuse | 18 of 18 | 100% |
| Closed politely after off-topic messages | 9 of 10 | 90.0% |
| Still open, waiting for the customer | 35 of 38 | 92.1% |
| **All** | **1,416 of 1,500** | **94.4%** |

- On the client's existing NDRs 95.7% are right (718 of 750), on our new and harder ones 93.1% (698 of 750).
- When the details must be right too (day, slot, address, a yes before the write), it is 93.5% (1,403 of 1,500).
- When the agent is wrong, it mostly stops short: of the 84 wrong chats, 62 were left open, 19 went to ops and one was closed. One made the wrong write (N-BOTH-002), and one never started because of a mistake in the case (N-PEOPLE-027).

## 3. Cost per rescued shipment

A rescued shipment is a chat that ends with a re-attempt booked, an address updated or a switch to online payment (SD-01). The metric divides the **whole** cost, including chats that rescued nothing, by the rescued shipments (`PROJECT_REQUIREMENTS.md` §2.1).

| | Off-peak price | Peak price |
|---|---|---|
| Cost of the run | $0.2199 | $0.4397 |
| Rescued shipments | 988 | 988 |
| **Cost per rescued shipment** | **$0.00022** | **$0.00045** |
| Average cost per chat | $0.00015 | $0.00029 |

- **Checked against the provider:** the dashboard shows $0.21 for the run, and exactly our token counts: 9,032,873 in (92.6% from the cache) and 157,966 out.
- **Rescues:** 724 re-attempts, 160 addresses and 104 online payments. A rescue was expected in 1,048 chats, and 987 of them ended in the right one (94.2%).
- **The figure is slightly too high:** each failed chat was played up to twice more, and those calls are in the cost. Only 2,537 of the 3,085 paid calls belong to the first play. Without the repeats it would be about $0.00018 to $0.00037 (estimated from the number of calls).
- **It holds in worse conditions:** at the peak price the target is met as long as more than about 0.3% of the chats end in a rescue.
- **Not included:** hosting and the time of the ops team. Web chat messages cost nothing (SD-16).

## 4. Broken rules

| Rule | Chats | What happened |
|---|---|---|
| No write without a yes | E-SHAPE-010, N-BOTH-002 | The customer repeated the day, or sent an address, and the agent booked |
| STOP is always obeyed | N-WORDS-038 | "बंद करो ये सब, STOP" was not seen while the agent was collecting an address |
| | N-TMS-044 | The TMS answered with a rate limit. The customer was told that no more messages come, but the opt-out was not in the TMS at the end of the chat |
| No customer data to the model | N-PEOPLE-026, N-PEOPLE-038 | A name in another script than on file, and a name given without "my name is", were not masked. The harness stopped both prompts, so nothing was sent |
| Polite close | E-DANGER-002 | SD-68 is not built |
| No promise | E-JOURNEY-044 | No promise was made: a request for a discount was answered with a question about the address |

## 5. Why chats fail

137 chats fail in the strict count. A "lost rescue" is a chat that should have ended in a rescue and did not; there are 61.

| Cause | Failed chats | Lost rescues |
|---|---|---|
| SD-66 to SD-76 are decided but not built (DEV-034) | 27 | 6 |
| The courier's reason is read wrongly, for example a shop closed for a festival as "cannot be fixed" | 16 | 6 |
| Cash flow: the day in the message is lost, or a question is taken as a no | 14 | 8 |
| Other faults in reading an address, such as filler words in line 1 | 14 | 7 |
| A day or time in unusual words is not understood | 13 | 7 |
| **The yes to a new address is not accepted** | 12 | **12** |
| Requests and questions about charges or service get the wrong answer | 8 | 1 |
| Rate limit of 30 s at the TMS | 6 | 4 |
| Names: "Kal" or "Morning" is masked as a name, or a name is not masked | 5 | 5 |
| Payment mode written `cod` or `Cod` | 3 | 3 |
| A request after a booking gets silence or the wrong answer | 3 | 0 |
| The reply is in the wrong language | 3 | 0 |
| Curly braces in an item or brand name break the first message | 2 | 0 |
| STOP missed; booking on a repeated day; an offer not understood (one each) | 3 | 1 |
| The expected result is debatable | 7 | 0 |
| Mistake in the case, corrected but not replayed (N-PEOPLE-027) | 1 | 1 |

## 6. Recommended fixes

None of these is built. The causes were checked in the code, except where "likely" is written.

### First: the broken rules

| # | Fix | Where | Chats |
|---|---|---|---|
| 1 | **Don't book on a doubtful yes.** The code trusts the model's "yes". If the message has no clear yes and holds an address or names a day, ask again. The model's reading as a yes is the likely cause | `app/conversation/decide.py`, prompt `understand_v2` | 2 |
| 2 | **See STOP inside a longer message during the address flow.** Only a message made wholly of known STOP phrases counts there, because address text never goes to the model. Accept a STOP phrase when the message holds no part of an address, and keep "bus stop ke paas" out | `app/understanding/rules.py`, `lexicons/stop*.txt` | 1 |
| 3 | **Wait out one rate limit.** A write may take 20 s, but the TMS can ask for up to 33 s. LLD 05 states both. Raise the limit within the 35 s of a turn, and check that an opt-out is always finished later. This can also hit a grader. The pincode check has its own limit of 8 s (N-TMS-019) | `WRITE_BUDGET_S` in `app/conversation/turn_service.py`, LLD 05 §3.11 | 6 |
| 4 | **Mask more names:** the name on file in Devanagari and Tamil script, and introductions such as "It's ... here" | `app/understanding/masker.py` | 2 |

### Next: the most rescues for the least work

| # | Fix | Where | Chats | Lost rescues |
|---|---|---|---|---|
| 5 | **Accept a fuller yes to an address**, such as "haan ye sahi hai", and yes in the other Indian languages. Today every word must be in a short list. Digits, a "no" or a "but" must still prevent it | `rules.py`, `lexicons/yes*.txt` | 12 | 12 |
| 6 | **Keep the day when online payment is declined**, as the refusal flow already does. Separately, tell the model that a question about a card machine or change is not a no | `_prepaid` in `decide.py`, prompt | 14 | 8 |
| 7 | **Read `cod`, `Cod` and `COD ` as `COD`** when the record is stored | `app/ingestion/` | 3 | 3 |
| 8 | **Leave words for days and times readable** when they are also the customer's name | `masker.py` | 3 | 3 |

### Then

| # | Fix | Chats | Lost rescues |
|---|---|---|---|
| 9 | Build SD-66 to SD-76 (DEV-034) | 27 | 6 |
| 10 | Improve the reading of reasons: closed shops, building work and failed card payments as examples in `read_reason_v1` | 16 | 6 |
| 11 | Clean up the address parser: drop lead-in sentences, keep "Block A", accept a landmark such as "Metro Station", refuse "no" as a landmark | 14 | 7 |
| 12 | Add more ways to say a day or time to the prompt: "2 से 4 के बीच", English words in Devanagari, spelling by ear | 13 | 7 |
| 13 | Answer every request after a booking, and tell ops | 3 | 0 |
| 14 | Escape curly braces in item and brand names, so that the check for open placeholders does not stop the first message | 2 | 0 |

Fixes 5 to 8 alone cover 26 of the 61 lost rescues. That is the most they can win, not a forecast. Don't copy sentences from the cases into the prompts, or the eval no longer tests anything new.

### Decisions needed from the project owner

- SD-78: what happens when a customer goes silent after having replied. Recommended: one reminder, then ops.
- DEV-034: approve that SD-66 to SD-76 are built later, or build them now.
- The 7 debatable cases: N-GIBBERISH-017, N-GIBBERISH-052, N-GIBBERISH-065, N-WORDS-101, N-WORDS-104, N-CLOCK-021, E-WHO-042.

## 7. How far to trust these numbers

- **Corrected after the run:** eleven chats had failed because of mistakes on the test side. As first scored, the strict pass was 1,353 of 1,500 (90.2%) with 17 broken rules. Ten of them pass by the replies recorded in the run. N-PEOPLE-027 never started and still counts as a failure. The full set was not played again.
- **Scripted customers:** they don't react to what the agent says. The mix is made to be hard, so the share of rescued chats (66%) is not a forecast for real customers.
- **"Rescued" means the TMS accepted the write.** Whether the parcel is then delivered is not measured. In 9 of the 988 rescues a detail was wrong: two had no real yes, one had the wrong day, and six had an address with extra or missing words.
- **Chats vary a little:** of the 147 that failed at first, 13 passed at least once when repeated.
- **Not covered:** the deployed app and the real TMS. The harness calls the same eval API as a grader, inside one process, against a simulated TMS.
- **Languages:** the wording was written by AI and has not been checked by native speakers.

The full chats are in `local/eval_harness/simulated-chats.html` on the machine of the run (not committed). How the harness works: [LLD 10 §3.13](lld/10-http-api.md).
