# Eval report: simulated chats on live models

Two runs. Sections 1 to 7 are the first: 1,500 chats on `deepseek-flash`, 27 December 2026, 13:31:52 to 13:38:20 IST (6 min 28 s), with `scripts/eval-harness.sh simulated chats --live`, before the fixes of section 6. Section 8 is the second: 2,000 chats after those fixes, on `deepseek-flash`, `claude-haiku-5-5` and `sarvam-105b-conversations` side by side.

**Latest result (section 8):** DeepSeek passes 1,939 of 2,000 (97.0%), Haiku 1,916 (95.8%), at $0.00022 and $0.00034 per rescued shipment. The Sarvam run is not valid: its rate limit refused almost every call.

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

