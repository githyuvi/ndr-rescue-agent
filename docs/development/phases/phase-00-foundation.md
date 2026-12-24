# Phase 00: Foundation

**Status:** Done, 2026-12-24 (Docker files unverified, DEV-003). **Design:** LLD README §1–§6 (in [`docs/lld/`](../../lld/README.md)). **Depends on:** none.
Plan: [`MASTER_PLAN.md`](../MASTER_PLAN.md). Deviations: [`docs/deviations.md`](../../deviations.md).

## Tasks
- [x] `pyproject.toml` with `uv.lock`, Python 3.12, ruff, pytest, import-linter
- [x] `app/config.py` with duration parsing; `.env.example` kept in step
- [x] `app/core`: enums, clock, deadline, ids, errors, crypto, JSON logging with allow-list and redaction
- [x] `scripts/setup.sh`, `server.sh`, `test-unit.sh`, `test-integration.sh`
- [x] `Dockerfile`, `docker-compose.yml` (PostgreSQL 18)

## Unit tests
- [x] Crypto round trip, tampering, keyed hash, phone normalisation
- [x] Deadline and duration parsing
- [x] Logs drop unlisted fields and redact phones, pincodes and keys, but keep AWBs (DEV-009)

## Integration tests
- [x] Connects to PostgreSQL 18
- [x] `setup.sh` run twice changes nothing the second time

## Acceptance criteria
- [x] `setup.sh` gives a working database from a clean checkout
- [x] Existing `.env` values and Homebrew clusters are unchanged
- [x] Import rules run in the unit script

## Results
2026-12-24, on macOS with PostgreSQL 18 and Python 3.12.16:

| Check | Result |
|---|---|
| `scripts/test-unit.sh` | Isolation check, ruff and 5 import contracts pass; 64 tests passed |
| `scripts/test-integration.sh` | 3 tests passed |
| `scripts/setup.sh`, first run | Cluster and database created on port 5433; `DATABASE_URL` filled, `PII_ENCRYPTION_KEY` added; all other `.env` lines unchanged |
| `scripts/setup.sh`, second run | `.env` byte-identical; nothing created |
| Homebrew clusters | Unchanged |
| `scripts/server.sh` | Skips the missing web and worker; start, status and stop also checked against stand-in entry points in a copy of the repo |
| Import contracts | Checked to break on deliberate violations in a copy of the repo |

Not verified: `Dockerfile` and `docker-compose.yml` (Docker is not installed; the YAML only parses).

Notes for later phases:
- Import rules for modules that do not exist yet are left out by `scripts/lint_imports.py` and apply once the file exists. The I5 rule expects the write repository at `app/db/repos/write.py`.
- "setup.sh twice" is tested on a temporary env file, cluster and port.
