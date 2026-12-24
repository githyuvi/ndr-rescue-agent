# Phase 11: Frontend

**Status:** Done (2026-12-24). **Design:** LLD 10 §3.11; mock-ups in `local/` (in [`docs/lld/`](../../lld/README.md)). **Depends on:** 10.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] Vite and React app, shared API client
- [x] Customer chat in the style of the chat mock-up
- [x] Console: KPI cards, filters, list, detail panel, timeline, takeover
- [x] Metrics and brand screens; served by the web process

## Unit tests
- [x] Client logic: SSE reconnect, retry with the same message id

## Integration tests
- [x] Production build is served and deep links load

## Acceptance criteria
- [x] Browser walkthrough of chat and console, with screenshots
- [x] Works at phone width; keyboard usable

## Results
- React app in `frontend/`, built to `frontend/dist` and served by the web process (`app/api/static.py`). 21 frontend tests; the build test is `tests/integration/test_frontend.py`.
- Browser walkthrough (headless Chrome, real web and worker, throwaway database, fake TMS, demo data): customer sign-in, re-attempt booked to `rescued_reattempt`, takeover, desk reply reaching the customer, "10% off" blocked, metrics, brands.
- Phone width (375 px): no sideways scroll on the chat, list, detail, metrics or brands screens. Keyboard: sign-in and chat sent by keyboard; tab order on the console checked. No screen-reader or Safari check.
- Screenshots: [`../screenshots/`](../screenshots/).
- Differences from the design: DEV-028.
