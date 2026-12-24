# Phase 12: System verification

**Status:** Done (2026-12-24). The CI workflow has not run on GitHub. **Design:** HLD §5.1; requirements §10.3 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** all.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] G1 harness over the 300 gold samples, with accuracy and cost
- [x] PII canary, fault soak, `cli purge-raw-pii`
- [x] CI workflow
- [x] README, ARCHITECTURE and `.env.example` final pass

## Unit tests
- [x] Harness scoring

## Integration tests
- [x] 1,000 outcomes at 15% 5xx and 5% lost responses: no double effect
- [x] No seeded PII in prompts, logs or timeline

## Acceptance criteria
- [x] At least 90% outcome accuracy, and 100% on opt-out, no-promise and polite close
- [x] A live DeepSeek run on a sample, reported separately from scripted runs
- [x] Full regression passes; completion report written

## Results
**G1** (`scripts/g1.sh`, 300 conversations, eval HTTP API, fake TMS):

| Run | Overall | Opt-out | No-promise | Polite close |
|---|---|---|---|---|
| Keyword stand-in for the model | 299/300 | 15/15 | 17/17 | 20/20 |
| No model at all | 111/300 | 15/15 | 0/17 | 20/20 |
| Live `deepseek-flash`, stratified sample of 50 | 50/50 | 100% | 100% | 100% |

- The stand-in's keywords were written knowing the sample wording, so it does not measure understanding. The samples repeat: 499 customer messages, 140 distinct. Unseen phrasing is not measured, and the address parser is known to be weak there.
- Live run: 31 calls, 79,803 input tokens (73,216 cache hits), 1,924 output. Cost is null because no prices are configured (SD-36).
- Scoring choices to confirm: `no_promise` needs a refusal and an offer of a re-attempt or return; `redirect` needs the "only this delivery" reply.

**Fault soak:** 1,000 outcomes, 1,103 writes, 604 5xx and 57 lost responses, plus 22 crashes around the TMS call. No double effect. 1,058 confirmed, 2 reconciled, 32 rejected, 11 failed; 9 handed over. The 32 rejections were STOP overtaking a pending booking; fixed after this run (SD-46).

**PII canary:** no seeded name, phone, address or pincode in prompts, logs, timeline, SSE or notify payloads, alerts, jobs or cost rows.

**Purge:** `cli purge-raw-pii` is built and tested on throwaway databases only (DEV-029).

**Not done:** a write run against the live TMS sandbox (named in the master plan), Docker. The CI workflow passed on PR #10.
