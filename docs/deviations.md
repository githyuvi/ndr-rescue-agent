# Deviations

Differences between the documents and the code: `PRD → Architecture → HLD → LLD → Code`. Only the project owner can mark an entry **Approved**.

| ID | Topic | Phase | Status |
|---|---|---|---|
| DEV-001 | PostgreSQL 18 instead of 16 | 00 | Approved (requested by the project owner, 2026-12-24) |
| DEV-002 | Separate test fakes | 00, 03 | Approved (required by the engineering-executor skill the project owner ran) |
| DEV-003 | Local cluster instead of Docker for tests | 00 | Proposed |
| DEV-004 | Landmark stored without its marker | 02 | Proposed |
| DEV-005 | STOP phrases in the address flow | 02 | Proposed |
| DEV-006 | STOP during a human takeover | 07 | Proposed (SD-32) |
| DEV-007 | Recovery of interrupted writes | 05 | Proposed |
| DEV-008 | DeepSeek thinking disabled | 04 | Proposed |
| DEV-009 | Log redaction keeps ids | 00 | Proposed |
| DEV-010 | `Secure` cookies only outside development | 10 | Proposed |
| DEV-011 | Rules for unspecified transitions | 07 | Proposed |
| DEV-012 | Threads hidden until the opener is posted | 10 | Proposed |
| DEV-013 | Contradictions inside the LLD | several | Proposed |
| DEV-014 | G1 harness added to the plan | 12 | Proposed |

Files are listed as planned; nothing is built yet.

### DEV-001: PostgreSQL 18
- **Reference:** LLD README (stack), LLD 01 §5: PostgreSQL 16. **Actual:** 18.
- **Reason:** the project owner asked for it. **Alternatives:** 16. **Impact:** none expected; every feature used exists in both. The host must offer 18.
- **Files:** `docker-compose.yml`, `scripts/setup.sh`.

### DEV-002: Separate test fakes
- **Reference:** LLD README §1: shared `tests/fakes/` and a `tests/contract/` suite. **Actual:** each suite has its own fakes; contract tests live in the integration suite.
- **Reason:** the suites must not share code. **Alternatives:** shared fakes. **Impact:** a little duplicated test code.
- **Files:** `tests/unit/`, `tests/integration/`.

### DEV-003: Local PostgreSQL cluster
- **Reference:** LLD 01 §6: tests use PostgreSQL in Docker. **Actual:** a project-only cluster in `local/pgdata`, port 5433.
- **Reason:** Docker is not installed here. **Alternatives:** install Docker; use the Homebrew cluster, which risks your existing data. **Impact:** the Docker files stay unverified until Docker is available.
- **Files:** `scripts/setup.sh`, `Dockerfile`, `docker-compose.yml`.

### DEV-004: Landmark without its marker
- **Reference:** LLD 07 §3.2 and §6 keep the marker ("near City Mall"), but §6 also requires a match with the gold labels. **Actual:** "City Mall".
- **Reason:** the gold samples I read label "near SBI ATM" and "Reliance Fresh ke paas" as "SBI ATM" and "Reliance Fresh". **Alternatives:** strip only in the harness, which would leave the TMS value different from the labels. **Impact:** the TMS gets the plain landmark.
- **Files:** `app/domain/address.py`.

### DEV-005: STOP phrases in the address flow
- **Reference:** Architecture §3 and LLD 06 §3.3: exact word only, with the LLM as backup. The address flow never calls the LLM, so it has no backup. **Actual:** a reviewed STOP phrase list applies in the address flow.
- **Reason:** customers do phrase it freely: gold sample CONV242 says "stop bhejna band karo". That one is in a reschedule flow, where the LLM can catch it; in the address flow nothing would. **Alternatives:** send address-flow text to the LLM, which breaks the legal rule. **Impact:** a false match would opt a customer out for good, so phrases must be explicit, and "bus stop ke paas" must not match.
- **Files:** `app/understanding/rules.py`, `lexicons/`.

### DEV-006: STOP during a human takeover
- **Reference:** LLD 05 §3.3 step 3 ends the turn in human mode before STOP is handled. The client rule says STOP calls the opt-out endpoint (requirements §2). **Actual (proposed):** STOP is handled before the mode check, and its confirmation is a `system` message so the gate lets it through.
- **Alternatives:** leave the opt-out to the desk user. **Impact:** customer-facing, so it is raised as SD-32.
- **Files:** `app/conversation/turn_service.py`, `app/outbound/gate.py`.

### DEV-007: Recovery of interrupted writes
- **Reference:** LLD 08 §3.4 says maintenance retries a `sent` row after a crash. LLD 04 §3.5 only picks up `pending` rows with `next_retry_at` set, and the retry guard has the same limit. New rows have no `next_retry_at`. **Actual (proposed):** recovery also takes unsettled `pending` and `sent` rows on our own key that have been idle for 90 s and have no active job.
- **Reason:** otherwise a confirmed outcome is lost. **Alternatives:** set `next_retry_at` on insert, which still misses `sent`. **Impact:** retries reuse the same key, so there is no double booking.
- **Files:** `app/jobs/maintenance.py`, `app/writeback/executor.py`.

### DEV-008: DeepSeek thinking disabled
- **Reference:** LLD 06 §3.6 sends no thinking setting and caps output at 400 tokens. **Actual (proposed):** `thinking: {"type": "disabled"}`.
- **Reason:** one synthetic call per setting, 2026-12-24: default used 218 output tokens (189 for reasoning) in 1.26 s; disabled used 28 in 0.54 s. Intent, day and slot were the same. **Alternatives:** low effort (199 tokens); a higher cap. **Impact:** cheaper and faster. Accuracy on harder messages is unproven and is checked in phase 12.
- **Files:** `app/understanding/providers/deepseek.py`.

### DEV-009: Log redaction keeps ids
- **Reference:** LLD README §4 redacts 6-digit pincodes. **Actual (proposed):** the rule ignores digits attached to letters, and id and timestamp fields are not rewritten.
- **Reason:** AWBs such as `DLVA43B100000` contain six digits. **Alternatives:** drop the pincode rule. **Impact:** ids stay traceable; the field allow-list is still the first defence.
- **Files:** `app/core/logging.py`.

### DEV-010: Cookies in development
- **Reference:** LLD 10 §1.1: always `Secure`. **Actual (proposed):** `Secure` unless `APP_ENV=development`.
- **Reason:** not every client accepts `Secure` cookies over plain `http://localhost`. **Alternatives:** local HTTPS. **Impact:** none in production.
- **Files:** `app/api/auth.py`, `app/api/chat.py`.

### DEV-011: Unspecified transitions
- **Reference:** LLD 05 §3.8 lists only some signals per flow, while §6 requires every pair to be covered. **Actual (proposed):** a signal that names another allowed fix switches to that flow (a day in the prepaid flow leads to a re-attempt); anything else asks the current question again and counts a try.
- **Reason:** follows SD-22. **Alternatives:** always ask again. **Impact:** fewer dead ends. Confirm-back still comes before every write.
- **Files:** `app/conversation/decide.py`, `flows.py`.

### DEV-012: Threads hidden until the opener is posted
- **Reference:** LLD 10 §3.5 lists conversations in all states. **Actual (proposed):** `NEW` conversations are not listed.
- **Reason:** the thread would be empty, and the engine has no rule for a reply before the opener. **Alternatives:** define a turn in `NEW`. **Impact:** a thread normally appears once its opener is posted.
- **Files:** `app/api/chat.py`.

### DEV-013: Contradictions inside the LLD
| Where | Contradiction | Used |
|---|---|---|
| 09 §3.4 and 10 §2 | `/api/chat/conversations/…` or `/api/chat/threads/…` | `threads` |
| 03 §3.6 and 05 §2 | `initial_flow` with or without the brand | With the brand |
| 01 §2.2 and §1.6 | Cost component `message` allowed or not | `llm` only |
| 05 §3.4–§3.5 and 01 §1.4 | Message text sealed or plain | Plain (owner's decision) |
| 01 §2.1 and 09 §1.2 | `active_for_address` lookup, no longer needed | Dropped |

**Alternatives:** the other reading in each row. **Impact:** none beyond consistency.

### DEV-014: G1 harness
- **Reference:** requirements §3 lists G1; the LLD leaves its design out. **Actual (proposed):** a small runner in phase 12 that drives the eval hooks and scores the TMS state.
- **Alternatives:** leave G1 out. **Impact:** adds accuracy and cost evidence.
- **Files:** `scripts/`, exact path to be decided in phase 12.
