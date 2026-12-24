# Phase 10: Console and chat API

**Status:** Not started. **Design:** LLD 10 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 08, 09.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] Ops login, roles, sessions, origin check, demo users
- [ ] Conversation list, detail, timeline, takeover, desk message and actions
- [ ] Chat login, threads, send, read
- [ ] SSE for console and chat; metrics; alerts; brands

## Unit tests
- [ ] Roles, cursors, phone formats, login lockout

## Integration tests
- [ ] Opener to booking over chat, with live updates
- [ ] Customer A cannot reach customer B's thread
- [ ] Takeover blocks the agent; second booking is refused
- [ ] Metrics equal hand-computed values
- [ ] No PII in SSE events

## Acceptance criteria
- [ ] Every endpoint in LLD 10 §2 answers over real HTTP

## Results
None yet.
