# Completion report (2026-12-24)

## Built
Phases 00–12: ingestion from the TMS, the conversation agent for five failure reasons in four languages, write-back with a ledger and retries, web chat, ops console, metrics, eval hooks, the accuracy harness, safety tests, a purge command and a CI workflow. Details are in each file under [`phases/`](phases/).

## Test results
| Check | Result |
|---|---|
| Unit tests | 2980 passed, plus 21 frontend |
| Integration tests | 139 passed |
| Eval harness, keyword stand-in | 299/300 |
| Eval harness, live DeepSeek sample | 50/50 |
| Fault soak, 1,000 outcomes | No double effect |
| Browser walkthrough | Passed, [screenshots](screenshots/) |

## Run it
```bash
cp .env.example .env   # fill in real values
scripts/setup.sh
scripts/server.sh start   # http://127.0.0.1:8000
```

## Known limitations
- Accuracy on unseen phrasing is unmeasured; the live sample was small and from the same repetitive set.
- The PII masker misses names and address words it has no known value for.
- Not verified: Docker, Gemini, native-language wording, live sandbox writes, Safari.
- Superseded by phase 13: costs are USD ranges from each model's pricing module (SD-49).
- No deployment.

## Unresolved deviations and decisions
Proposed entries in [`../deviations.md`](../deviations.md); SD-35 to SD-39, SD-42 to SD-45, SD-47 and SD-48 in [`STAKEHOLDERS_SIMULATION.md`](../../STAKEHOLDERS_SIMULATION.md).
