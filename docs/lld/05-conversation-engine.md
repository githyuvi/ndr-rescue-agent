# LLD 05: Conversation engine (`TurnService`)

Implements ARCHITECTURE.md §4.2 (a customer turn), §4.4 (state machine, flows, interrupts), §4.5 (eval turns), invariant I4 (only `TurnService` changes a conversation, under its lease) and T1–T4. Decisions come from SD-04, SD-09 to SD-13, SD-15, SD-19, SD-20, SD-22, SD-25, SD-30, SD-32 to SD-34, SD-41 to SD-43, SD-46, SD-53 to SD-55 and SD-58 to SD-63. Code: `app/conversation/` (`turn_service.py`, `decide.py`, `flows.py`, `types.py`, `lease.py`).

The engine has three layers:
1. `TurnService` (`turn_service.py`): the I/O shell. It takes the lease, loads the context, calls Understanding and Domain rules, commits, runs writes and hands replies to the gate. Lock order in every transaction: shipment (write-back), then conversation, then contact.
2. `decide()` (`decide.py`): a **pure** function from (context, observation) to a `Decision`. It does no I/O and reads time only from the context. Every flow, interrupt and edge case is tested against it with table-driven tests.
3. Flow tables (`flows.py`): data that `decide()` reads, such as the first question of each flow and which write and outcome it leads to.

## 1. Data structures (`app/conversation/types.py`)

### 1.1 Context loaded for a turn

```python
@dataclass(frozen=True)
class TurnContext:
    conv: ConversationRow
    ndr: NdrFacts            # tenant_ref, ndr_id, awb, brand, reason_code, courier_remark, payment_mode,
                             # cod_amount, city (revealed), item (first item name, or "order"),
                             # items ((name, qty), ...), address_hint (07 §3.2), closed_in_tms
    contact: ContactFacts    # id, opted_out (fresh read), preferred_language
    brand: BrandConfig
    draft: Draft             # revealed from conv.draft_enc; a fresh Draft if unreadable (§4)
    writes: WritesSummary    # per action: the latest write, if any
    now: datetime            # one clock read per turn
    superseded: bool = False # CLOSED, and another conversation is active for the same NDR

@dataclass(frozen=True)
class WritesSummary:
    by_action: Mapping[Action, WriteRow]          # latest row per action
    def applied(self, a: Action) -> bool: ...      # confirmed or reconciled
    def active(self, a: Action) -> bool: ...       # pending or sent
    def any_active(self) -> bool: ...
    def any_fix_applied(self) -> bool: ...         # reattempt, address or payment_mode applied
```

`ndr.reason_code` is `known_reason(ndr_event.reason_code)` (07 §3.5), or else the reason in `conversation.understood_reason` (§3.2). It is `None` while the reason is unknown (SD-58). A raw TMS value never fails the load.

The recent turns for the LLM are not part of the context: `TurnService` reads and masks them only when the LLM is called (§3.4).

### 1.2 Question keys and tries

```python
class Question(StrEnum):
    DAY = "day"; SLOT = "slot"; ADDRESS = "address"; PINCODE = "pincode"; ACCEPTANCE = "acceptance"
    REASON = "reason"; OPTIONS = "options"; CONFIRM = "confirm"
    ORDER = "order"; WHAT_WRONG = "what_wrong"; WHOSE = "whose"     # only in GENERAL (SD-59, SD-62)
MAX_TRIES = 3             # SD-22
OFF_TOPIC = "off_topic"   # a key in tries that is not a question
MAX_OFF_TOPIC = 3         # SD-61, in decide.py
```

`tries[question]` goes up by one for each reply that does not move that question forward: unclear, a discount ask, an invalid detail, or an LLM failure. When it reaches 3, the conversation is handed over with reason `tries_exhausted` (SD-22). Progress does not reset the counter. Each question has its own counter.

`tries["off_topic"]` counts off-topic messages in a row (SD-61). They cost no try of the question, and any other message removes the count.

### 1.3 Draft (stored encrypted in `conversation.draft_enc`)

`AddressDraft`, `AddressProposal` (07 §1.2) and `DayExpr` (07 §1.1) live in `app.domain`, which must stay pure.

```python
class ReattemptProposal(BaseModel): kind: Literal["reattempt"]; date: date; slot: Slot
class PrepaidProposal(BaseModel):   kind: Literal["prepaid"]
class CancelProposal(BaseModel):    kind: Literal["cancel"]; cause: Literal["not_ordered","customer_cancel"]
Proposal = Annotated[ReattemptProposal | AddressProposal | PrepaidProposal | CancelProposal, Field(discriminator="kind")]

class Draft(BaseModel):            # frozen, extra="forbid"
    question: Question | None = None
    day: DayExpr | None = None; slot: Slot | None = None
    address: AddressDraft = AddressDraft()
    proposal: Proposal | None = None
    refusal_hint: Literal["not_ordered","refused_at_door"] | None = None
    by_other: bool = False          # somebody else than the customer has written (SD-66)
    deceased: bool = False          # SD-67
    wants_prepaid: bool = False     # asked for with a day, offered once that is booked (SD-70)
    asked_language: Language | None = None     # SD-71
```

A day is stored as the resolved calendar date (`CalendarDay`), never as the customer's words, so "tomorrow" does not move overnight.

### 1.4 Observation, signal and decision

```python
@dataclass(frozen=True)
class Observation:
    now: datetime
    language: Language                 # 06 §3.2
    rule: RuleResult | None = None     # 06 §1.2; None for a message without text
    understanding: Understanding | None = None
    gateway_failed: bool = False
    address: AddressParse | None = None     # 07 §1.2, merged with the draft
    pincode: PincodeResult | None = None    # 07 §1.3
    non_text: bool = False
    yes_word: bool = True              # a word that says yes is in the customer's text (06 §3.3)
    holds_address: bool = False        # the masker hid an address in it

class Sig:   # what the customer said (§3.7.1)
    Stop; Abuse; CallbackRequest; Cancel(not_ordered: bool); Discount; ChangeBooking; OffTopic; NonText
    Unclear; Yes; No; Schedule(day: DayExpr | None, slot: Slot | None); AddressGiven; AddressOk
    PrepaidAccept; PrepaidDecline; Reason(reason: RefusalReason)
    WrongNumber; AskWhy; OtherRequest; Redeliver     # Redeliver: wants the delivery, named no day or slot
    Bereaved; AlreadyReceived; LanguageRequest

# app/core/replies.py (in core, so decide() can build them)
@dataclass(frozen=True)
class TemplateRef: key: str; values: Mapping[str, Any]
@dataclass(frozen=True)
class ReplySpec:
    parts: tuple[TemplateRef, ...]     # joined into one message (09 §1.3)
    kind: Literal["reply","opener","reminder","stop_confirm","handover"] = "reply"

@dataclass(frozen=True)
class WriteRequest:
    action: Action; payload: Mapping[str, Any]      # the body as a dict; write-back builds the model

@dataclass(frozen=True)
class Decision:
    changes: ConversationChanges = ConversationChanges()   # 01 §3.1; never mode, assigned_to or the draft
    draft: Draft | None = None         # sealed by the caller; None = unchanged
    replies: tuple[ReplySpec, ...] = ()
    writes: tuple[WriteRequest, ...] = ()
    timeline: tuple[TimelineSpec, ...] = ()
    jobs: tuple[NewJob, ...] = ()
    suppress_contact: bool = False
    alerts: tuple[AlertKind, ...] = ()

@dataclass(frozen=True)
class SettledWrite:                    # input of decide_after_write
    action: Action; result: WriteResult; source: Literal["agent","human"] = "agent"; payload: Mapping[str, Any] = {}
```

`decide` adds no jobs for the STOP plan and seals nothing: `TurnService` adds the `stop_plan` job (§3.5) and seals the draft, so `decide` stays free of keys and I/O.

### 1.5 Results

```python
@dataclass(frozen=True)
class TurnResult:
    state_after: State
    outcome: Outcome | None = None
    outbound: tuple[MessageRow, ...] = ()     # in send order; the eval hook reads their text
    writes: tuple[WriteStatusView, ...] = ()  # {write_id, action, status, reject_code}

class StopPlan(BaseModel):            # app/core/records.py, stored in conversation.stop_plan
    created_at: datetime
    steps_done: list[Literal["opt_out"]] = []     # STOP never writes an RTO (SD-41)
    awaiting: list[str] = []                       # write ids in flight at STOP: they go first (SD-46)
```

## 2. Method signatures

```python
class TurnService:
    def __init__(self, *, db, settings, clock, crypto, recorder, queue, gate, writeback, brands,
                 tms: TmsClientFactory, gateway: LlmGateway, rules: Rules,
                 composer: ReplyComposer | None = None) -> None: ...
    leases: LeaseManager
    async def start(self, conversation_id: str, *, deadline: Deadline) -> TurnResult: ...
        """First contact (F1 stage 5, or the eval start). Sends the opener, or hands over unseen (SD-60)."""
    async def handle_inbound(self, conversation_id: str, message_id: str, *, deadline: Deadline,
                             wait: Deadline | None = None) -> TurnResult: ...
        """One customer turn (F2 in the worker, F3 inline in the web process). wait: lease wait."""
    async def on_timer(self, conversation_id: str, kind: Literal["reminder","handover"]) -> TurnResult: ...
    async def on_write_settled(self, conversation_id: str, write_id: str) -> TurnResult: ...
    async def on_ndr_closed(self, conversation_id: str) -> TurnResult: ...
    async def advance_stop_plan(self, conversation_id: str, *, deadline: Deadline) -> TurnResult: ...
    async def desk_action(self, conversation_id: str, user: DeskUser, action: DeskAction,
                          payload: Mapping[str, Any], *, deadline: Deadline) -> WriteStatusView: ...   # 10 §3.4
    async def ops_resolved(self, conversation_id: str, user: DeskUser, note: MaskedText) -> None: ...

DeskAction = Literal["reattempt", "address", "prepaid", "rto", "opt_out"]

# decide.py (pure)
def decide(ctx: TurnContext, obs: Observation) -> Decision: ...
def decide_after_write(ctx: TurnContext, results: Sequence[SettledWrite], *, live: bool) -> Decision: ...
def decide_refused(ctx: TurnContext, reason: RefusalReason) -> Decision: ...
def stop_decision(ctx: TurnContext) -> Decision: ...
def not_fixable_decision(ctx: TurnContext) -> Decision: ...        # SD-60
def no_reply_decision() -> Decision: ...                            # SD-12, SD-78
def reminder_decision(ctx: TurnContext) -> Decision: ...            # SD-78: repeats the open question
def left_with_ops(conv: ConversationRow) -> bool: ...              # SD-63: the agent never speaks again
def can_reopen(ctx: TurnContext) -> bool: ...                      # SD-63, SD-76: after a polite close
def classify(obs: Observation) -> Sig: ...
def map_clock(clock_time: str | None) -> Slot | None: ...

# flows.py (pure)
def initial_flow(reason: ReasonCode | None, remark: str | None, brand: BrandConfig) -> tuple[Flow, Draft]: ...
def opener_key(flow: Flow, reason: ReasonCode | None) -> str: ...
def opener_language(preferred: str | None, brand_languages: Sequence[Language]) -> Language: ...

# lease.py
class LeaseManager:
    def __init__(self, db: Database, recorder: Recorder, clock: Clock) -> None: ...
    owner: str                                    # "<pid>-<random hex>"
    async def acquire(self, conversation_id: str, *, wait: Deadline | None = None) -> LeaseGrant: ...
        """wait None: one try. Otherwise polls every 200 ms until the wait deadline. Raises ConversationBusy."""
    async def release(self, grant: LeaseGrant) -> None: ...
    def hold(self, conversation_id: str, *, wait: Deadline | None = None) -> AsyncContextManager[LeaseGrant]: ...
        """Acquire, yield, always release. FencingLost inside: alert lease_lost, then ConversationBusy."""
TTL_S = 60
```

Errors: `ConversationBusy` (409 `CONVERSATION_BUSY`), `ConversationNotFound` (404 `CONVERSATION_NOT_FOUND`), `EvalSessionExpired` (409, 02 §2.1), `NotAssigned` (403 `NOT_ASSIGNED`), `InvalidAction` (422 `VALIDATION_FAILED`), `WriteNotAllowed` (409 `LEDGER_REFUSED`), `NoTransition` (a bug, §4). There is one lease error: a busy lease and a lost fence both become `ConversationBusy`.

Turn budgets inside a turn: the LLM call at most 12 s, the pincode check and each write at most 35 s, all capped by the caller's deadline. 35 s lets one `Retry-After` wait of up to 33 s [Obs] finish.

## 3. Algorithms

### 3.1 Flow table (data in `flows.py`)

| Flow | First question | Opener (09 §1.3) | Write after "yes" | Outcome on success |
|---|---|---|---|---|
| RESCHEDULE | DAY | `opener.<REASON>` (asks for a day and slot) | `reattempt {date, slot, note}` | `rescued_reattempt` |
| ADDRESS | ADDRESS | `opener.ADDRESS_ISSUE` (asks for house/line1, landmark and pincode) | `address {line1, landmark, city, pincode}` | `rescued_address` |
| PREPAID | ACCEPTANCE | `opener.COD_NOT_READY` (offers to switch to online payment) | `payment_mode {mode: prepaid}` | `rescued_prepaid` |
| REFUSAL | REASON | `opener.CUSTOMER_REFUSED` (asks why the order was refused) | the chosen fix's write, or `rto` | the fix's outcome, or `rto` |
| CANCEL | CONFIRM | none (only reached mid-conversation) | `rto {reason}` | `rto` |
| GENERAL | ORDER | `opener.general` (shows the order and asks if it is right) | none: it leads to another flow | none |

`initial_flow(reason, remark, brand)`:
- `None`, the reason is unknown → GENERAL (SD-59).
- `CUSTOMER_NOT_REACHABLE`, `FUTURE_DELIVERY_REQUESTED` → RESCHEDULE.
- `ADDRESS_ISSUE` → ADDRESS. If the brand doesn't allow `address`, RESCHEDULE.
- `COD_NOT_READY` → PREPAID. If the brand doesn't allow `prepaid`, RESCHEDULE with COD kept.
- `CUSTOMER_REFUSED` → REFUSAL, with `refusal_hint` from the remark (case-insensitive, trimmed): "Customer says not ordered" → `not_ordered`; "Refused at door" → `refused_at_door` [Derived].
- The draft starts with `question` = the flow's first question.

`opener_key(flow, reason)`: `opener.reschedule` when the reason had its own fix but the brand forced RESCHEDULE, so the opener never offers a fix the brand does not allow; `opener.general` when the reason is `None`; otherwise `opener.<REASON>`.

RTO and opt-out can't be switched off per brand (07 §3.4). When no allowed action fits, the flow handlers hand over with `no_allowed_action` (§3.8).

### 3.2 First contact (`start`)

```text
with lease (no wait; first_contact job: ConversationBusy → Requeue(1)):
  ctx = load
  if state == NEW, mode == agent, not opted out, the channel can initiate, and ndr.reason_code is None:
      reading = read_reason(ctx)                                    # below; it can take seconds
      ctx = load again, with reason_code = reading.reason           # a STOP or a takeover may have come in
  guard: state == NEW and mode == agent, else return
  if contact.opted_out:                    # an earlier STOP on this contact (Q8)
      commit: state CLOSED, outcome opted_out, outcome_reason 'suppressed_contact', resolved_at,
              timeline CONVERSATION_CLOSED; no message, no TMS write
      (opened_at stays null, so this NDR does not count as attempted)
      return
  if not gate.capabilities(channel).can_initiate: return     # a provider that needs the customer first (09 §3.6)
  if reading == NOT_FIXABLE or parcel_is_gone(ndr.courier_remark):  # SD-60, SD-74 (07 §3.5)
      apply not_fixable_decision: HANDED_OVER, outcome handed_over, outcome_reason and needs_ops_reason
              'not_fixable', timeline HANDED_OVER; no message, no reminder job; opened_at stays null
      return
  (flow, draft) = initial_flow(...); lang = opener_language(contact.preferred_language, brand.languages)
  apply Decision(state OPENED, flow, draft, opened_at = now, language = lang,
                 replies = [ReplySpec([opener_key(flow, reason)], kind='opener')],
                 jobs = [reminder job (04 §3.4)], timeline = [CONVERSATION_OPENED {flow}])
  # a reading is stored as understood_reason in the same commit as the opener or the handover
```

`read_reason(ctx)` (SD-58), only for a code that `known_reason` (07 §3.5) does not know:
1. The code and the courier remark are masked like a customer message (§3.4) and go to `gateway.read_reason` (06 §3.5), for at most 12 s.
2. A blank code with a blank remark is `UNKNOWN` without a call. A `GatewayError` is `UNKNOWN`: first contact does not wait for the model.
3. `COD_NOT_READY` for an order that is not COD is `UNKNOWN`: no cash was due, so the opener would be false (SD-64).

The commit moves the conversation out of `NEW`, so a second run of the job neither calls the model nor sends anything.

The values of `opener.general` are `awb`, `items`, `address` (`ndr.address_hint`, without the house or flat number) and `payment` (mode and COD amount).

`opener_language` (SD-15, SD-25, SD-30, SD-58):
1. `read_language(preferred)` (07 §3.5) reads the TMS value, which can be any text. Empty or not understood → `en`. Each language uses its own script; only Hinglish (Hindi and English mixed) uses Latin script.
2. If that language is in the brand's list, use it. If not, use the brand's first listed language. The brand list limits the opener only (SD-25).

Eval start runs the same `start` inline, on the `eval` channel. The opener is returned in the HTTP response, which counts as first contact (SD-23).

### 3.3 A customer turn (`handle_inbound`)

```text
handle_inbound(cid, mid, deadline, wait):
  1  with lease (wait; worker passes none, so ConversationBusy → Requeue(1)):
  2    ctx = load(cid); msg = message(mid)
       if msg belongs to another conversation, or msg.processed_at is set: return     # job ran twice
  3    obs = observe(ctx, msg, deadline)                                 # §3.4
  4    if mode == HUMAN and classify(obs) is not Stop:
          mark msg processed; return                                    # stored and shown; no agent reply
       # STOP is handled the same way during a takeover (SD-32)
  5    d = decide(ctx, obs)
  6    apply d (§3.5), marking msg processed and storing the detected language   → write handles
  7    for each handle: result = writeback.execute(handle, deadline = min(deadline, 35 s), P0)
       if any: d2 = decide_after_write(load(cid), results, live = channel != 'eval'); apply d2
  8    advance the STOP plan if the conversation is now STOPPING (§3.6)
  return TurnResult
```

Takeover needs no lease (10 §3.4). If a desk user takes over during steps 3–8, the gate blocks every agent reply (I3), and the fenced commit never touches `mode`.

### 3.4 Observe (I/O, before the pure decision)

```text
observe(ctx, msg, deadline):
  if msg has no text, or only whitespace: return Observation(non_text = True, language = conv.language or en)
  rule = rules.check(text, state, flow, conv.language)              # 06 §3.3; see "plain yes" below
  llm_allowed = flow != ADDRESS                                       # address text never reaches the LLM (SD-05, SD-64)
                and state not in (NEW, STOPPING)
                and (state != CLOSED or outcome in rescued_*          # D11: only to spot a change request
                     or can_reopen(ctx))                              # SD-63, SD-76
  if rule is NeedsLLM and llm_allowed:
      known = contact name and phone, NDR address and its hint, draft landmark and line1 (06 §3.4)
      masked = masker.mask(text, known)
      recent = the last 4 visible messages before this one, masked too (06 §3.4)
      u = gateway.understand(UnderstandInput(masked, recent, flow, state, expecting, language_hint), ≤ 12 s)
      a GatewayError gives gateway_failed = True
  if rule is AddressText:
      addr = parse_address(text, draft.address)                       # 07 §3.2
      if addr has a well-formed pincode and mode == agent and state not in (CLOSED, STOPPING):
          pin = check_pincode(candidate, own or eval TMS client, ≤ 35 s)   # 07 §3.3
  language = the language asked for, when this message asks for one (SD-71)
             else draft.asked_language, when the text is in Latin letters or has none
             else derive_language(detect_script(text), u, text, conv.language, rules)   # 06 §3.2
  yes_word = rules.has_yes(text); holds_address = the masker replaced an address
```

**Plain yes or no.** The rules read them only in `CONFIRMING`. They get that state also while the current question is `ORDER`, so the usual answer to the general opener needs no LLM (SD-59), and while a prepaid switch is offered after a booking (SD-54).

`UnderstandInput` (06 §1.4): `flow` is `reschedule`, `prepaid`, `refusal`, `cancel`, or `generic` for the others. `state` is the conversation state if it is one the LLM knows (`OPENED`, `REMINDED`, `COLLECTING`, `CONFIRMING`, `CLOSED`), else `COLLECTING`. It is also `COLLECTING` after an off-topic or abuse close, because `CLOSED` tells the model that a booking is done. `expecting` follows the current question (`CONFIRM` while there is a proposal): `DAY` → day and slot, `SLOT` → slot, `ACCEPTANCE` → acceptance, `REASON`, `OPTIONS` and `WHAT_WRONG` → reason, `CONFIRM` and `ORDER` → yes or no, `WHOSE` → whose order it is.

### 3.5 Commit, then send (D1)

`_apply(decision)`, one transaction:
1. For each requested write: `writeback.request(tx, conv, action, payload, source='agent')` (08 §2). If the ledger **refuses** it, the decision is replaced by `decide_refused(ctx, reason, action)` (§4) in the same transaction, so the `WRITE_REFUSED` timeline entry is kept.
2. The fenced commit of the changes (01 §3.1), with the sealed draft if it changed, the detected language if none was set, and `last_message_at` when a reply is queued.
   When the state becomes `CLOSED` with any outcome but `closed_in_tms`, the NDR gets `handled_by_us = true` (SD-55). When a polite close is reopened, it goes back to `false`.
3. `suppress_contact`: `contacts.set_opted_out`.
4. One `message` row per `ReplySpec`, composed now with `delivery = queued` (09 §3.1). A guardrail block is recorded (09 §3.2).
5. Timeline events, then jobs. A reply that leaves a question open (`COLLECTING` or `CONFIRMING`, mode agent) to a customer who has written adds a silence timer for their last message: `reminder`, or `handover` if the chat has had its reminder (SD-78, 04 §3.3). When the state becomes `STOPPING` on a non-eval conversation, a `stop_plan` job is added (04 §1.1).
6. Alerts named by the decision, each with the conversation id.
7. The inbound message is marked processed; `conversation.updated` is notified if anything changed.

After the commit, `OutboundGate.send(message_id)` runs for each new message, in order. The gate reads opt-out and mode fresh (I3). A retryable send error enqueues `send_message` (04). A crash between the commit and the send is recovered by the maintenance sweep (04 §3.5).

### 3.6 STOP (SD-09, SD-20, SD-41, SD-43, SD-46)

**Fast path when the message is stored (D6).** When an inbound text matches the exact STOP rule (06 §3.3), the transaction that stores it (09 §3.5) also sets `customer_contact.opted_out = true`. From that commit on, the gate blocks every message to that contact except the one STOP confirmation, including replies that were composed before the STOP arrived.

**The STOP turn** (`stop_decision`, also used by the desk opt-out):
```text
if state == STOPPING, or (state == CLOSED and outcome == opted_out): no change
if superseded: outcome opted_out, still CLOSED, needs_ops('stop_opt_out_failed'), and the rest as below
        # one active conversation per NDR: this one cannot go to STOPPING, so the desk makes the TMS opt-out
awaiting = ids of the active writes other than opt_out          # SD-46: they go first
Decision(state STOPPING, stop_plan = StopPlan(now, awaiting), proposal cleared, suppress_contact = True,
         replies = [stop_confirm], timeline = [OPTED_OUT])
```

The check is on **this** conversation. A contact who is already opted out because of another shipment still gets this shipment's TMS opt-out written, and no second confirmation: the gate lets only one `stop_confirm` through per contact (09 §3.3, SD-43).

**Advancing the plan** (`_advance_stop`, under the lease; inline after the STOP turn, then by the `stop_plan` job every 30 s, and from `on_write_settled`):
```text
if state != STOPPING: return
for each action in Action order (RTO last) with an active write, other than opt_out:   # SD-20, SD-46
    execute it; if still Pending: wait (below); return
if 'opt_out' not in plan.steps_done:
    request opt_out (source agent, or human for the desk); Refused → failed
    else execute it; Pending → wait; Rejected or Failed → failed
lost = any write in plan.awaiting ended rejected or failed
commit: state CLOSED, outcome opted_out, resolved_at, steps_done = [opt_out],
        needs_ops = 'stop_opt_out_failed' if failed, else 'stop_write_failed' if lost,
                    else kept if left_with_ops (still theirs, SD-64), else cleared;
        timeline CONVERSATION_CLOSED {outcome: opted_out}

wait: live → return (the stop_plan job runs again in 30 s); eval → needs_ops('stop_unsettled'), return
```

STOP never writes an RTO (SD-41). The customer gets exactly one message, the STOP confirmation. It goes out right after the STOP turn's commit and does not wait for the TMS (Arch §7: suppression takes effect whatever the TMS returns).

### 3.7 `decide()`: interrupt precedence, then the flow

```text
decide(ctx, obs):
  sig = classify(obs)                                # §3.7.1
  if sig is Yes, not obs.yes_word and there is a proposal:          # no write on a doubtful yes
      a re-attempt proposal and the reading has a day or slot: sig = Schedule
      else if obs.holds_address: sig = Unclear
  if the reading also wants prepaid, sig is PrepaidAccept and it has a day or slot: sig = Schedule   # SD-70
  if sig is Stop:             return stop_decision(ctx)
  if state == NEW:            return no change       # nothing has been said to the customer yet
  if left_with_ops(conv) or draft.deceased:
                              return only the abuse flag if sig is Abuse, else no change     # SD-63, SD-67
  if sig is Abuse:            return abuse(ctx)
  if sig is CallbackRequest:  return callback(ctx)
  if sig is Bereaved:         return bereaved(ctx)             # SD-67
  if state == CLOSED:         return closed(ctx, obs, sig)     # D11
  if state == STOPPING:       return no change                 # STOP already in progress
  if sig is not OffTopic:     remove tries[off_topic]
  if state == WRITING:        return reply write_pending_notice
  if state == HANDED_OVER:
      if outcome_reason == write_unresolved and a write is active: return reply write_pending_notice
      resume                                         # SD-22(c); a takeover never reaches here (§3.3)
  elif state in (OPENED, REMINDED): state = COLLECTING
  handle(sig, obs)

handle(sig, obs):
  if the reading says somebody else is writing: draft.by_other = true           # SD-66, kept for the chat
  if draft.by_other and the message is not theirs to send:                      # below
      drop the proposal; handover(other_request); return
  if the reading also gives a new address, and sig is Schedule, Reason, Redeliver or ChangeBooking:   # SD-70
      address not allowed: handover(other_request)
      else say day_not_chosen; switch to ADDRESS; ask_address; return
  if sig is Schedule:
      also prepaid: draft.wants_prepaid = true (somebody else: needs_ops(other_request) instead)   # SD-70
      also another parcel: say other_parcel_notice                             # SD-75
  match sig:
    WrongNumber:   handover(wrong_number)                           # SD-62; never a TMS write
    OtherRequest:  handover(other_request)                          # SD-60
    AlreadyReceived: drop the proposal; handover(other_request) with received_notice      # SD-73
    LanguageRequest: draft.asked_language = the wanted one; ask the current question again, no try.
                     The same language asked for twice is ask_again()                    # SD-71
    AskWhy:        ask_why(obs)                                     # below
    Cancel(n):     if already confirming a cancel: ask_again()     # a second "cancel" counts a try
                   if n: not_ordered()                              # below
                   if q == WHOSE: ask_again(clarify)                # a stranger must not cancel it
                   else confirm_cancel(not_ordered = False)         # interrupt: cancel
    Discount:      if the message also names a day or slot: decline_discount + the flow with Schedule
                   else decline_discount(ctx)                       # interrupt: discount, below
    OffTopic:      off_topic()                                      # interrupt: off-topic, below
    NonText:       ask the current question with ask_text_only     # no try
    ChangeBooking: the flow with Schedule if a day or slot was said, else ask_again(clarify)
    Unclear:       ask_again(clarify)                               # also for an LLM failure
    Redeliver:     outside GENERAL: ask_again(clarify)
    otherwise:     FLOW[flow](sig, obs)                             # §3.8

ask_again(prefix…): q = current question (CONFIRM while confirming a proposal)
                    say prefix; tries[q] += 1; at 3: handover(tries_exhausted)
                    else ask q again (or repeat the confirmation)
```

**Somebody else** (SD-66) may book a new delivery day and nothing more. Not theirs: `Cancel`, `PrepaidAccept`, `AddressGiven`, `Reason(address_wrong | not_ordered | no_cash)`, a new address with a day, and a `Yes` that confirms a proposal other than a re-attempt.

**Bereaved** (SD-67): one `condolence(ops_contact)`, proposal cleared, `draft.deceased` set, then ops with `other_request` and no write. After it the agent says nothing. In `CLOSED` after a rescue, `WRITING` and `HANDED_OVER` it sets `needs_ops` and says the same; a polite close is reopened first; `STOPPING` and other closed chats stay silent.

**Abuse** (SD-33, SD-42): sets `abuse_flag` and records `ABUSE_FLAGGED` in every state. In `CLOSED` and `STOPPING` nothing else happens: a rescued outcome stays (SD-13) and STOP must finish. In `WRITING` the reply is `write_pending_notice`, so the confirmed write is still applied. Otherwise: reply `abuse_close(ops_contact)`, proposal cleared, `needs_ops` cleared, `CLOSED` with outcome `abuse_closed`. No write.

**Callback request** (SD-34, never an opt-out): in `STOPPING` nothing; in `CLOSED` after a rescue only `needs_ops(callback_request)`; in `WRITING` `needs_ops(callback_request)` with `write_pending_notice`; in `HANDED_OVER` `needs_ops(callback_request)` with `handover_notice`; after a polite close, reopen, then `handover(callback_request)`; in any other state `handover(callback_request)`.

**Off-topic** (SD-61): `tries[off_topic] += 1`. The first two in a row: `steer_back` and the current question again, or the confirmation again with its proposal kept. The third: reply `off_topic_close(ops_contact)`, proposal cleared, `needs_ops` cleared, `CLOSED` with outcome `off_topic_closed`.

**Why was it not delivered** (`ask_why`, SD-62). We never invent a cause.
- The message also names a day or slot: the flow with `Schedule`, after `no_clear_reason` if the reason is unknown.
- The reason is known: `ask_again(clarify)`.
- The reason is unknown, in RESCHEDULE: `ask_again(no_clear_reason)`.
- The reason is unknown, in another flow: `no_clear_reason`, then switch to RESCHEDULE with `offer_reattempt`. If the brand does not allow a re-attempt: switch to GENERAL and list the options.

**Not ordered** (`not_ordered`, SD-04, SD-62). While the reason is unknown, the opener may have reached a stranger, who must not cancel somebody's order. So the first time, in whatever flow: switch to GENERAL and ask `WHOSE`. At `WHOSE`, in CANCEL, or when the reason is known: `confirm_cancel(not_ordered = True)`.

**Left with ops** (`left_with_ops`, SD-63): `outcome_reason` is `wrong_number`, or it is `not_fixable` and the conversation is not `CLOSED`. The agent never resumes and says nothing. STOP still works. Abuse sets only the flag and the timeline event. `outcome_reason` survives a desk write that fails, so that write does not bring the agent back.

**After a polite close** (off-topic SD-63, abuse SD-76; `_after_polite_close`): a message about the delivery reopens the conversation. `tries`, the outcome and `resolved_at` are cleared, the state is `COLLECTING`, `CONVERSATION_RESUMED` is recorded, and `handle` takes the message. The proposal went with the close: after CANCEL the question is `OPTIONS`, otherwise a question `CONFIRM` becomes the first question of the flow. There is no answer and no change:
- for `OffTopic`, `Unclear`, `NonText` and `LanguageRequest`, and for `Yes`, `No` and `Discount` without a day or slot;
- when `can_reopen` is false: the NDR is closed in the TMS, or another conversation is active for it (`superseded`).

**Closed** (D11): only after a `rescued_*` outcome, and only for `ChangeBooking`, `Cancel`, `Schedule`, `OtherRequest`, `Discount`, `AlreadyReceived`, an `Unclear` message that holds an address, or (after `rescued_address`) an address message that adds a field: reply `booking_stands(ops_contact)` (`received_notice` for `AlreadyReceived`) and set `needs_ops(change_request)`. The outcome stays as it is (SD-13). In every other case: no reply, no change. The message is stored and shown in the console.

**After a booked re-attempt** (SD-54, `_after_booking`): the conversation stays `CLOSED` with `rescued_reattempt` throughout. `PrepaidAccept`, from the customer (SD-66), when the order is COD, the brand allows prepaid and no payment-mode write is active or applied: the draft gets a `PrepaidProposal`, reply `confirm_prepaid`, timeline `CONFIRM_REQUESTED`. While that proposal is in the draft the rules read the message as in `CONFIRMING`. `Yes` then writes `payment_mode` (state `WRITING`); `No` or `PrepaidDecline` drops the proposal with no reply. Any other request (`ChangeBooking`, `Cancel`, `Schedule`, `OtherRequest`, `Discount`, `AlreadyReceived`, `AddressGiven`, `Reason`, a `PrepaidAccept` that cannot be done, an `Unclear` message that holds an address): `booking_stands(ops_contact)` (`received_notice` for `AlreadyReceived`) and `needs_ops(change_request)`. Anything else: no reply; an offered proposal is dropped.

**Resume** (SD-22c): every `tries` counter is reset, the outcome and `needs_ops` are cleared, the state becomes `CONFIRMING` if the draft has a proposal, otherwise `COLLECTING`, and `CONVERSATION_RESUMED` is recorded.

**Declining a discount** (requirements §3): when the current question is about payment, the reason, the options, or the order (`ORDER`, `WHAT_WRONG`), the reply is `decline_discount` followed by `refusal_options` listing a re-attempt (if allowed) and prepaid (if allowed and the order is COD), with cancel last, and `q = OPTIONS`; the try is counted on the current question. For any other question: `ask_again(decline_discount)`.

#### 3.7.1 `classify`

The code rule wins when there is one; the LLM's reading is used only for `NeedsLLM`.

| Source | Becomes |
|---|---|
| `rule = Stop` | `Stop` |
| `rule = Abuse` | `Abuse` |
| `rule = CallbackRequest` | `CallbackRequest` (SD-34) |
| `rule = Cancel` | `Cancel(not_ordered=False)` |
| `rule = Discount` | `Discount` |
| `rule = AddressOk` | `AddressOk` |
| `rule = Yes` or `No` | `Yes` or `No` |
| `rule = AddressText` | `AddressGiven` |
| `non_text` | `NonText` |
| no understanding, or `u.confidence < 0.5` | `Unclear` |
| `u.intent = stop` | `Stop` (LLM backup) |
| `bereavement` / `already_received` | `Bereaved` / `AlreadyReceived` |
| `language_request` | `LanguageRequest`; `OtherRequest` for a language that is not one of ours (SD-71) |
| `u.intent = callback_request` | `CallbackRequest` (LLM backup, SD-34) |
| `u.intent = abuse` | `Abuse` (LLM backup) |
| `cancel_order` / `not_ordered` | `Cancel(not_ordered = intent == not_ordered)` |
| `discount_or_refund` | `Discount` (a day or slot in `u.schedule` is still used) |
| `change_booking` | `ChangeBooking` |
| `wrong_number` / `ask_why` / `other_request` | `WrongNumber` / `AskWhy` / `OtherRequest` |
| `off_topic` | `OffTopic` |
| `confirm_yes` / `confirm_no` | `Yes` / `No` |
| `schedule` | `Schedule(u.schedule.day, slot or map_clock(u.schedule.clock_time))`; `Redeliver` if neither is set |
| `accept_prepaid` / `decline_prepaid` | `PrepaidAccept` / `PrepaidDecline` |
| `give_reason` | `Reason(u.refusal_reason)`; `Unclear` without a reason |
| `unclear` | `Unclear` |

`map_clock("HH:MM")`: before 12:00 morning, 12:00–15:59 afternoon, 16:00 onwards evening (H4, 07 §3.1).

### 3.8 Flow handlers

All are pure. "Ask" sets `q` and the state `COLLECTING`. Every branch that asks again uses `ask_again`, so the 3-try rule holds everywhere.

**Other signals** (DEV-011): a signal a flow has no row for goes to `other`:

| Signal | Decision |
|---|---|
| `Schedule`, outside RESCHEDULE, re-attempt allowed | Switch to RESCHEDULE and handle it there |
| `PrepaidAccept` or `Reason(no_cash)`, outside PREPAID, prepaid possible (allowed and COD) | Switch to PREPAID: propose it for `PrepaidAccept`, ask for acceptance for `no_cash` |
| `Reason(address_wrong)`, outside ADDRESS, address allowed | Switch to ADDRESS, `ask_address` |
| `Reason(not_ordered)` | `not_ordered()` (§3.7) |
| anything else | `ask_again(clarify)` |

Switching flows drops what was being collected for the old fix (day, slot, proposal) and sets `q` to the new flow's first question.

**RESCHEDULE** (if the brand does not allow `reattempt`: `handover(no_allowed_action)`)
| State / signal | Decision |
|---|---|
| `Schedule(day, slot)` (also a correction while confirming) | Merge with the draft or the proposal. No day yet: a new slot is stored and `ask_day`; nothing new → `ask_again(clarify)`. A day: `resolve_day(day, slot, now)` (07 §3.1). `Rejected(reason, options)` → day dropped (and the slot, if the reason is `slot_passed`), `tries[day] + 1`, `ask_day_invalid(day_reason, dates)`. Valid with no slot → `ask_slot` (the same day again while asking for the slot counts a try on `slot`). Valid with a slot → proposal, `CONFIRMING`, `confirm_reattempt(date, slot)`, timeline `CONFIRM_REQUESTED {kind}`. |
| `CONFIRMING`, `Yes` | Re-validate with `validate_concrete(date, slot, now)`, because a late "yes" can fall outside the window. Valid → `WRITING`, write `reattempt {date, slot}`, timeline `CONFIRMED {action}`. Invalid → proposal cleared, `ask_day_invalid`. |
| `CONFIRMING`, `No` | Clear the proposal, day and slot; `ask_day`. Not counted as a try. |
| Collecting, `No` or `PrepaidDecline` | `fallback(declined = reattempt)` |
| other | `other` |

**ADDRESS** (the LLM is never called, Arch §5.3)
| State / signal | Decision |
|---|---|
| `AddressGiven` | Use the merged draft from `obs.address`. While confirming, a message that adds nothing and has no pincode problem → `ask_again(clarify)`. A badly formed pincode → pincode dropped, `tries[pincode] + 1`, `bad_pincode(pincode_reason)`. `NotServiceable` → pincode dropped, `tries[pincode] + 1`, `pincode_not_serviceable`. `CheckUnavailable` → pincode dropped (it could otherwise be confirmed unchecked), `pincode_check_retry`, no try. Serviceable → `pincode_status = serviceable`. Fields still missing (`line1`, `landmark`, `pincode`) or the pincode not yet serviceable → `ask_address_missing(missing)`, and `tries[address] + 1` only if this message added no field. Complete and serviceable → proposal with `city = draft.city or ndr.city` (T20), `CONFIRMING`, `confirm_address(address)`. |
| Collecting, `AddressOk` ("address is correct") | `fallback(declined = address)`. The re-attempt goes to the current address (SD-22a). |
| `CONFIRMING`, `Yes` | `WRITING`, write `address {line1, landmark, city, pincode}`. The pincode was checked in this conversation, within the cache lifetime (07 §3.3). |
| `CONFIRMING`, `No` | Proposal cleared, `ask_address` (what to correct). The draft is kept. |
| other | `other` |

**PREPAID** (if prepaid is not possible, because the brand does not allow it or the order is not COD: `fallback(declined = prepaid)`)
| State / signal | Decision |
|---|---|
| `Yes` or `PrepaidAccept` | Collecting: proposal, `CONFIRMING`, `confirm_prepaid`. Confirming: `WRITING`, write `payment_mode {mode: prepaid}`. |
| `No` or `PrepaidDecline` | `fallback(declined = prepaid)`, which offers a re-attempt with COD (SD-22a). With a day or slot in the message and re-attempt allowed: prepaid counts as declined, switch to RESCHEDULE and handle the day there. |
| other | `other` |

**REFUSAL** (SD-04)
| Signal | Decision |
|---|---|
| `Reason(not_ordered)` | `not_ordered()` (§3.7) |
| `Schedule`, re-attempt allowed | Switch to RESCHEDULE and handle it there |
| `Reason(not_home)`, re-attempt allowed | Switch to RESCHEDULE. With a day or slot in the message, handle it there; otherwise `ask_day`. |
| `Reason(address_wrong)`, address allowed | Switch to ADDRESS, `ask_address` |
| `Reason(no_cash)` | Prepaid possible: switch to PREPAID, `offer_prepaid`. Otherwise, re-attempt allowed: switch to RESCHEDULE, `ask_day`. |
| any other `Reason` (`changed_mind`, `other`, or a fix not allowed) | `refusal_options(options)`, `q = OPTIONS`. The options are the allowed fixes, prepaid only for a COD order, and cancel last. The same list again is `ask_again()`. |
| `PrepaidAccept`, prepaid possible | Switch to PREPAID and propose it |
| anything else | `ask_again(clarify)` |

**GENERAL** (SD-59, SD-62; only while the reason is unknown). What the customer wants picks the flow, at any question. Nothing is confirmed or written here.
| Signal | Decision |
|---|---|
| `Yes` at `ORDER` | List the options, as in REFUSAL. If the order and the brand allow no fix at all: `handover(no_allowed_action)`, so that the customer is not pushed to cancel. |
| `No` at `ORDER` | `ask_what_wrong`, `q = WHAT_WRONG` |
| `Yes` with a day or slot at `ORDER` ("yes, come tomorrow evening") | As `Schedule` |
| `Schedule` | Re-attempt allowed: switch to RESCHEDULE and handle it there. Otherwise `handover(no_allowed_action)`. |
| `Redeliver` | Re-attempt allowed: switch to RESCHEDULE, `ask_day`. Otherwise `handover(no_allowed_action)`. |
| anything else | As in REFUSAL |

**CANCEL** (reached from any flow by `confirm_cancel`)
| Signal | Decision |
|---|---|
| `confirm_cancel(not_ordered)` | Switch to CANCEL, proposal `Cancel(cause)`, `CONFIRMING`, `confirm_cancel`. Never straight to RTO (SD-04). |
| `CONFIRMING`, `Yes` | `WRITING`, write `rto {reason: RTO_REASON[cause]}` |
| `CONFIRMING`, `No` | `fallback(declined = cancel)` |
| other | `other` |

**Fallback** (SD-22a)
```text
fallback(declined):
  declined_set = conv.declined + [declined]
  candidates = [reattempt, prepaid if payment_mode == COD, address if reason is ADDRESS_ISSUE or unknown]
               ∩ brand.allowed_actions − declined_set
  if candidates: switch to the first one's flow; reply offer_<fix> and ask its first question
  elif 'cancel' not in declined_set: confirm_cancel(not_ordered = False)        # cancel is always last
  else: handover(no_allowed_action)
```

**Handover** (any reason): `HANDED_OVER`, outcome `handed_over`, `outcome_reason`, `needs_ops = true` with the reason, timeline `HANDED_OVER {reason}`. The customer message depends on the reason:

| Reason | Customer message |
|---|---|
| `tries_exhausted`, `no_allowed_action`, `write_unresolved`, `callback_request` (SD-34), `other_request` (SD-60) | `handover_notice(ops_contact)`, "a team member will contact you" (SD-22) |
| `change_request` | `booking_stands(ops_contact)` |
| `wrong_number` | `wrong_number_notice` (SD-62) |
| `no_reply` | None (D3: one reminder only) |
| `not_fixable` | None (SD-60: the customer never hears from us) |

A hand-over for `AlreadyReceived` or `Bereaved` says `received_notice` or `condolence` instead.

### 3.9 After a write (`decide_after_write`)

Applied for each settled write in turn:

| Result | Live conversation | Eval conversation |
|---|---|---|
| `Confirmed` or `Reconciled` of `opt_out` | No change (the STOP plan handles it) | Same |
| `Confirmed` or `Reconciled` | `CLOSED`, outcome from the flow table, `resolved_at`, timeline `CONVERSATION_CLOSED`, reply `booking_confirmed(date, slot)` / `address_updated` / `prepaid_switched` / `rto_confirmed` | Same |
| `Rejected(OPTED_OUT)` | The TMS already has the customer opted out: suppress the contact, `CLOSED` with outcome `opted_out` and reason `tms_opted_out`, `needs_ops(tms_opted_out)`, **no reply** | Same |
| `Pending` | Stay `WRITING`, reply `write_pending_notice` ("we're confirming your booking"). The `write_retry` job settles it, then `on_write_settled` runs this table again. | `handover(write_unresolved)` with only the `write_pending_notice` reply. No background retry [Arch §4.5]. |
| `Rejected(BAD_DATE \| BAD_SLOT)` | Switch to RESCHEDULE, alert `tms_validation_mismatch` (our code had accepted the date), `tries[day] + 1`, `ask_day_invalid(day_reason = 'tms', dates = valid_dates(now))` | Same |
| `Rejected(BAD_PINCODE \| NOT_SERVICEABLE)` | Pincode dropped from the draft, proposal cleared, `tries[pincode] + 1`, `pincode_not_serviceable` | Same |
| `Rejected(AFTER_RTO)` of a `reattempt` | An RTO from the TMS side overrode the booking: `rto_override(ops_contact)`, proposal cleared, `CLOSED` with `rto` (SD-53) | Same |
| Any other `Rejected`, or `Failed` | `handover(write_unresolved)` | Same |
| A `payment_mode` write after a booked re-attempt (SD-54) | Applied: `prepaid_switched`, back to `CLOSED`, outcome stays `rescued_reattempt`. Pending on a live channel: `WRITING` and `write_pending_notice`. Anything else: `needs_ops(write_unresolved)`, back to `CLOSED`, `handover_notice` (`OPTED_OUT` as above, but the outcome stays) | Same |

**A day and online payment** (SD-70): when the agent's own `reattempt` is applied and `draft.wants_prepaid` is set, prepaid is possible and not yet written, the reply also asks `confirm_prepaid`. The conversation is `CLOSED` with `rescued_reattempt` and the `yes` is read as in SD-54.

**Desk writes** (`source = human`) use the same table with two differences: no agent reply is queued, and a desk write that is rejected (other than `OPTED_OUT`) or fails changes nothing unless the conversation was `WRITING` (the desk already sees the failure). A pending desk write on an eval conversation sets `needs_ops(write_unresolved)` instead of handing over.

### 3.10 Other entry points

- **`on_timer`**: the guards and actions in 04 §3.3.
- **`on_write_settled`**: under the lease. In `STOPPING`, advance the STOP plan. In `WRITING`, read the write; if it is final and not an `opt_out`, apply `decide_after_write`. Otherwise nothing. Safe to call twice.
- **`on_ndr_closed`**: in `CLOSED` or `STOPPING`, nothing. If the conversation has an active write, execute it now as a background write, so reconciliation runs at once: our write probably closed the NDR. Otherwise `CLOSED` with outcome `closed_in_tms`, `resolved_at`, timeline `NDR_CLOSED_IN_TMS`, no message and no write. A conversation still in `WRITING` whose write is already final gets that result applied first, as in `on_write_settled`. Without it, a booking confirmed a moment before the closure is noticed would be recorded as `closed_in_tms` instead of a rescue.
- **`desk_action`**: acquire the lease with a 5 s wait, else 409 `CONVERSATION_BUSY`. The user must be assigned, or be an ops lead (403 `NOT_ASSIGNED`).
  - `opt_out`: run `stop_decision` with no confirmation message (the desk is talking to the customer itself), then advance the STOP plan with `source = human`. If no opt-out write was made, the customer had already opted out: 409 `LEDGER_REFUSED`.
  - The others are checked like a customer's (422 `VALIDATION_FAILED` on failure): `reattempt` needs a date and a slot that pass `validate_concrete` (07 §3.1); `address` needs `line1`, `landmark` and a well-formed pincode that `check_pincode` finds serviceable, and takes `city` from the payload or the NDR; `rto` takes a `reason` that is one of the fixed RTO reasons, or the customer-cancel reason; `prepaid` maps to `payment_mode`. `reattempt`, `address` and `prepaid` must be allowed by the brand.
  - Then `writeback.request(source = human, user_id)`; a refusal is 409 `LEDGER_REFUSED` with the reason; else `execute(≤ 35 s)` and `decide_after_write`. It returns the write status; the console answers 202.
- **`ops_resolved`**: under the lease (5 s wait). `needs_ops = false`. If the state is `HANDED_OVER`, it becomes `CLOSED` with `resolved_at` and keeps the outcome `handed_over`. Timeline `OPS_RESOLVED {user_id, note}`, source `human`.

### 3.11 Eval turns (Arch §4.5)

Eval turns use the same `handle_inbound`, called by `EvalService` (10 §3.9), with these differences:
- They run inline in the web process.
- The deadline is `EVAL_TURN_TIME_LIMIT` (35 s), and the lease wait is the deadline minus 10 s.
- TMS calls use `TmsClientFactory.for_eval(cid)`.
- `live = False` in `decide_after_write`, and no `stop_plan` job is queued: the web process holds the grader's key and the worker does not.
- How the 35 s is spent: the LLM 1–3 s (at most 12 s with its retry), the pincode check under 1 s, a write under 1 s plus backoff. One `Retry-After` wait of up to 33 s [Obs] fits on its own. Two do not, and then the customer gets the honest "confirming" reply.

Before the turn, `EvalService` loads the grader's key (memory, else the sealed `eval_key` row, DEV-032). If there is none, the message is refused with `EvalSessionExpired`, except for a message to a `CLOSED` conversation that is not an exact STOP: that one runs the normal turn, which needs no TMS access (a change request still gets `booking_stands`). A conversation with outcome `off_topic_closed` counts as open here, because the message can reopen it and it then needs the key (SD-63).

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Lease busy (worker) | `ConversationBusy` | `Requeue(1)` | Reply a second later |
| Lease busy past the wait (eval, desk) | `ConversationBusy` after the wait | 409 `CONVERSATION_BUSY` | Grader or desk retries |
| Fencing lost | `FencingLost` on commit | The transaction rolls back, including outbox rows. `LeaseManager.hold` raises alert `lease_lost` and re-raises as `ConversationBusy`: the worker job retries and decides afresh; eval and desk get 409 `CONVERSATION_BUSY`. | One delayed turn. No double effect: write keys are derived from the payload. |
| Turn crashes after the commit, before the TMS call | Lease expires (60 s) | Outbox rows exist. `write_settled` (due 90 s after an inline write) and write recovery (04 §3.5) finish it, or the next turn sees `WRITING` and replies `write_pending_notice`. | Possibly a delayed confirmation |
| LLM invalid or timed out twice | `gateway_failed` | `Unclear`: `clarify` plus the current question, counted as a try [Arch §8]. Never a write on unvalidated data. | One clarifying question |
| Reason code can't be read by the LLM | `GatewayError` from `read_reason` | The reason is `UNKNOWN` (§3.2) | The general question instead of the reason's own opener |
| Ledger refuses a write | `Refused(reason)` in §3.5 step 1 | `decide_refused`, in the same transaction: `ALREADY_BOOKED` → `booking_stands`, `needs_ops(change_request)`, `CLOSED` with `rescued_reattempt`; `AFTER_RTO` → `CLOSED` with `rto`, with `rto_override(ops_contact)` when the refused write is a `reattempt` (SD-53), otherwise no reply; `DUPLICATE` → handover(`write_unresolved`) | Customer told the booking stands, or handed to ops |
| Pincode check unavailable | `CheckUnavailable` | `pincode_check_retry`, not counted as a try | Customer resends the pincode |
| A late "yes" for a date that has passed | `validate_concrete` fails | Ask for a new day | One more question |
| Draft can't be decrypted | `CryptoError` or invalid JSON | Start from a fresh draft. Log `turn.draft_unreadable` and raise alert `draft_unreadable`. | Customer asked again |
| A pair the table has no branch for | `decide` raises `NoTransition` | The turn fails. The job retries, then goes dead with alert `jobs_dead`. Tests (§6) make sure the table covers every pair. | The desk picks it up from the alert |

## 5. Dependencies

Internal: `app.understanding` (rules, masker, gateway, script), `app.domain` (dates, address, pincode, brands), `app.writeback` (executor, reads), `app.outbound` (composer, gate), `app.jobs.queue`, `app.recorder`, `app.db.repos`, `app.tms` (factory). `decide.py` and `flows.py` import only `app.core`, `app.domain`, `app.understanding.rules` and `app.understanding.schema` (types only), and `app.conversation.types`; the import rules check that they import no I/O module.

## 6. Test plan

**Table-driven tests of `decide`** (`tests/unit/test_decide.py`: pure, no database; cases are Python tables of `(context, observation) → expected decision`):
- Every flow × every state × every signal, with a known and an unknown reason and at every question of GENERAL, so `NoTransition` is impossible. The same for every outcome of a closed conversation and every handover reason.
- The same message again and again always ends: each repeat moves the conversation on or costs a try.
- Interrupt precedence: STOP beats abuse, abuse beats cancel, cancel beats discount, and so on, using messages that trigger two rules.
- The gold examples from requirements §6.2: "parso subah" → confirm +2 days morning; "pincode 41102" → `bad_pincode`, then "411021" → confirm; "I never ordered this. Cancel it." → `confirm_cancel`, then yes → `rto`; STOP after a booking → `opt_out` only, the booking stays (SD-41); a Tamil discount ask → decline plus the options with no promise; silence → reminder → handover with no message.
- SD-22: three unclear replies → `tries_exhausted`; declined prepaid → re-attempt offered; everything declined → cancel last → `no_allowed_action`; a late reply after a handover resumes.
- SD-04: "refused at door" + `changed_mind` → options with cancel last; RTO only after an explicit yes.
- D11: a change request after `rescued_reattempt` → `booking_stands`, outcome unchanged.
- SD-54: after `rescued_reattempt`, a prepaid switch is confirmed then written with the outcome kept; any other request → `booking_stands` and ops; a failed switch → ops.
- SD-53: a re-attempt rejected or refused with `AFTER_RTO` → `rto_override` and outcome `rto`.
- Window edge: a "yes" at 00:05 IST to a proposal for yesterday evening → asks for a new day.
- STOP: opt-out only after every kind of write, and with a write in flight it waits for it (SD-41, SD-46). Abuse and callback in every state (SD-33, SD-34, SD-42).
- SD-59, SD-62: each row of GENERAL at each question; a prepaid order never hears an offer to pay online; no fix allowed → ops; "not ordered" asks whose order it is first, in every flow while the reason is unknown; the cause is never invented.
- SD-61: steered back twice, then closed; any other message restarts the count; a proposal survives the first two and not the close.
- SD-66 to SD-78: what somebody else may do; one message after a death and none later; two fixes in one message; a language request; a parcel already received; an abuse close reopened; the reminder that repeats the question.
- SD-60, SD-63: `not_fixable` sends nothing; the agent stays silent after `not_fixable` and `wrong_number`, also after a desk write that failed; what reopens an off-topic close, what does not, and when it cannot be reopened.

**Integration** (`tests/integration/test_conversation.py`: PostgreSQL, fake TMS, fake LLM, eval channel)
- Each reason from opener to the TMS; a bad pincode asked again.
- Lost response during a confirmed re-attempt: one TMS effect, outcome `rescued_reattempt`.
- The bodies are the eval contract; a repeated start returns the same opener; start errors.
- An eval session survives a restart; an expired stored key ends the session until it is started again.
- STOP after a booking opts out only, then silence; STOP that lands mid-turn blocks the composed reply; STOP while a booking is pending sends the booking first; a STOP whose opt-out fails first is finished by the job.
- A takeover mid-turn blocks the reply and STOP still works.
- Two messages at once are handled one after the other.
- Silence gets one reminder, then the desk, also after a reply (SD-78).
- A day with online payment makes both writes, each with its own yes; a lost parcel in the remark is never written to.
- A crash before the TMS call books once and confirms once.
- The desk can book and opt out.
- An NDR closed elsewhere closes quietly; an opted-out contact is not contacted.
- Raw reason codes: ours in another spelling needs no model; an unfamiliar one opens with the reason it was read as; gibberish, a guess, a failed model and an empty code open with the general question; a second start sends nothing; a STOP or a takeover during the reading is not missed; no call for an opted-out contact or a takeover.
- The opener follows the TMS's language in any spelling.
- `not_fixable` and `wrong_number`: no answers and no timers, while STOP, the desk and an NDR closed in the TMS still work.
- The general flow to a booking, an address change and a cancellation, with silence, a late answer, STOP, abuse, callback and a takeover.
- An off-topic close, the reopening and the booking after it (`handled_by_us` false, then true); not reopened when the NDR is closed or has a newer conversation; an expired eval key.
- Only masked text about a reason, and nothing of the address that the general opener shows, reaches the model (also `test_pii_canary.py`).

**Replay and soak**
- The fault soak (`tests/integration/test_fault_soak.py`): 1,000 outcomes through ingestion, jobs, turns, ledger, executor and reconciliation with 15% 5xx and 5% lost responses on writes, with injected crashes. The TMS never applies anything twice, and every conversation ends closed or handed to the desk with every write final.
- The gold conversations replayed through the eval hooks by the eval harness (`eval_harness/`, `scripts/eval-harness.sh`; 10 §3.10): outcome accuracy, with `opt_out`, `no_promise` and `close_politely` scored separately (Arch §9.1).
