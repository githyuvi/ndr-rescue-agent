# Phase 02: Domain rules and code understanding

**Status:** Not started. **Design:** LLD 07; LLD 06 §3.1–§3.4 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 00.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] `domain/dates.py`, `address.py`, pincode format
- [ ] `understanding/script.py`, `rules.py`, `masker.py`, lexicons
- [ ] STOP phrases for the address flow (DEV-005); landmark without its marker (DEV-004)

## Unit tests
- [ ] Date properties over 3 weeks across the year end
- [ ] Address: patterns from the gold set plus at least 100 paraphrases
- [ ] STOP, yes, no and abuse rules in 4 languages
- [ ] Masker: phone formats, names, addresses

## Integration tests
- [ ] None: this phase does no I/O

## Acceptance criteria
- [ ] 100% of gold address samples and at least 90% of paraphrases parse correctly
- [ ] All gold STOP, yes and abuse turns are recognised, by rule or passed to the LLM as designed

## Results
None yet.
