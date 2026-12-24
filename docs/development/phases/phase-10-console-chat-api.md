# Phase 10: Console and chat API

**Status:** Done (2026-12-24). **Design:** LLD 10 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 08, 09.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] Ops login, roles, sessions, origin check, demo users
- [x] Conversation list, detail, timeline, takeover, desk message and actions
- [x] Chat login, threads, send, read
- [x] SSE for console and chat; metrics; alerts; brands

## Unit tests
- [x] Roles, cursors, phone formats, login lockout

## Integration tests
- [x] Opener to booking over chat, with live updates
- [x] Customer A cannot reach customer B's thread
- [x] Takeover blocks the agent; second booking is refused
- [x] Metrics equal hand-computed values
- [x] No PII in SSE events

## Acceptance criteria
- [x] Every endpoint in LLD 10 §2 answers over real HTTP

## Results
- Unit 2873 passed and integration 133 passed (whole project), 7 import contracts kept.
- `tests/integration/test_end_to_end.py` runs the app from `app.web.build` over real HTTP with the worker: opener to booking over chat, with live updates.
- Endpoints answered over real HTTP. With eval hooks on they were not rechecked here (checked in phase 08); with hooks off, eval start is a 404.
- A review of `app/api` found no auth bypass, cross-thread access or PII leak. Two inputs that returned 500 (a NUL character, a metrics date at the end of the calendar) now return 400.
- Not verified: cookie behaviour in a browser, a real LLM in a chat conversation.
- Deviations: DEV-026, DEV-027.
