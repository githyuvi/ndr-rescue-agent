# Deviations

Differences found between the documents and the code: `PRD → Architecture → LLD → Code`. Only the project owner can mark an entry **Approved**.

**State on 2026-12-25.** The project owner reviewed the code and made it the source of truth. The HLD, the LLD and ARCHITECTURE.md were then reconciled with the code, so each deviation below is now part of the design: its **Resolved in** line names where. Two entries were **superseded** by later code and no longer describe a difference. On 2026-12-26 the HLD was merged into ARCHITECTURE.md and the LLD, so "HLD §…" below points to a file that is now only in the git history (`docs/hld/HLD.md`). The *Reference* and *Actual* text of each entry is kept as the record of what changed and why.

| ID | Topic | Phase | Status |
|---|---|---|---|
| DEV-001 | PostgreSQL 18 instead of 16 | 00 | Approved (requested by the project owner, 2026-12-24) |
| DEV-002 | Separate test fakes | 00, 03 | Approved (required by the engineering-executor skill the project owner ran) |
| DEV-003 | Local cluster instead of Docker for tests | 00 | Approved (project owner, 2026-12-25) |
| DEV-004 | Landmark stored without its marker | 02 | Approved (project owner, 2026-12-25) |
| DEV-005 | STOP phrases in the address flow | 02 | Approved (project owner, 2026-12-25) |
| DEV-006 | STOP during a human takeover | 07 | Approved (project owner, 2026-12-24) |
| DEV-007 | Recovery of interrupted writes | 05 | Approved (project owner, 2026-12-24) |
| DEV-008 | DeepSeek thinking disabled | 04 | Approved (project owner, 2026-12-24) |
| DEV-009 | Log redaction keeps ids | 00 | Approved (project owner, 2026-12-25) |
| DEV-010 | `Secure` cookies only outside development | 10 | Superseded (2026-12-25) |
| DEV-011 | Rules for unspecified transitions | 07 | Approved (project owner, 2026-12-24) |
| DEV-012 | Threads hidden until the opener is posted | 10 | Superseded (2026-12-25) |
| DEV-013 | Contradictions inside the LLD | several | Approved (project owner, 2026-12-25) |
| DEV-014 | G1 harness added to the plan | 12 | Approved (project owner, 2026-12-25) |
| DEV-015 | Core types and logging details that differ from the LLD | 00 | Approved (project owner, 2026-12-25) |
| DEV-016 | How the import rules are checked | 00 | Approved (project owner, 2026-12-25) |
| DEV-017 | Parser, rules and masker details that differ from the LLD | 02 | Approved (project owner, 2026-12-25) |
| DEV-018 | Data layer details that differ from the LLD | 01 | Approved (project owner, 2026-12-25) |
| DEV-019 | TMS client details that differ from the LLD | 03 | Approved (project owner, 2026-12-25) |
| DEV-020 | Jobs and write-back details that differ from the LLD | 05 | Approved (project owner, 2026-12-25) |
| DEV-021 | LLM gateway details that differ from the LLD | 04 | Approved (project owner, 2026-12-25); the Gemini rows superseded by DEV-031 |
| DEV-022 | Channel and outbound details that differ from the LLD | 06 | Approved (project owner, 2026-12-25) |
| DEV-023 | Conversation engine details that differ from the LLD | 07 | Approved (project owner, 2026-12-25) |
| DEV-024 | Web process and eval hook details that differ from the LLD | 08 | Approved (project owner, 2026-12-25) |
| DEV-025 | Ingestion and worker details that differ from the LLD | 09 | Approved (project owner, 2026-12-25) |
| DEV-026 | Console and brand API details that differ from the LLD | 10 | Approved (project owner, 2026-12-25) |
| DEV-027 | Chat, live update and metrics details that differ from the LLD | 10 | Approved (project owner, 2026-12-25) |
| DEV-028 | Frontend details that differ from the LLD | 11 | Approved (project owner, 2026-12-25) |
| DEV-029 | `purge-raw-pii` has a dry run and a wider scope | 12 | Approved (project owner, 2026-12-25; SD-48) |
| DEV-030 | Discount replies and phrased opt-outs | 12 | Approved (project owner, 2026-12-25) |
| DEV-031 | Per-model modules and USD cost | 13 | Approved by the project owner with the phase 13 plan (2026-12-24) |
| DEV-032 | Graders' keys stored encrypted | — | Approved by the project owner (2026-12-25) |
| DEV-033 | Ingestion design replaced before the code | 14 | Approved by the project owner with phase 14 (2026-12-27) |
| DEV-034 | SD-66 to SD-76 and SD-78 decided but not built | after 14 | Proposed |
| DEV-035 | Some decided rules don't apply while an address is being collected | after 14 | Proposed |

### DEV-001: PostgreSQL 18
- **Reference:** LLD README (stack), LLD 01 §5: PostgreSQL 16. **Actual:** 18.
- **Reason:** the project owner asked for it. **Alternatives:** 16. **Impact:** none expected; every feature used exists in both. The host must offer 18.
- **Files:** `docker-compose.yml`, `scripts/setup.sh`.
- **Status:** Approved (requested by the project owner, 2026-12-24).
- **Resolved in:** LLD README (stack), LLD 01 §5, ARCHITECTURE.md §11 and HLD now say PostgreSQL 18.

### DEV-002: Separate test fakes
- **Reference:** LLD README §1: shared `tests/fakes/` and a `tests/contract/` suite. **Actual:** each suite has its own fakes; contract tests live in the integration suite.
- **Reason:** the suites must not share code. **Alternatives:** shared fakes. **Impact:** a little duplicated test code.
- **Files:** `tests/unit/`, `tests/integration/`.
- **Status:** Approved (required by the engineering-executor skill the project owner ran).
- **Resolved in:** LLD README §1 (package layout; `scripts/check_test_isolation.py`).

### DEV-003: Local PostgreSQL cluster
- **Reference:** LLD 01 §6: tests use PostgreSQL in Docker. **Actual:** a project-only cluster in `local/pgdata`, port 5433.
- **Reason:** Docker is not installed here. **Alternatives:** install Docker; use the Homebrew cluster, which risks your existing data. **Impact:** the Docker files stay unverified until Docker is available.
- **Files:** `scripts/setup.sh`, `Dockerfile`, `docker-compose.yml`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 01 §6 and ARCHITECTURE.md §10: integration tests use the project cluster locally (`TEST_DATABASE_ADMIN_URL`) and a PostgreSQL 18 service container in CI; Docker Compose and the `Dockerfile` remain available.

### DEV-004: Landmark without its marker
- **Reference:** LLD 07 §3.2 and §6 keep the marker ("near City Mall"), but §6 also requires a match with the gold labels. **Actual:** "City Mall".
- **Reason:** the gold samples I read label "near SBI ATM" and "Reliance Fresh ke paas" as "SBI ATM" and "Reliance Fresh". **Alternatives:** strip only in the harness, which would leave the TMS value different from the labels. **Impact:** the TMS gets the plain landmark.
- **Files:** `app/domain/address.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 07 §3.2.

### DEV-005: STOP phrases in the address flow
- **Reference:** Architecture §3 and LLD 06 §3.3: exact word only, with the LLM as backup. The address flow never calls the LLM, so it has no backup. **Actual:** a reviewed STOP phrase list applies in the address flow.
- **Reason:** customers do phrase it freely: gold sample CONV242 says "stop bhejna band karo". That one is in a reschedule flow, where the LLM can catch it; in the address flow nothing would. **Alternatives:** send address-flow text to the LLM, which breaks the legal rule. **Impact:** a false match would opt a customer out for good, so phrases must be explicit, and "bus stop ke paas" must not match.
- **Files:** `app/understanding/rules.py`, `lexicons/`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 06 §3.3 (in every flow since DEV-030), ARCHITECTURE.md §3, HLD §2.4.

### DEV-006: STOP during a human takeover
- **Reference:** LLD 05 §3.3 step 3 ends the turn in human mode before STOP is handled. The client rule says STOP calls the opt-out endpoint (requirements §2). **Actual:** STOP is handled before the mode check, and its confirmation is a `system` message so the gate lets it through.
- **Alternatives:** leave the opt-out to the desk user. **Impact:** customer-facing, so it is raised as SD-32.
- **Files:** `app/conversation/turn_service.py`, `app/outbound/gate.py`.
- **Status:** Approved (project owner, 2026-12-24).
- **Resolved in:** LLD 05 §3.3, LLD 09 §1.3, HLD §2.4 (SD-32).

### DEV-007: Recovery of interrupted writes
- **Reference:** LLD 08 §3.4 says maintenance retries a `sent` row after a crash. LLD 04 §3.5 only picks up `pending` rows with `next_retry_at` set, and the retry guard has the same limit. New rows have no `next_retry_at`. **Actual:** recovery also takes unsettled `pending` and `sent` rows on our own key that have been idle for 90 s and have no active job.
- **Reason:** otherwise a confirmed outcome is lost. **Alternatives:** set `next_retry_at` on insert, which still misses `sent`. **Impact:** retries reuse the same key, so there is no double booking.
- **Files:** `app/jobs/maintenance.py`, `app/writeback/executor.py`.
- **Status:** Approved (project owner, 2026-12-24).
- **Resolved in:** LLD 08 §3.4, LLD 04 §3.5.

### DEV-008: DeepSeek thinking disabled
- **Reference:** LLD 06 §3.6 sends no thinking setting and caps output at 400 tokens. **Actual:** `thinking: {"type": "disabled"}`.
- **Reason:** one synthetic call per setting, 2026-12-24: default used 218 output tokens (189 for reasoning) in 1.26 s; disabled used 28 in 0.54 s. Intent, day and slot were the same. **Alternatives:** low effort (199 tokens); a higher cap. **Impact:** cheaper and faster. Accuracy on harder messages is unproven and is checked in phase 12.
- **Files:** `app/understanding/providers/deepseek.py`.
- **Status:** Approved (project owner, 2026-12-24).
- **Resolved in:** LLD 06 §3.6. The code moved to `app/llm/completion/deepseek_chat.py` (DEV-031).

### DEV-009: Log redaction keeps ids
- **Reference:** LLD README §4 redacts 6-digit pincodes. **Actual:** the rule ignores digits attached to letters, and id and timestamp fields are not rewritten.
- **Reason:** AWBs such as `DLVA43B100000` contain six digits. **Alternatives:** drop the pincode rule. **Impact:** ids stay traceable; the field allow-list is still the first defence.
- **Files:** `app/core/logging.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD README §4.

### DEV-010: Cookies in development
- **Reference:** LLD 10 §1.1: always `Secure`. **Actual:** `Secure` unless `APP_ENV=development`.
- **Reason:** not every client accepts `Secure` cookies over plain `http://localhost`. **Alternatives:** local HTTPS. **Impact:** none in production.
- **Files:** `app/api/auth.py`, `app/api/chat.py`.
- **Status:** Superseded (2026-12-25).
- **Resolved in:** The code sets `Secure` on both cookies in every environment. LLD 10 §1.1 says so; this deviation no longer exists.

### DEV-011: Unspecified transitions
- **Reference:** LLD 05 §3.8 lists only some signals per flow, while §6 requires every pair to be covered. **Actual:** a signal that names another allowed fix switches to that flow (a day in the prepaid flow leads to a re-attempt); anything else asks the current question again and counts a try.
- **Reason:** follows SD-22. **Alternatives:** always ask again. **Impact:** fewer dead ends. Confirm-back still comes before every write.
- **Files:** `app/conversation/decide.py`, `flows.py`.
- **Status:** Approved (project owner, 2026-12-24).
- **Resolved in:** LLD 05 §3.8 ("Other signals").

### DEV-012: Threads hidden until the opener is posted
- **Reference:** LLD 10 §3.5 lists conversations in all states. **Actual:** `NEW` conversations are not listed.
- **Reason:** the thread would be empty, and the engine has no rule for a reply before the opener. **Alternatives:** define a turn in `NEW`. **Impact:** a thread normally appears once its opener is posted.
- **Files:** `app/api/chat.py`.
- **Status:** Superseded (2026-12-25).
- **Resolved in:** The chat list now shows every web chat conversation, `NEW` ones included (`ChatRepo.threads`). LLD 09 §3.4 and LLD 10 §3.5 say so; this deviation no longer exists.

### DEV-013: Contradictions inside the LLD
| Where | Contradiction | Used |
|---|---|---|
| 09 §3.4 and 10 §2 | `/api/chat/conversations/…` or `/api/chat/threads/…` | `threads` |
| 03 §3.6 and 05 §2 | `initial_flow` with or without the brand | With the brand |
| 01 §2.2 and §1.6 | Cost component `message` allowed or not | `llm` only |
| 05 §3.4–§3.5 and 01 §1.4 | Message text sealed or plain | Plain (owner's decision) |
| 01 §2.1 and 09 §1.2 | `active_for_address` lookup, no longer needed | Dropped |

**Alternatives:** the other reading in each row. **Impact:** none beyond consistency.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** Each row's choice is the one in the LLD: 09 §2 and 10 §2 (`threads`), 03 §3.6 and 05 §2 (with the brand), 01 §1.6 (`llm` only), 01 §1.4 (plain text), 01 §2.1 (no `active_for_address`).

### DEV-014: G1 harness
- **Reference:** requirements §3 lists G1; the LLD leaves its design out. **Actual:** a small runner in phase 12 that drives the eval hooks and scores the TMS state.
- **Alternatives:** leave G1 out. **Impact:** adds accuracy and cost evidence.
- **Files:** `eval_harness/`, `scripts/eval-harness.sh`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 10 §3.10, ARCHITECTURE.md §3. The harness is `eval_harness/`, run by `scripts/eval-harness.sh`.

### DEV-015: Core types and logging details
- **Reference:** LLD README §2 and §4. **Actual:**

| LLD | Built | Reason |
|---|---|---|
| `ReasonCode` uses `auto()`, which gives lower case | Upper-case values | The TMS sends upper case |
| `process` is an allowed `extra` key | Set once by `configure_logging()` | Python's logging refuses `process` in `extra` |
| Mobile rule: 10 bare digits | Also `+91`, `91` or `0` in front, one space or hyphen, and native-script digits | `+919876543210` would otherwise pass unredacted |
| Exceptions not specified | Type and code locations only, no message | Exception messages can carry customer data |
| `ChannelName` in `channels/port.py` (LLD 09) | Defined in `core/enums.py` | `Settings` needs it, and core imports no app package |

- **Alternatives:** follow the LLD literally. **Impact:** none on behaviour beyond the above.
- **Files:** `app/core/enums.py`, `app/core/logging.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD README §2 and §4.

### DEV-016: Import rule checking
- **Reference:** LLD README §1. **Actual:** `scripts/lint_imports.py` runs import-linter and leaves out modules not written yet. I3 also allows `app.web` and `app.worker`, which wire up the registry. I4 and the method-level half of I5 are not expressible as import rules, so they rest on review.
- **Reason:** import-linter refuses unknown module names. **Alternatives:** stub modules for later phases; a custom AST check. **Impact:** a misspelled module in `.importlinter` is reported as not written rather than failing.
- **Files:** `.importlinter`, `scripts/lint_imports.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD README §1 (import rules).

### DEV-017: Parser, rules and masker details
- **Reference:** LLD 05 §1.3, 06 §1.4 and §3.3–§3.4, 07 §3.2. **Actual:**

| LLD | Built | Reason | Impact |
|---|---|---|---|
| STOP phrases in the address flow (DEV-005) | A phrase must make up the whole message, apart from politeness words | "message band karo! call karo" must not opt out; it goes to the desk (SD-34) | Some real opt-outs there are missed and the address is asked again |
| Line 1 needs a digit or a keyword | The digit must be shaped or placed like a house number; conversational words are trimmed | "2 parcels" and "20% discount" read as addresses | A lower-case name with no keyword may be rejected |
| `AddressOk` rule | Not matched if the message also says no | "முகவரி சரி இல்லை" means the address is wrong | Safer |
| Masking | A marked pincode becomes `[pincode]`; runs of 5 or more digits become `[number]`; UPI ids, address lines and listed cities are masked | Fewer leaks | Slightly more masking |
| Address merge | A badly formed pincode clears the earlier one and is not counted as supplied | The old one must not be confirmed by accident | The pincode is asked again |
| `DayExpr`, `AddressDraft`, `AddressProposal` in gateway or conversation modules | In `app.domain` | `app.domain` must stay pure | Import paths only |
| Exact STOP strips `.` and `!` | Also a trailing `।` | Normal Hindi punctuation | None expected |

- **Alternatives:** follow the LLD literally.
- **Files:** `app/domain/`, `app/understanding/`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 05 §1.3, 06 §3.3–§3.4, 07 §3.2.

### DEV-018: Data layer details
- **Reference:** LLD 01 §1.4, §1.8, §2 and §4; LLD 04 §3.1–§3.2. **Actual:**

| LLD | Built | Reason | Impact |
|---|---|---|---|
| Row models live with the repositories | In `app/core/records.py` | `decide()` must stay pure but needs these types | Import paths only |
| Unique violation detected by constraint name | `ON CONFLICT DO NOTHING`, `insert` returns None | A raised violation aborts the transaction | Callers check for None |
| The job runner adds the attempt | `claim` adds it; `requeue` takes it back | The count must survive a crash | The runner does not increment |
| Messages ordered by ULID | Ordered by `(created_at, id)` | ULIDs from the same millisecond have no order | Replies keep send order |
| `cost()` takes a `component` | Removed; always `llm` (DEV-013) | Web chat messages cost nothing | None |

- **Alternatives:** follow the LLD literally.
- **Files:** `app/core/records.py`, `app/db/repos/`, `app/recorder/`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 01 §1.8, §2.1 and §4, LLD 04 §3.1.

### DEV-019: TMS client details
- **Reference:** LLD 02 §1.2, §2 and §3.1–§3.4; LLD 07 §3.3; LLD 08 §3.6. **Actual:**

| LLD | Built | Reason | Impact |
|---|---|---|---|
| `WriteResponse.shipment: Shipment` | `ShipmentSnapshot`, which `Shipment` extends | Sandbox write responses have no brand, amount or timeline | Phase 05 reads the timeline with `get_shipment` |
| A blocked key waits for the later of `blocked_until` and the next minute | It resumes at `blocked_until` if the window has room | A 7 s `Retry-After` would otherwise wait up to 60 s | Shorter waits; relies on an accurate `Retry-After` |
| Canonical JSON belongs to write-back | `canonical_json` is in `app/tms/models.py` | The client sends these bytes and cannot import write-back | Phase 05 imports it |
| Four named network errors | Any `httpx.RequestError` | Read and write errors also leave the outcome unknown | None expected |
| `TmsProtocolError` not listed as unavailable | The pincode check returns `CheckUnavailable` for it | LLD 02 §4 treats it as a failed call | The customer is asked to resend |
| §2 signatures | Optional `alerts`, `rng`, set-up deadlines, `limiter_for`; `KeyRef` in `models.py` | Alerts, deterministic tests, no import cycle | Additive |
| Not specified | AWB and key characters are checked before sending; proxy and netrc settings are ignored | An AWB from an eval request could change the path | A deployment needing an outbound proxy must change `make_http_client` |

- **Alternatives:** follow the LLD literally, or trust the input in the last row.
- **Files:** `app/tms/`, `app/domain/pincode.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 02 §1.2–§4, LLD 07 §3.3.

### DEV-020: Jobs and write-back details
- **Reference:** LLD 04 §2, LLD 08 §1–§3. **Actual:**

| LLD | Built | Reason | Impact |
|---|---|---|---|
| Ledger checked only when a write is requested | Checked again before sending; after an RTO an older write is reconciled or `rejected(AFTER_RTO)` | A queued re-attempt would undo the RTO (SD-19) | One extra result code |
| Read before retry only in the background | Any attempt more than 30 min after the first reads first | A STOP plan could re-send a forgotten key | One more read |
| Every unknown outcome uses a retry round | An attempt before the due time uses none | Frequent STOP plan runs would fail the write in minutes | None expected |
| `write_settled` queued on resume | Queued in the settle transaction; inline writes due after 90 s | A crash could leave the conversation in `WRITING` | One no-op job per inline write |
| Locks the write rows | Also locks the shipment row | With no rows yet, two actions could both pass | Writes per shipment run one at a time |
| Result types live in write-back | In `app/core`; `request` also accepts a dict | Decision code must stay free of I/O imports | Import paths only |
| Queue and runner signatures | `complete`, `fail`, `requeue` take the job row; unknown kinds fail until `dead` | The repository needs the lock owner | Additive |

- **Alternatives:** follow the documents literally.
- **Files:** `app/writeback/`, `app/jobs/`, `app/core/writes.py`, `app/db/repos/shipments.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 08 §1–§3, LLD 04 §2, HLD §3.4, ARCHITECTURE.md §12 (the after-RTO rule is the one checked again before sending).

### DEV-021: LLM gateway details
- **Reference:** LLD 06 §3.5–§3.6, HLD §4.8. **Actual:**

| LLD | Built | Reason | Impact |
|---|---|---|---|
| 14 intents | Adds `callback_request` | SD-34 | The HLD list is one short |
| User message contents | Also sends today's date and weekday | "On the 26th" needs a month | Not personal data |
| DeepSeek call | `temperature=0` | Repeatable classification | Less run-to-run variation |
| Gemini call | `store=False`, thinking `low`, output cap 2048 | Google stores interactions by default; thinking cannot be turned off | Not tried against the real API |
| Gemini errors | Imports error classes from a private SDK module | No public path in this version | An SDK upgrade could break it |
| A cost row per call | None when the provider reports no usage | The cost is unknown | Cost may be slightly understated |
| Timeouts | Also bounds total call time; a success clears `llm_misconfigured` | SDK timeouts are per read | Small |

- **Alternatives:** follow the documents literally.
- **Files:** `app/understanding/`.
- **Status:** Approved (project owner, 2026-12-25); the Gemini rows superseded by DEV-031.
- **Resolved in:** LLD 06 §3.5–§3.6, HLD §4.8.

### DEV-022: Channel and outbound details
- **Reference:** LLD 07 §2, LLD 09 §1–§3. **Actual:**

| LLD | Built | Reason | Impact |
|---|---|---|---|
| Short read, then send | Checks and send in one transaction locking message, conversation and contact | STOP or takeover cannot slip in between | A network provider would hold a connection for up to 5 s |
| `send` marks and notifies | `send` only hands over; an `on_sent` hook notifies and the gate marks it sent | `send` has no message id | One more method per provider |
| Gate returns `Sent` or `Blocked` | Also `Deferred` and `Failed`; `build_registry` takes the recorder | Send errors need a result | Callers handle four results |
| Capability and reply types in channels and outbound | In `app/core` | `decide()` may not import them | Import paths only |
| Tone variants per template | Tone changes only the greeting | Far less wording to review | Tone has a small effect (G2) |
| Template keys and params | Adds `opener.reschedule`; uses `day_reason`, `pincode_reason`, `dates` | The other openers give the wrong reason on fallback | Phase 07 uses these names |
| Promise check on templates and desk text | Also on agent text not from a template | Safe by default | None today |
| `update(…, user)` for brands | `update(brand, patch, updated_by)` | No user type yet | The API checks the role |

- **Alternatives:** follow the documents literally.
- **Files:** `app/channels/`, `app/outbound/`, `app/domain/brands.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 09 §1–§3, LLD 07 §2, ARCHITECTURE.md §12.

### DEV-023: Conversation engine details
- **Reference:** LLD 05 §1.4, §2, §3.3, §3.6–§3.10 and §6. **Actual:**

| LLD | Built | Reason | Impact |
|---|---|---|---|
| STOP does nothing once the contact is opted out and confirmed | It does nothing only when this conversation is stopping or opted out | Another shipment's opt-out would be lost (SD-43) | One more TMS opt-out; still one message |
| Abuse closes from any state | A closed, stopping or writing conversation is only flagged | Keeps a rescued outcome (SD-13) and lets STOP and writes finish (SD-42) | No closing message there |
| `callback_request` hands over "from any open state" | While a write is in flight, or after a rescue, it only flags the desk | The write result still has to be applied | The desk sees it in needs-ops |
| A refused write restarts the transaction | The refusal is decided in the same transaction | A rollback would lose the `WRITE_REFUSED` timeline entry | None |
| `ConversationChanges` carries the draft; `decide` adds every job | `Decision.draft` is sealed by the caller; the STOP plan job is added by `TurnService`, and not for eval | `decide` stays free of keys and I/O; the worker holds no grader keys | None |
| `LeaseBusy` and `ConversationBusy`; `handle_inbound(deadline)` | One error, `ConversationBusy`; a `wait` argument | One thing to catch | None |
| Cancel is an interrupt that confirms again | A second "cancel" while confirming a cancel also counts a try | Otherwise it can repeat for ever | Handover after three |
| A day is stored as the customer said it | Stored as the resolved calendar date | "Tomorrow" must not move overnight | None |
| An unavailable pincode check keeps the draft | The unchecked pincode is dropped | It could later be confirmed unchecked | The customer resends it |
| A failed desk write follows the same table | It changes nothing unless the conversation was waiting for it | The desk already sees the failure | None |
| Table tests in YAML | Python tables in `tests/unit/test_decide.py` | No loader to maintain | None |

- **Alternatives:** follow the documents literally.
- **Files:** `app/conversation/`, `app/jobs/handlers.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 05 §1–§3.10 and §6. The customer-facing rows are SD-42 and SD-43.

### DEV-024: Web process and eval hook details
- **Reference:** LLD 10 §3.9, LLD 05 §3.11. **Actual:**

| LLD | Built | Reason | Impact |
|---|---|---|---|
| A closed conversation accepts messages without the key, with no reply | The message runs the normal turn | A STOP worded freely must still suppress the contact | A change request after a restart still gets "the booking stands" |
| Start for an NDR with an active conversation returns it | If that conversation is on another channel: 409 `CONVERSATION_BUSY` | The eval hooks must not take over a customer chat | Only with our own TMS key |
| No listen address defined | `WEB_HOST` and `WEB_PORT` | A container has to listen on `0.0.0.0` | Two new variables |
| Not specified | Idle grader keys are dropped hourly after 7 days (first 24 h); `setup.sh` also seeds brands; `server.sh` accepts `NDR_RUN_DIR` and `NDR_LOG_DIR` | Memory, start-up and test isolation | None |

- **Alternatives:** follow the documents literally.
- **Files:** `app/api/`, `app/web.py`, `scripts/`, `.env.example`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 10 §3.9, LLD 05 §3.11, LLD 02 §3.7, LLD README §6.

### DEV-025: Ingestion and worker details
- **Reference:** LLD 03; LLD 04 §3.5–§3.7. **Actual:**

| LLD | Built | Reason | Impact |
|---|---|---|---|
| No final limit for a message that always fails to send | Marked failed (`retries_exhausted`) after 3 dead send jobs | It otherwise got a new job every 10 minutes | The desk sees it |
| Order check on cursor pages | Also on sweep pages | A low id can appear there first | None |
| Forced full sweep | A newly forced one restarts at page 1 | It must cover every page | A few extra reads |
| Candidate for closure found open | `last_seen_open_at` is refreshed | It is not checked again at once | None |
| No `TMS_API_KEY` not covered | Worker runs jobs with ingestion off | Eval-only deployments still need jobs | None |
| `UpsertResult`, `upsert_page` | Holds NDR ids; takes brand configs | Needed by the caller | None |
| Unusable phone number not covered | NDR skipped and left out of the count check | One bad record must not force sweeps for ever | That NDR is not handled |
| Id prefix change | Never relearned correctly, as the LLD is written | Not solved | Needs a design answer if the TMS changes prefixes |
| Closed conversation's NDR | Stays `open` in our table | No transition is defined | Counts of open NDRs include them |

- **Alternatives:** follow the documents literally.
- **Files:** `app/ingestion/`, `app/jobs/`, `app/worker.py`, `app/api/tms_webhook.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 03, LLD 04 §3.5–§3.7. The id-prefix row and the closed conversation's NDR are open questions ingestion-1 and ingestion-2 in LLD README §10.

### DEV-026: Console and brand API details
- **Reference:** LLD 10 §2–§3. **Actual:**

| LLD | Built | Reason | Impact |
|---|---|---|---|
| Type of `assigned_to` | Integer user id | Matches the schema | The UI needs a name lookup |
| `Origin` check on writes | Applies to login too | Stops login CSRF | Scripts must send `Origin` |
| Error codes | Extra 409 `MESSAGE_BLOCKED`, 404 `NOT_FOUND` | Distinct causes | None |
| Refused desk write | `LEDGER_REFUSED` (was `WRITE_REFUSED`), also for an opt-out of an opted-out customer | One code from the ledger | None |
| Hand back of a conversation in agent mode by a lead | 200 with no change | Harmless to repeat | None |
| Desk write on an eval conversation with an expired key | 202, pending | The write is recorded | It waits for the key |
| Same booking asked twice | 202 with the first write; a different booking is 409 | Idempotent | None |
| NUL character in a request | 400 `BAD_REQUEST` | It returned 500 | None |
| Login lockout | Keyed on username and peer IP | No proxy headers are trusted | Behind a proxy it is per username, so someone can lock a user out |
| `PUT /api/brands/{brand}` | Creates a row for any brand name | No brand list exists | A typo adds a row |

- **Alternatives:** follow the documents literally.
- **Files:** `app/api/`, `app/conversation/turn_service.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 10 §2–§3.4. The login lockout row is open question api-1 in LLD README §10.

### DEV-027: Chat, live update and metrics details
- **Reference:** LLD 10 §2–§3, HLD §4.5. **Actual:**

| Design | Built | Reason | Impact |
|---|---|---|---|
| Chat event data | No `contact_key`; only `resync` sets `event:` | No need to send it | Client reads the default event |
| HLD §4.5 event payloads | `conversation_id`, without the extra fields | The client fetches the detail | One more request |
| Metrics range | `from` and `to` required; no offset means IST; `to` exclusive; years 1970–9000 (else 400 `BAD_RANGE`) | Unambiguous ranges | None |
| Metrics shape | Durations in seconds, `handed_over` keyed by reason, adds `channel`, `by_channel` always present | Easier to chart | None |
| Thread messages | 100 a page with `next_cursor` | Bounded responses | None |
| Stream on logout or expiry | An open stream is not ended | Not specified | It receives events until it reconnects |
| `?after=` | By creation time | As the schema allows | A delayed reply could be skipped until reload |

- **Alternatives:** follow the documents literally.
- **Files:** `app/api/`, `app/db/repos/chat.py`, `app/db/repos/metrics.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 10 §3.5–§3.7, HLD §4.4–§4.5.

### DEV-028: Frontend details
- **Reference:** LLD 10 §2–§3.11, mock-ups. **Actual:** `assigned_to` is shown as "You" or "User #n" (no endpoint maps ids to names); filter chips have no counts (the list returns no total); search matches an exact AWB or NDR ID only; the thread header reads the whole thread list (no single-thread endpoint); the chat refetches the thread on each event.
- **Impact:** cosmetic, plus extra requests. **Files:** `frontend/`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 10 §3.12.

### DEV-029: Raw PII purge
- **Reference:** LLD 01 §3.6, SD-26. **Actual:** dry run unless `--apply`; `--before` is required; also purges NDR addresses and courier remarks, all text of address chats and messages from unknown senders; skips conversations mid-turn or with an unsent write.
- **Reason:** the purge cannot be undone, and masking alone misses names. **Alternatives:** follow the LLD. **Files:** `app/jobs/purge.py`, `app/db/repos/purge.py`, `app/cli.py`.
- **Status:** Approved (project owner, 2026-12-25; SD-48).
- **Resolved in:** LLD 01 §3.6.

### DEV-030: Discount replies and phrased opt-outs
- **Reference:** LLD 05 §3.7, DEV-005, requirements §3. **Actual:** a discount or refund ask in the prepaid or refusal flow now gets the list of allowed fixes, cancel last. A message made only of opt-out phrases and politeness now opts out in every flow, not only the address flow.
- **Reason:** 17 gold `no_promise` cases failed; phrased opt-outs depended on the model outside the address flow. **Files:** `app/conversation/decide.py`, `app/understanding/rules.py`.
- **Status:** Approved (project owner, 2026-12-25).
- **Resolved in:** LLD 05 §3.7, LLD 06 §3.3.

### DEV-031: Per-model modules and USD cost
- **Reference:** LLD 06 §3.6, LLD 01 §3.5, LLD 10 §3.6, HLD §4.4 and §4.8, ARCHITECTURE §11.
- **Designed:** two providers behind one port, chosen by `LLM_PROVIDER`; one price per token kind from `PRICE_LLM_*` in rupees.
- **Actual:** `app/llm/` holds one module per feature (completion, usage, errors, retry, prompts, limits, pricing) and a registry of models. Only `deepseek-flash` is registered; Gemini is removed. Prices are in code, in US dollars, as ranges. `cost_inr` is no longer written.
- **Reason:** SD-49, and the owner's requirement that a model cannot be swapped by configuration without its integration code.
- **Alternatives:** keep one provider port with prices in the environment.
- **Impact:** a new model or a price change needs a code change. The metrics, console and chat cost fields changed shape. Limits are declared, not enforced. A call with no usage (timeout, 429) still has no cost row.
- **Status:** Approved by the project owner with the phase 13 plan (2026-12-24).
- **Resolved in:** LLD 06 §3.6, LLD 01 §3.5, LLD 10 §3.6, LLD README §8 L4, HLD §4.8 and §4.13, ARCHITECTURE.md §11.

### DEV-032: Graders' keys stored encrypted
- **Reference:** Arch §4.5 and §7, HLD T18, LLD 02 §3.7.
- **Actual:** the grader's TMS key is also sealed into `eval_key` until 7 days after the last eval call.
- **Reason:** restarts are expected during grading, and a restart expired every open eval session.
- **Alternatives:** keep keys in memory only and rely on graders calling the start endpoint again.
- **Impact:** graders' keys are in the database and its backups, sealed with `PII_ENCRYPTION_KEY`. One web process is still needed. Desk actions on an eval conversation after a restart still need an eval message first.
- **Status:** Approved by the project owner (2026-12-25).
- **Resolved in:** LLD 01 §1.6, LLD 02 §3.7, LLD 10 §3.9, HLD §2.3, ARCHITECTURE.md §4.5 and §7.

### DEV-033: Ingestion design replaced before the code
- **Reference:** ARCHITECTURE §6.1, T15, T22, T32; LLD 03, LLD 01 §1.11, LLD 02 §3.8, LLD 05 §3.10, LLD 08 §3.3.
- **Designed:** tail poll, backward sweep, closed check and catch-up; every record read on its own; only the poller sets `tms_status`.
- **Actual:** as designed since phase 14 was built (2026-12-27). Before that, the code ran an ID cursor with a common prefix, a forward sweep with closure lookups, and a check of the TMS total against our open count, and write-back also set `tms_status`.
- **Reason:** the change takes several sessions (phase 14). The documents describe the target so that each session can build from them.
- **Alternatives:** change the documents step by step with the code.
- **Impact:** none left. Migration `0008` drops the columns of the earlier poller (LLD 01 §1.11).
- **Files:** `app/ingestion/`, `app/tms/`, `app/writeback/executor.py`, `app/conversation/turn_service.py`, `app/db/`.
- **Status:** Approved by the project owner with phase 14 (2026-12-27). Closed: the code follows the design.
- **Resolved in:** phase 14.

### DEV-034: SD-66 to SD-76 and SD-78 decided but not built
- **Reference:** `PROJECT_REQUIREMENTS.md` §2 client rules and §3; SD-66 to SD-68, SD-70 to SD-76 and SD-78.
- **Required:** the rules for somebody else who answers, a customer who has died, messages about danger, two fixes in one message, a request for another language, a rider's fault that a new day solves, a parcel that has already come, a fixable code with a lost or damaged parcel in the remark, one day for two parcels, an apology after a close for abuse, and a reminder and hand-over when a customer goes silent after having replied.
- **Actual:** built, with the exception in DEV-035. SD-69 (items are always named) was already so.
- **Reason:** the project owner first asked for test cases only, then for the fixes recommended in `docs/EVAL_REPORT.md`, which include these rules.
- **Alternatives:** none.
- **Impact:** tested with unit, integration and stand-in chats; not yet measured on a real model.
- **Status:** Proposed.
- **Resolved in:** `app/conversation/`, `app/understanding/`, `app/llm/prompts/`, `app/domain/`, ARCHITECTURE.md, LLD 04, 05, 06, 07 and 09.

### DEV-035: Some decided rules don't apply while an address is being collected
- **Reference:** `PROJECT_REQUIREMENTS.md` §2 client rules; SD-66, SD-67, SD-70, SD-71, SD-73.
- **Required:** the rules for somebody else who answers, a death, a day given with a new address, a request for another language and a parcel that has already come.
- **Actual:** while the flow is ADDRESS no model reads the message (SD-05), so these are not recognised. The chat goes on as an address chat, and ops gets it after 3 failed tries (SD-64). A customer already known to be somebody else is still held to SD-66.
- **Reason:** address text never goes to a model.
- **Alternatives:** word lists for each case in the four languages; sending masked address-flow messages to the model, which changes SD-05.
- **Impact:** for example, "reply in English, not Tamil" during the address step gets the question in Tamil again (chat E-SPEAK-002).
- **Status:** Proposed.
- **Resolved in:** open.
