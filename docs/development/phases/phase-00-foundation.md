# Phase 00: Foundation

**Status:** Not started. **Design:** LLD README §1–§6 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** none.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [ ] `pyproject.toml` with `uv.lock`, Python 3.12, ruff, pytest, import-linter
- [ ] `app/config.py` with duration parsing; `.env.example` kept in step
- [ ] `app/core`: enums, clock, deadline, ids, errors, crypto, JSON logging with allow-list and redaction
- [ ] `scripts/setup.sh`, `server.sh`, `test-unit.sh`, `test-integration.sh`
- [ ] `Dockerfile`, `docker-compose.yml` (PostgreSQL 18)

## Unit tests
- [ ] Crypto round trip, tampering, keyed hash, phone normalisation
- [ ] Deadline and duration parsing
- [ ] Logs drop unlisted fields and redact phones, pincodes and keys, but keep AWBs (DEV-009)

## Integration tests
- [ ] Connects to PostgreSQL 18
- [ ] `setup.sh` run twice changes nothing the second time

## Acceptance criteria
- [ ] `setup.sh` gives a working database from a clean checkout
- [ ] Existing `.env` values and Homebrew clusters are unchanged
- [ ] Import rules run in the unit script

## Results
None yet.
