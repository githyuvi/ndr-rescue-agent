# Phase 07: Conversation engine

**Status:** Not started. **Design:** LLD 05; LLD 04 §3.3 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 02–06.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] Flow tables and pure `decide()` and `decide_after_write()`
- [ ] Rules for the unspecified pairs (DEV-011)
- [ ] Lease manager, `TurnService`, commit then send
- [ ] STOP plan, including during a takeover (DEV-006, SD-32)
- [ ] Reminder, handover, desk actions, NDR closed
- [ ] `CallbackRequest` hands over to the desk with reason `callback_request`; no opt-out (SD-34)

## Unit tests
- [ ] Generated check: every flow, state and signal has a rule
- [ ] Interrupt precedence; three tries; fallbacks
- [ ] All STOP plan cases
- [ ] Requirements §6.2 examples

## Integration tests
- [ ] Each reason code from opener to TMS state
- [ ] Lost response gives one booking
- [ ] STOP and takeover landing mid-turn
- [ ] Two messages at once are handled in order

## Acceptance criteria
- [ ] No missing transition
- [ ] RTO only after an explicit yes
- [ ] STOP writes the opt-out only, never an RTO (SD-41)

## Results
None yet.
