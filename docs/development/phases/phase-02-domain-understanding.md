# Phase 02: Domain rules and code understanding

**Status:** Done (2026-12-24), not committed. **Design:** LLD 07; LLD 06 §3.1–§3.4 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 00.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] `domain/dates.py`, `address.py`, pincode format
- [x] `understanding/script.py`, `rules.py`, `masker.py`, lexicons
- [x] STOP phrases for the address flow (DEV-005); landmark without its marker (DEV-004)

## Unit tests
- [x] Date properties over 3 weeks across the year end
- [x] Address: patterns from the gold set plus at least 100 paraphrases
- [x] STOP, yes, no and abuse rules in 4 languages
- [x] Masker: phone formats, names, addresses

## Integration tests
- [x] None: this phase does no I/O

## Acceptance criteria
- [x] 100% of gold address samples and at least 90% of paraphrases parse correctly
- [x] All gold STOP, yes and abuse turns are recognised, by rule or passed to the LLM as designed

## Results
2026-12-24. The unit suite passed (all of `tests/unit`), ruff was clean on this phase's files, and the import contracts were kept.

Checks against the gold files in `local/` (not part of the committed tests):
- Address samples: 55 of 55 give the gold `line1`, `landmark`, `pincode` and rejected pincode.
- Yes turns: all matched by rule. Abuse turns: 20 of 20 matched by rule. STOP turns: 14 by rule, 1 passed to the LLM ("stop bhejna band karo" in a reschedule flow). No other turn was read as STOP or abuse.

Paraphrases (`tests/unit/address_paraphrases.py`, 104 messages): 94 on the first run, 103 after fixes. They were written by the same author as the parser, so they overstate accuracy on free phrasing. Two later sets of 12 unseen messages scored **4 of 12 and 5 of 12** on their first run (12 and 10 after fixes, which no longer counts as unseen). The pincode was right in all 24; misses were extra words kept in line 1 or a landmark not found.

Not verified: Hindi and Tamil lexicons, markers and labels have had no native-speaker review.
