# Phase 07: Conversation engine

**Status:** Done (2026-12-24). **Design:** LLD 05; LLD 04 §3.3 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 02–06.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] Flow tables and pure `decide()` and `decide_after_write()`
- [x] Rules for the unspecified pairs (DEV-011)
- [x] Lease manager, `TurnService`, commit then send
- [x] STOP plan, including during a takeover (DEV-006, SD-32)
- [x] Reminder, handover, desk actions, NDR closed
- [x] `CallbackRequest` hands over to the desk with reason `callback_request`; no opt-out (SD-34)

## Unit tests
- [x] Generated check: every flow, state and signal has a rule
- [x] Interrupt precedence; three tries; fallbacks
- [x] All STOP plan cases
- [x] Requirements §6.2 examples

## Integration tests
- [x] Each reason code from opener to TMS state
- [x] Lost response gives one booking
- [x] STOP and takeover landing mid-turn
- [x] Two messages at once are handled in order

## Acceptance criteria
- [x] No missing transition
- [x] RTO only after an explicit yes
- [x] STOP writes the opt-out only, never an RTO (SD-41)

## Results
2026-12-24, on PostgreSQL 18, the fake TMS and a scripted model:

| Check | Result |
|---|---|
| `tests/unit/test_decide.py` | 1248 passed, including every flow × state × signal |
| `tests/integration/test_conversation.py` (phases 07 and 08) | 21 passed |
| Both suites | 2808 unit, 103 integration (three runs in a row); 7 import contracts |

- Code: `app/conversation/` (`types`, `flows`, `decide`, `lease`, `turn_service`); job handlers in `app/jobs/handlers.py`.
- Differences from the design: DEV-023. Open decisions: SD-42, SD-43.
- The 300 gold replay is phase 12.
- Reminder, handover and retry jobs have handlers but run only once the worker exists (phase 09).
