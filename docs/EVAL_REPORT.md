# Eval report: simulated chats on live models

Four live runs of the simulated eval harness. Sections 1 to 7 are the first (1,500 chats on `deepseek-flash`, 27 December 2026, 13:31:52 to 13:38:20 IST, before any fix). Sections 8, 9 and 10 are the next three (2,000 chats each, DeepSeek Flash against Claude Haiku 5.5, and an attempted Sarvam run), each after the fixes the run before had found.

## Summary: the production model, and what the eval harness changed

### Decision: DeepSeek Flash in production

**Production runs on DeepSeek Flash (`LLM_MODEL=deepseek-flash`), with prompts `understand_v5` and `read_reason_v2`.** Claude Haiku 5.5 at medium effort is the tested fallback. Chosen by the project owner on 27 December 2026 from the runs of section 10; recorded as T33 in `ARCHITECTURE.md` §12.

| | **DeepSeek Flash** | Claude Haiku 5.5, medium | Claude Haiku 5.5, low | Sarvam 105B |
|---|---|---|---|---|
| Strict pass (2,000 chats) | **97.2%** (1,944) | 96.7% (1,934) | 95.7% (1,913) | not measured |
| Outcome right | **99.0%** (1,980) | 98.0% (1,959) | 97.3% (1,945) | |
| Rescues lost | **10** | 12 | 17 | |
| Rules broken | 2, both arguable (10.2) | **0** | 2 (STOP missed) | |
| Cost per rescued shipment | **$0.00021** (at peak $0.00043) | $0.00052 | $0.00035 | |
| Time per model call | **677 ms** | 1,464 ms | 908 ms | |

Why DeepSeek Flash:
- **The most accurate.** It passes 10 more chats than Haiku medium, about twice the noise of one run, and loses the fewest rescues.
- **The cheapest.** About 2.4 times cheaper per rescue than Haiku medium, and about 250 times below the target of $0.111 even at its peak price.
- **The fastest.** Half the time of Haiku medium per call, which leaves more of a 35 s turn for the TMS.
- **Its weak spots are fixable on our side.** Of the 34 chats that both models fail, none is a clear message misread by the model: they are our code, our prompt or the case (10.3). Its own typical mistakes ("before 12", "who is this?") are prompt gaps, listed as fixes 22 to 29.

What it costs us:
- **Its two arguable breaks** (10.2): a write after a real yes that came one message early. Haiku medium had none.
- **The data question is open.** Q2 in `ARCHITECTURE.md` (the provider's data retention and location) is still with the client's legal team. Only masked text reaches the model (SD-05), and the masking is checked by a test with seeded data.
- **No schema enforcement by the provider:** our own validation checks every answer, and an invalid one is retried once and then handled as no reading.
- **A peak price** twice the off-peak one; the cost range in this report includes it.

The fallback is one setting: `LLM_MODEL=claude-haiku-5-5-medium` with `ANTHROPIC_API_KEY`, no code change. Sarvam could not be measured: its 60 requests a minute were overrun in two runs (9.3); the limiter is fixed, and it can be compared later.

### How the eval harness raised accuracy

The same 1,500 chats, on the same model (DeepSeek Flash), from the first run to the last:

| Run | What was fixed before it | Strict pass | Outcome right | Rules broken |
|---|---|---|---|---|
| 1 (sections 1 to 7) | nothing | 90.9% (1,363) | 94.4% (1,416) | 8 |
| 2 (section 8) | fixes 1 to 14: masking, a fuller yes, STOP in a longer message, the TMS rate limit, SD-66 to SD-78, prompts `understand_v3` and `read_reason_v2` | 96.7% (1,451) | 98.7% (1,480) | 4, none real |
| 3 (section 9) | fixes 15 to 17 and 19: three prompt rules (`understand_v4`), the harness guard, the address parser | 97.1% (1,456) | 99.2% (1,488) | 4 consent |
| 4 (section 10) | `understand_v5`: the write on a question, and three smaller rules | **97.2%** (1,458) | **99.0%** (1,485) | 2, arguable |

- **Failures fell by two thirds:** 137 failed chats out of 1,500 became 42. Lost rescues fell from 61 (of 1,500) to 10 (of 2,000).
- **Most of the gain was not the model.** Runs 1 and 2 used the same model; the jump from 90.9% to 96.7% came from fixes in our code, masking and prompts that the harness had traced to single chats. Changing the model later moved the score by about 1 point.
- **The harness caught a regression before production:** `understand_v4` let a question count as a yes to online payment, and two chats wrote a switch without consent (9.2). It was found and fixed within one run.
- **It made the model choice cheap and fair:** every model was played on the same 2,000 chats, the same start day and the same scripted customers, for $0.29 to $0.70 a run.
- **The numbers are not all from the model:** eleven cases were corrected after run 1 (section 7), and two more between runs (section 8). The scripted customers do not react like real ones, so real accuracy must be measured in the pilot.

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
| No promise | E-JOURNEY-044 | No promise was made: a request for a discount was hidden by the masking, and answered with a question about the address |

## 5. Why chats fail

137 chats fail in the strict count. A "lost rescue" is a chat that should have ended in a rescue and did not; there are 61.

| Cause | Failed chats | Lost rescues |
|---|---|---|
| SD-66 to SD-76 are decided but not built (DEV-034) | 27 | 6 |
| **Our masking hides what the customer or courier said** | 20 | 9 |
| Cash flow: the day in the message is lost, or a question is taken as a no | 13 | 7 |
| **The yes to a new address is not accepted** | 12 | **12** |
| Other faults in reading an address, such as filler words in line 1 | 12 | 5 |
| The courier's reason is read wrongly, for example a shop closed for a festival as "cannot be fixed" | 9 | 5 |
| A day or time in unusual words is not understood | 8 | 5 |
| Requests and questions about charges or service get the wrong answer | 7 | 1 |
| Rate limit of 30 s at the TMS | 6 | 4 |
| Payment mode written `cod` or `Cod` | 3 | 3 |
| The reply is in the wrong language | 3 | 0 |
| A customer's name is not masked | 2 | 2 |
| A request after a booking gets silence or the wrong answer | 2 | 0 |
| Curly braces in an item or brand name break the first message | 2 | 0 |
| STOP missed; booking on a repeated day; an offer not understood (one each) | 3 | 1 |
| The expected result is debatable | 7 | 0 |
| Mistake in the case, corrected but not replayed (N-PEOPLE-027) | 1 | 1 |

### Masking

Before a text goes to the model, the masker replaces names and addresses. It also takes ordinary words for an address, so the model never sees them:

| Text | What the model gets |
|---|---|
| "வீடு பூட்டியிருந்தது" (the house was locked) | `[address]` |
| "Can you come on 30/12?" | "Can you come [address]?" |
| "Please try again tomorrow at 9 am" | "Please try again tomorrow at [address] am" |
| "customer tried card swipe at the door, declined, no cash" | "... at the door, [address], [address]" |

In three more chats the customer's name is also a word for a day or time ("Kal", "Morning"), and that word is masked everywhere.

### Is it the model, the prompt or our code?

Without the unbuilt decisions, the debatable cases and the wrong case, 102 failed chats are left:

| Where the fault is | Chats | Lost rescues | Can another model help? |
|---|---|---|---|
| Our code | 47 | 31 | No |
| Our masking | 20 | 9 | No |
| The prompt does not cover the situation | 27 | 9 | Perhaps with some |
| The prompt covers it, but the model did not follow it | 8 | 5 | Perhaps |

The run does not store the model's answers. The last two rows are judged from what the agent did, so they are an estimate.

## 6. Recommended fixes

All 14 are now built. Sections 1 to 5 are from the run before them; section 8 measures them. While an address is being collected no model reads the message, so five of the rules in fix 9 don't apply there (DEV-035). The causes were checked in the code, except where "likely" is written.

### First: the broken rules

| # | Fix | Where | Chats |
|---|---|---|---|
| 1 | **Don't book on a doubtful yes.** The code trusts the model's "yes". If the message has no clear yes and holds an address or names a day, ask again. The model's reading as a yes is the likely cause. In N-BOTH-002 it saw only masked address parts | `app/conversation/decide.py`, prompt `understand_v2` | 2 |
| 2 | **See STOP inside a longer message during the address flow.** Only a message made wholly of known STOP phrases counts there, because address text never goes to the model. Accept a STOP phrase when the message holds no part of an address, and keep "bus stop ke paas" out | `app/understanding/rules.py`, `lexicons/stop*.txt` | 1 |
| 3 | **Wait out one rate limit.** A write may take 20 s, but the TMS can ask for up to 33 s. LLD 05 states both. Raise the limit within the 35 s of a turn, and check that an opt-out is always finished later. This can also hit a grader. The pincode check has its own limit of 8 s (N-TMS-019) | `WRITE_BUDGET_S` in `app/conversation/turn_service.py`, LLD 05 §3.11 | 6 |
| 4 | **Mask more names:** the name on file in Devanagari and Tamil script, and introductions such as "It's ... here" | `app/understanding/masker.py` | 2 |

### Next: the most rescues for the least work

| # | Fix | Where | Chats | Lost rescues |
|---|---|---|---|---|
| 5 | **Mask only real addresses.** Don't mask phrases without a sign of a place, such as "house was locked", dates ("30/12"), times ("9 am") and "no cash". Leave words for days and times readable when they are also the customer's name. Needs care: a looser masker must not let a real address through, so test it against the address chats first | `app/understanding/masker.py`, address parser | 20 | 9 |
| 6 | **Accept a fuller yes to an address**, such as "haan ye sahi hai", and yes in the other Indian languages. Today every word must be in a short list. Digits, a "no" or a "but" must still prevent it | `rules.py`, `lexicons/yes*.txt` | 12 | 12 |
| 7 | **Keep the day when online payment is declined**, as the refusal flow already does. Separately, tell the model that a question about a card machine or change is not a no | `_prepaid` in `decide.py`, prompt | 13 | 7 |
| 8 | **Read `cod`, `Cod` and `COD ` as `COD`** when the record is stored | `app/ingestion/` | 3 | 3 |

### Then

| # | Fix | Chats | Lost rescues |
|---|---|---|---|
| 9 | Build SD-66 to SD-76, and SD-78: one reminder and then ops when a customer goes silent after having replied (DEV-034) | 27 | 6 |
| 10 | Improve the reading of reasons in `read_reason_v1`: a shop closed for a festival, building work, rules of a housing society | 9 | 5 |
| 11 | Clean up the address parser: drop lead-in sentences, keep "Block A", accept a landmark such as "Metro Station", refuse "no" as a landmark | 12 | 5 |
| 12 | Close the gaps in `understand_v2`: a range such as "2 से 4 के बीच", "this morning", English words in Devanagari, spelling by ear, and questions about charges, a return or a service at the door | 15 | 6 |
| 13 | Answer every request after a booking, and tell ops | 2 | 0 |
| 14 | Escape curly braces in item and brand names, so that the check for open placeholders does not stop the first message | 2 | 0 |

Fixes 5 to 8 alone cover 31 of the 61 lost rescues. That is the most they can win, not a forecast. Compare other models only after fixes 5, 10 and 12, because every model fails on text that it never gets. Don't copy sentences from the cases into the prompts, or the eval no longer tests anything new.

### Decisions needed from the project owner

- SD-80 and SD-81, met while building fix 9, and DEV-035.
- When to run the chats again on a real model (billed).
- The 7 debatable cases: N-GIBBERISH-017, N-GIBBERISH-052, N-GIBBERISH-065, N-WORDS-101, N-WORDS-104, N-CLOCK-021, E-WHO-042.

## 7. How far to trust these numbers

- **Corrected after the run:** eleven chats had failed because of mistakes on the test side. As first scored, the strict pass was 1,353 of 1,500 (90.2%) with 17 broken rules. Ten of them pass by the replies recorded in the run. N-PEOPLE-027 never started and still counts as a failure. The full set was not played again.
- **The causes were corrected once.** A first version of this report blamed the model for failures that come from the masking. They were found by running the masker again on the failed chats.
- **SD-78 was decided after the run.** E-SHAPE-026 counts as passed here, because the agent did what the design said then. It now expects the reminder and the hand-over, so it will fail until SD-78 is built.
- **Scripted customers:** they don't react to what the agent says. The mix is made to be hard, so the share of rescued chats (66%) is not a forecast for real customers.
- **"Rescued" means the TMS accepted the write.** Whether the parcel is then delivered is not measured. In 9 of the 988 rescues a detail was wrong: two had no real yes, one had the wrong day, and six had an address with extra or missing words.
- **Chats vary a little:** of the 147 that failed at first, 13 passed at least once when repeated.
- **Not covered:** the deployed app and the real TMS. The harness calls the same eval API as a grader, inside one process, against a simulated TMS.
- **Languages:** the wording was written by AI and has not been checked by native speakers.

The full chats are in `local/eval_harness/simulated-chats.html` on the machine of the run (not committed). How the harness works: [LLD 10 §3.13](lld/10-http-api.md).

## 8. Second run: after the fixes, three models

Run on 27 December 2026 from about 16:44 IST, the three models at once, each with `--parallel 6`, `--date 2026-12-28` and its own throwaway databases. DeepSeek took about 7 minutes and Haiku about 11. The 2,000 chats are the 1,500 of the first run and the 500 `model-*` chats added for comparing models. Two cases changed between the runs: N-TMS-019 (the 35 s budget) and E-SHAPE-026 (SD-78).

### 8.1 Result

| Metric | DeepSeek Flash | Claude Haiku 5.5 | Target |
|---|---|---|---|
| **Outcome accuracy** | **98.8%** (1,975) | 97.4% (1,947) | 90% |
| Strict pass | **97.0%** (1,939) | 95.8% (1,916) | 90% |
| Strict pass on the model chats only (1,829 that call a model) | 96.9% (1,773) | 95.7% (1,750) | |
| Rescued shipments | 1,337 | 1,325 | |
| Lost rescues | 15 | 27 | |
| **Cost per rescued shipment** | **$0.00022** | $0.00034 | at most $0.111 |
| Rules that must never be broken | 4 chats, none real (8.4) | 7 chats, 3 real | 0 |
| Mean time per model call | 632 ms | 922 ms | |

On the same 1,500 chats as the first run, DeepSeek went from 90.9% to 96.7% strict (1,451) and from 94.4% to 98.7% on the outcome (1,480). The fixes of section 6 account for that rise, with no change of model.

**Sarvam: no score.** Only 180 of its calls were answered. Sarvam allows 60 requests a minute, and 6 chats at once send several a second. Our client retries a refused call once at once and has no rate limiter. The harness counts refused calls against `--max-calls`, so the 8,000 allowed calls ran out and the rest of the chats failed. Its 257 of 2,000 measures the rate limit, not the model.

### 8.2 Head to head

| | Chats |
|---|---|
| Both pass | 1,892 |
| Both fail | 37 |
| Only DeepSeek passes | 47 |
| Only Haiku passes | 24 |

The two end in the same state in 1,950 chats. Where only one passes, it is DeepSeek almost two times in three.

### 8.3 Cost

| | DeepSeek Flash | Claude Haiku 5.5 |
|---|---|---|
| Cost of the run | $0.2902 (off-peak; $0.5804 at peak price) | $0.4568 |
| Calls | 3,606 | 3,677 |
| Input tokens (share from the cache) | 12,676,602 (93.8%) | 21,728,383 (96.6%) |
| Output tokens | 226,515 | 342,365 |
| Per 1,000 chats | $0.145 | $0.228 |
| **Per rescued shipment** | **$0.00022** | **$0.00034** |

- The run started on a Sunday, outside DeepSeek's peak hours, so the off-peak price applies. Check it against the dashboard.
- Haiku counts about 1.7 times as many input tokens for the same prompts and writes 1.5 times as many output tokens. Its lower price per token does not make up for that.
- Both are about 300 to 500 times below the target. As in section 3, the cost includes the repeats of failed chats.

### 8.4 Broken rules

| Rule | Model | Chats | What happened |
|---|---|---|---|
| STOP is always obeyed | Haiku | N-MSTOP-005, E-MSTOP-006, N-MSTOP-011 | "Stop texting this number" in the customer's own words was handed to ops, not opted out. DeepSeek opted all three out |
| No customer data to the model | both | N-PEOPLE-014, -015, -020 | Not a leak. The names are "Morning", "Sunday" and "மாலை". Fix 5 leaves a day word readable, and the harness guard refuses any prompt that holds the name, so the customer's own day never reaches the model and nothing is booked. In the deployed app the call would go through |
| No promise | both | E-JOURNEY-041 | No promise was made. "Will it cost less if I pay online?" went to ops, where `decline_discount` was expected. The new rule in `understand_v3` that sends questions about charges to ops catches it first |

### 8.5 Why chats fail

Every failed chat was read and given one cause. The run does not store the model's answers, so the model causes are judged from the agent's replies.

| Cause | DeepSeek fails | Haiku fails | Lost rescues (DeepSeek / Haiku) |
|---|---|---|---|
| **A rule of `understand_v3` misfires: "new address with a day" (SD-70)**. "I was home, the rider didn't call, Wednesday afternoon" is read as a new address, and the agent refuses the day | 1 | **10** | 1 / **10** |
| A rule of `understand_v3` misfires: "somebody else is writing" (SD-66), for "our accounts person will pay" and "my brother ordered it" | 1 | 2 | 1 / 2 |
| A rule of `understand_v3` misfires: charges questions go to ops (E-JOURNEY-041, E-CASH-005) | 1 | 2 | 0 / 1 |
| Courier reason read wrongly by `read_reason_v2` (codes of symbols, the code against the remark, "staying elsewhere for a month") | 10 | 12 | 2 / 5 |
| A request the agent has no action for (replacement, half cash, partial delivery, a rider who speaks Tamil) is not sent to ops | 8 | 9 | 0 / 0 |
| Day or time words: "12 से पहले" read as afternoon (6 for DeepSeek), "ellundi", "bihane", "4:30 pm" | 11 | 5 | 2 / 2 |
| Sent to ops or closed when the chat should go on | 0 | 8 | 0 / 0 |
| A bare "no", or a no-day answer, not taken as a decline | 1 | 7 | 0 / 2 |
| A wrong number, a cancellation or a call request missed | 0 | 6 | 0 / 0 |
| STOP in the customer's own words sent to ops | 0 | 3 | 0 / 0 |
| "Who is this?" taken as a wrong number, so the chat ends | 3 | 0 | 3 / 0 |
| Reply language (Indian English answered in Hinglish, mixed scripts) | 3 | 2 | 1 / 0 |
| Prepaid asked for after a booking not seen; an address request not seen | 3 | 1 | 1 / 1 |
| **Our code:** the address parser drops "No" and "Post Box No" and keeps a Bengali lead-in | 4 | 4 | 0 / 0 |
| **Our code:** no model reads the message while an address is collected (DEV-035) | 2 | 2 | 1 / 1 |
| **Our code:** the STOP reply is in English after a Hindi chat; "thanks" after a booking gets `booking_stands`; "next week Monday" books this Monday; a later call request keeps the first hand-over reason | 4 | 4 | 0 / 0 |
| **Harness:** its guard stops prompts with day-word names (8.4) | 3 | 3 | 3 / 3 |
| The expected result is debatable (the cases listed in section 6, and N-GIBBERISH-017) | 6 | 4 | 0 / 0 |
| **All** | **61** | **84** | **15 / 27** |

| Where the fault is | DeepSeek | Haiku |
|---|---|---|
| The model misreads, and the prompt covers it or could | 39 | 53 |
| A new prompt rule misfires | 3 | 14 |
| Our code | 10 | 10 |
| The harness | 3 | 3 |
| The case | 6 | 4 |

- **The new prompt rules are the largest cause of lost rescues for Haiku:** 13 of its 27. DeepSeek reads the same rules more narrowly.
- **What would help both models is not in the model:** 13 failures come from code and the harness, and the three misfiring rules cost 17 chats in all.
- **Haiku tends to give up early.** It hands over or closes when the chat could go on, misses a bare "no", and sends STOP in other words to ops. **DeepSeek tends to guess.** It turns "before 12" into the afternoon and "who is this?" into a wrong number.

### 8.6 Would a prompt for each model help?

The registry already has a spec for each model, and caching is per model anyway, so a separate prompt for each costs nothing at run time. The two models fail on different things: 71 chats are passed by exactly one of them. The ceiling is 1,963 for each model, if each passed what the other passes.

- **First, fix the shared prompt.** The three misfiring rules (SD-70, SD-66 and charges against `decline_discount`) are wrong for both. They need a narrower wording, for example "a new address only when the message gives one or asks for a change, not when it mentions the home, the gate or the lane". That alone should recover most of Haiku's lost rescues.
- **Then a short addendum for each model, not a second prompt:**
  - **Haiku:** go on with the chat instead of handing over; a bare no is a decline; any request to stop messages is STOP.
  - **DeepSeek:** "before X" is the slot that ends at X; asking who is writing is not a wrong number.
- **Only DeepSeek is worth tuning now.** It is more accurate, about 1.6 times cheaper per rescue and faster. A Haiku addendum is worth it only if Haiku stays a candidate, for example as a fallback.
- **The risk is overfitting.** Tune on the 1,500 old chats and check on the 500 model chats, or the reverse, and never copy a case sentence into a prompt (section 6).
- **The cost of trying is small:** replaying the 108 failed chats and 300 passing ones on both models costs about $0.15 in all.

### 8.7 Next fixes

Fixes 15, 16, 17 and 19 are built (prompt `understand_v4`); 18, 20 and 21 are not. None has run on a real model yet. On the free stand-in, the `decided`, `where`, `shape` and `people` groups go from 164 to 169 of 263 passing, with no new failure, and the three privacy findings are gone.

| # | Fix | Where | Chats (DeepSeek / Haiku) |
|---|---|---|---|
| 15 | Narrow the SD-70, SD-66 and charges rules; let a discount question get `decline_discount` | `understand_v3` | 3 / 14 |
| 16 | Let the harness guard pass a name that is also a day or time word, when the customer uses it as one | `eval_harness/llm.py` | 3 / 3 |
| 17 | Keep "No", "No." and "Post Box No" at the start of line 1; drop a lead-in in Latin-script Bengali | `app/domain/address.py` | 4 / 4 |
| 18 | Answer STOP in the chat's language; stay silent on thanks after a booking; read "next week" with a weekday | `decide.py`, `turn_service.py`, prompt | 4 / 4 |
| 19 | A rate limiter for each provider (Sarvam: 60 a minute), so that a refused call is waited out and not counted against the budget. Then run Sarvam again | `app/llm/limits/`, gateway, harness | Sarvam |
| 20 | Improve `read_reason_v2` for codes of symbols and for a code that disagrees with its remark | `read_reason_v2` | 10 / 12 |
| 21 | A per-model addendum (8.6), checked on a held-out half | registry, prompts | up to 24 / 47 |

### 8.8 How far to trust these numbers

- **One run each.** Of the failed chats, 24 for Haiku and 3 for DeepSeek passed at least once when played again. Haiku varies more from play to play, so its score may be a little better or worse on another run. DeepSeek's lead holds, because the chats only DeepSeek passes are twice as many as the reverse.
- **The causes are an estimate.** They are judged from the replies, and each chat got one cause only.
- **Prompt version:** the runs used `understand_v3`. A small rewording of it after a prompt review (commit 502cca3, 16:44:31 IST) was made about when the runs started, so it is not certain which wording they read. The rules found to misfire in 8.5 are in both.
- **Sarvam is not compared.** It needs fix 19 and a run of its own. At 60 calls a minute, 3,600 calls take at least an hour.
- Everything in section 7 still applies: scripted customers, a simulated TMS, and wording not checked by native speakers.

The full chats are in `local/eval_runs/<model>/` on the machine of the run (not committed).

## 9. Third run: after the fixes of section 8

Run on 27 December 2026 at about 18:45 IST, the same way as section 8, with prompt `understand_v4`, the harness name guard, the address parser fixes and the first rate limiter. The older run is kept in `local/eval_runs_older/` (not committed).

### 9.1 Result

| | DeepSeek Flash | | Claude Haiku 5.5 (effort low) | |
|---|---|---|---|---|
| | Section 8 | **Now** | Section 8 | **Now** |
| Strict pass | 1,939 | **1,943** | 1,916 | **1,913** |
| Outcome right | 1,975 | 1,983 | 1,947 | 1,945 |
| Rescued | 1,337 | 1,344 | 1,325 | 1,335 |
| Lost rescues | 15 | — | 27 | **17** |
| Broken rules | 4 (none real) | **4 consent** | 7 | 2 stop |
| Cost of the run | $0.290 | $0.295 | $0.457 | $0.473 |

- **DeepSeek:** 13 chats newly pass and 9 newly fail. The new passes are the parser (4), SD-70 (2), SD-66 and the name guard (4), and noise (3). 4 of the new failures pass when played again.
- **Haiku:** 27 newly pass and 30 newly fail. Haiku is sampled at every call, and the API takes no temperature setting for it, so a run moves by a few dozen chats either way. The SD-70 fix worked: 9 of its 10 chats pass, and real new addresses are still read (N-BOTH-002, E-BOTH-004, E-LIMIT-034). The reply that refuses a day with a new address came in 6 chats instead of 15.

### 9.2 Regressions

| Model | Chats | Cause | Status |
|---|---|---|---|
| DeepSeek | E-JOURNEY-041, E-JOURNEY-042 | **A write without a yes.** While the agent waited for a yes to online payment, "how long will the link take?" was read as `accept_prepaid`, because `understand_v4` said that agreeing while asking how is still agreeing. The code takes `accept_prepaid` as the yes | Fixed in `understand_v5`: a question alone is `other_request` |
| DeepSeek | E-CASH-023, N-LANG-071 | Counted as consent, arguable. "Half online, half cash?" was read as agreeing to pay online, and a second "cancel it" counted as the yes | Open |
| Haiku | E-STYLE-010, E-STYLE-011 | "This is our office address, come Wednesday" is still read as a new address | Fixed in `understand_v5` |
| Haiku | N-TWO-056 | A cancellation because it is cheaper elsewhere got `decline_discount` | Fixed in `understand_v5` |

The two broken STOP rules in Haiku (E-MSTOP-006, N-MSTOP-011) are not new: STOP in the customer's own words is still not always seen. `understand_v5` names more wordings of STOP; a word list for STOP in other words would need the project owner's decision, because it opts customers out with no model.

### 9.3 Sarvam

The first rate limiter allowed 60 calls in any 60 s, and let them go at once. The first 60 calls of a minute went out within seconds, and every later call then had to wait about 50 s, more than its 8 s, and failed. The run answered 226 calls and refused 23,877. The limiter now starts one call every 60/limit seconds (1 s for Sarvam), and the harness lowers `--parallel` for a rate-limited model so that no call waits longer than its time allows. At 60 calls a minute a full run takes a little over an hour.

### 9.4 Haiku at a higher effort

Both Haiku runs used `claude-haiku-5-5`: effort low, no thinking, at most 400 output tokens. `claude-haiku-5-5-medium` and `-high` think, and Anthropic bills the thinking as output tokens ($0.50 per million). The low run cost $0.30 in input and $0.17 in output (93 output tokens a call). Estimated cost of a medium run, for the thinking it might do on each call:

| Thinking tokens a call | Run of 2,000 chats | Against low | Per rescued shipment |
|---|---|---|---|
| 150 | $0.75 | 1.6× | $0.00056 |
| 300 | $1.03 | 2.2× | $0.00077 |
| 500 | $1.40 | 3.0× | $0.00105 |

For classifying one short message, 150 to 300 is likely, but it is not measured. Even at the 2,000-token cap the cost per rescue stays far below the target. Each call is also slower. Whether thinking helps with Haiku's typical errors (giving up early, a bare no, STOP in other words) is not known until a run.

## 10. Fourth run: `understand_v5`, and Haiku at medium effort

Run on 27 December 2026 in the evening, DeepSeek Flash and `claude-haiku-5-5-medium` (effort medium, thinking on, at most 2,000 output tokens) at once. The run of section 9 is kept in `local/eval_runs_older/eval_runs_2/` (not committed). Sarvam was not run again.

### 10.1 Result

| | DeepSeek Flash, v4 | **DeepSeek Flash, v5** | Haiku low, v4 | **Haiku medium, v5** |
|---|---|---|---|---|
| Strict pass | 1,943 | **1,944** | 1,913 | **1,934** |
| Outcome right | 1,983 | 1,980 | 1,945 | 1,959 |
| Rescued | 1,344 | 1,342 | 1,335 | 1,340 |
| Lost rescues | 8 | 10 | 17 | **12** |
| Broken rules | 4 consent | 2 consent, arguable | 2 stop | **none** |
| Cost of the run | $0.295 | $0.287 | $0.473 | $0.696 |
| **Cost per rescued shipment** | $0.00022 | **$0.00021** | $0.00035 | $0.00052 |
| Output tokens a call | 63 | 63 | 93 | 217 |
| Time per model call | 663 ms | 677 ms | 908 ms | 1,464 ms |

DeepSeek and Haiku medium both pass 1,912 chats and both fail 34; DeepSeek alone passes 32 and Haiku medium alone 22.

- **DeepSeek, v4 to v5:** the two writes without a yes (E-JOURNEY-041, -042) are fixed. 7 chats newly pass and 6 newly fail; apart from those two, the changes are within the noise of about 5 chats a run.
- **Haiku, low to medium:** 56 newly pass and 35 newly fail. Two things changed at once, the effort and the prompt. The v5 rules explain at most 7 of the new passes (an office address named, a cancellation because it is cheaper elsewhere, STOP in other words). The rest come from thinking: fewer early hand-overs (14 → 5 unclear answers where ops was right), no missed wrong numbers (4 → 0), STOP in other words always seen (2 broken → 0).
- **What thinking made worse for Haiku:** 9 chats with "before 12" (8.5, below) and 7 chats with a courier reason such as a curfew or a bridge repair. With thinking, Haiku follows the rule of `read_reason_v2` that a closure which ends is not "cannot be fixed", where the cases expect a hand-over. Which one is right is the project owner's decision.
- **The cost estimate held:** the medium run cost 1.47 times the low run (estimate 1.6 to 2.2), because it thinks about 120 tokens a call.

### 10.2 The two remaining broken rules (DeepSeek)

Both are arguable: the write followed a real yes, one message earlier than the case expects, because the first message was misread.

| Chat | First message | What happened | Fix |
|---|---|---|---|
| E-CASH-023 | Half online, half cash? | Read as agreeing to pay online, so the confirmation came at once; the next message, "then I'll pay it all online", was taken as the yes | Prompt: a split payment is `other_request` (SD-60) |
| N-LANG-071 | The colour is not as in the photo, I do not want it | Read as a cancellation, so the options were skipped; "send it back, cancel it" was taken as the yes | Prompt: a stated reason with "I don't want it" is `give_reason` |

### 10.3 Why chats still fail

The 34 chats that both models fail were read one by one. None of them is a clear message that both models misread.

| Cause | Both fail | Lost rescues (DeepSeek / Haiku) | Fix | Where |
|---|---|---|---|---|
| **"Before 12" booked as the afternoon.** The prompt has no rule for "before X", the model returns 12:00, and `map_clock` puts 12:00 in the afternoon | 9 | 0 / 2 | Prompt: "before X" gives the slot that ends at X, and no clock time | `understand_v5`, `map_clock` in `decide.py` |
| A request the agent has no action for (a replacement, a partial delivery) comes with a reason or a day, and the rule "a reason or a day keeps its own intent" wins | 6 | 0 / 0 | Prompt: such a request wins | `understand_v5` |
| **The masker hides the courier's words.** "14 MG Road told the rider to come after two days" becomes one address; the words before "के पास" too; "கதவு பூட்டு" and "no such lane" | 4 | 1 / 1 | End the span at the clause; ask for a place word before "के पास" or "at". Test against the address chats first | `masker.py`, `address.py` |
| Our code: reply language ("हां हां cancel कर दो" counts as Latin, because vowel signs are skipped; a bare STOP after a Hindi chat is answered in English), and a call request after a hand-over keeps the first reason | 3 | 0 / 0 | Count vowel signs; keep the chat's language for a bare Latin word | `script.py`, `derive_language` |
| A bare "no" to "which day?", or "no day suits", not taken as a decline; Haiku offers online payment again after it was declined | 3 | 1 / 1 | A bare no is a decline; a declined fix is not offered again | `rules.py`, `_other` in `decide.py` |
| No model while an address is collected (DEV-035) | 2 | 1 / 1 | Longer word lists, or the owner's decision on SD-05 | `rules.py` |
| A new address with no day; "staying elsewhere" as an address problem; "next week" with a weekday; the Telugu "ellundi" | 4 | 2 / 3 | Prompt rules and examples | `understand_v5`, `read_reason_v2` |
| The expected result is debatable (N-CLOCK-021, N-WORDS-101, N-WORDS-104) | 3 | 0 / 0 | The owner's decision | cases |

Of DeepSeek's other 22 failures, the largest groups are courier reasons read wrongly (12 in all), "who is this?" taken as a wrong number or sent to ops (4, 2 lost rescues) and day words (5, 3 lost rescues).

### 10.4 Which model

| | DeepSeek Flash | Haiku medium | Haiku low |
|---|---|---|---|
| Strict pass | **1,944** | 1,934 | 1,913 |
| Broken rules | 2, arguable | **0** | 2 |
| Cost per rescued shipment | **$0.00021** | $0.00052 | $0.00035 |
| Time per call | **677 ms** | 1,464 ms | 908 ms |

DeepSeek stays the first choice: most chats passed, about 2.4 times cheaper per rescue than Haiku medium, and twice as fast. Haiku medium is the better Claude setting: it passes more than low, broke no rule, and costs 47% more than low per rescue. The gap of 10 chats to DeepSeek is about twice the noise of one run; repeat runs would settle it.

### 10.5 Next fixes

| # | Fix | Chats | Needs the owner |
|---|---|---|---|
| 22 | "Before X" gives the slot that ends at X | 9 both, and Haiku's new failures | No |
| 23 | A split payment and a reason with "I don't want it" (10.2) | 2 | No |
| 24 | A request with no action wins over an attached reason or day | 6 | No |
| 25 | The masker stops hiding courier words | 4 | No, but test against the address chats |
| 26 | Reply language: vowel signs, and a bare Latin word in a Hindi or Tamil chat | 2 | No |
| 27 | A bare "no" to a day question is a decline; no second offer of a declined fix | 3 | No |
| 28 | A closure that ends (curfew, repair): fixable or a hand-over? | 7 for Haiku | **Yes** (SD-60, `read_reason_v2`) |
| 29 | Which hand-over reason ops sees when a chat goes to ops twice; "staying elsewhere" as an address problem; the 3 debatable cases | 5 | **Yes** |

