# Phase 06: Channels and outbound

**Status:** Done (2026-12-24), not committed. Wording not reviewed by a native speaker. **Design:** LLD 09; LLD 07 §3.4 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 01, 02, 05.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] Channel port, registry, web chat and eval providers
- [x] Inbound router with dedupe and the STOP fast path
- [x] Template catalogue: en, hinglish, hi, ta
- [x] Composer, guardrail, outbound gate
- [x] Brand service, `cli seed-brands`

## Unit tests
- [x] Every template renders in every language and script
- [x] No template contains a promise
- [x] Desk promise text is blocked in 4 languages
- [x] Gate rules over a table of capabilities

## Integration tests
- [x] Opt-out and takeover are read fresh at send time
- [x] Exactly one STOP confirmation and one reminder
- [x] Double submit creates one message

## Acceptance criteria
- [x] Start-up fails if a template is missing
- [x] Wording listed for native-speaker review

## Results
2026-12-24, on PostgreSQL 18:

| Check | Result |
|---|---|
| `scripts/test-unit.sh` | Passes: 1546 tests (all phases); isolation, ruff and 7 import contracts |
| `scripts/test-integration.sh` | Passes: 83 tests (all phases) |

- The wording list is [`docs/wording-review.md`](../../wording-review.md).
- "Start-up fails if a template is missing" is enforced by `ReplyComposer()`; the web and worker entry points (phases 09, 10) must construct it at start-up.
- Run `python -m app.cli seed-brands` after `migrate`.

Interfaces for later phases:
- Say something: `app.core.replies.ReplySpec` and `TemplateRef`; `app.outbound.composer.ReplyComposer.compose(spec, language=, tone=, ctx=ComposeContext(brand, item, ops_contact, max_text_chars))`, then `.outbound(message_id=, conversation_id=, channel=, kind=)` and `MessageRepo.insert_outbound`. When `.blocked` is set, call `record_guardrail_trip` in the same transaction.
- Send after the commit: `app.outbound.gate.OutboundGate.send(message_id)` returns `Sent | Blocked | Deferred | Failed`; `gate.capabilities(channel)` gives `ChannelCapabilities` (`app.core.channels`).
- Lock order in any transaction: conversation row before contact row.
- Desk text: `Guardrail().check(text, None, reviewed_template=False)`, insert with `author='human'`, then `gate.send`.
- Inbound: `app.channels.inbound.InboundRouter.accept`, `mark_delivered`, `mark_read`, `take_pickup` (eval).
- Brands: `app.domain.brands.BrandService.get`, `update`, `listen`.
- Jobs: `app.jobs.handlers.register_send_handler(handlers, gate=)`, `stale_send_sweep(db, queue, clock)` for `Maintenance(extra=...)`.
- Wiring: `app.channels.registry.build_registry(settings, recorder)`; `app.channels.webchat.contact_key(phone_hash)` for the chat SSE hub.
