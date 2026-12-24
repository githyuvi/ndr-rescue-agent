# LLD 05: Conversation engine (`TurnService`)

Implements HLD §2.4 (state machine and interrupts), §2.5 (flow table), §3.2–§3.3 (F2 and F3 turns), §3.6 (STOP), invariant I4 (only `TurnService` changes a conversation, under its lease) and T1–T4. Decisions come from SD-04, SD-08 to SD-13, SD-15, SD-19 to SD-22, SD-25 and SD-30.

The engine has three layers:
1. `TurnService`: the I/O shell. It takes the lease, loads the context, calls Understanding and Domain rules, commits, runs writes and hands replies to the gate.
2. `decide()`: a **pure** function from (context, observation) to a `Decision`. It does no I/O and reads time only from the observation. Every flow, interrupt and edge case is tested against it with table-driven tests.
3. Flow tables (`flows.py`): data that `decide()` reads, such as the first question of each flow and which write and outcome it leads to.

## 1. Data structures

### 1.1 Context loaded for a turn

```python
@dataclass(frozen=True)
class TurnContext:
    conv: ConversationRow
    ndr: NdrFacts            # reason_code, courier_remark, brand, payment_mode, city (revealed), item name, awb
    contact: ContactFacts    # id, opted_out, preferred_language
    brand: BrandConfig
    draft: Draft             # revealed from conv.draft_enc
    writes: WritesSummary    # per action: the active or final write, if any
    recent: list[MaskedText] # last 4 turns, masked (06 §1.3)
    caps: ChannelCapabilities  # 09 §1.1
    now: datetime            # also passed in the observation; one clock read per turn

@dataclass(frozen=True)
class WritesSummary:
    by_action: Mapping[Action, WriteRow]          # latest row per action
    def applied(self, a: Action) -> bool: ...      # confirmed or reconciled
    def active(self, a: Action) -> bool: ...       # pending or sent
    def any_fix_applied(self) -> bool: ...         # reattempt, address or payment_mode applied
    def any_fix_in_flight(self) -> bool: ...
```

### 1.2 Question keys and tries

```python
class Question(StrEnum):
    DAY = "day"; SLOT = "slot"; ADDRESS = "address"; PINCODE = "pincode"; ACCEPTANCE = "acceptance"
    REASON = "reason"; OPTIONS = "options"; CONFIRM = "confirm"
MAX_TRIES = 3     # SD-22
```

`tries[question]` goes up by one for each reply that does not move that question forward: unclear, off-topic, a discount ask, an invalid detail, or an LLM failure. When it reaches 3, the conversation is handed over with reason `tries_exhausted` (SD-22). Progress does not reset the counter. Each question has its own counter.

### 1.3 Draft (stored encrypted in `conversation.draft_enc`)

```python
class AddressDraft(BaseModel):
    line1: str | None = None; landmark: str | None = None; pincode: str | None = None
    city: str | None = None          # set only if the customer named one (T20)
    pincode_status: Literal["unchecked","serviceable","not_serviceable"] = "unchecked"

class ReattemptProposal(BaseModel): kind: Literal["reattempt"]; date: date; slot: Slot
class AddressProposal(BaseModel):   kind: Literal["address"]; line1: str; landmark: str; city: str; pincode: str
class PrepaidProposal(BaseModel):   kind: Literal["prepaid"]
class CancelProposal(BaseModel):    kind: Literal["cancel"]; cause: Literal["not_ordered","customer_cancel"]
Proposal = Annotated[ReattemptProposal | AddressProposal | PrepaidProposal | CancelProposal, Field(discriminator="kind")]

class Draft(BaseModel):
    question: Question | None = None
    day: DayExpr | None = None; slot: Slot | None = None     # DayExpr from 06 §1.4
    address: AddressDraft = AddressDraft()
    proposal: Proposal | None = None
    refusal_hint: Literal["not_ordered","refused_at_door"] | None = None
```

### 1.4 Observation, signal and decision

```python
@dataclass(frozen=True)
class Observation:
    now: datetime
    language: Language                 # 06 §3.2
    rule: RuleResult                   # 06 §1.2
    understanding: Understanding | None
    gateway_failed: bool
    address: AddressParse | None       # 07 §1.2, merged with the draft
    pincode: PincodeResult | None      # 07 §1.3
    non_text: bool

class Sig:   # what the customer said, after interrupt precedence
    Stop; Abuse; Cancel(not_ordered: bool); Discount; ChangeBooking; OffTopic; NonText; Unclear
    Yes; No; Schedule(day: DayExpr | None, slot: Slot | None); AddressGiven; AddressOk
    PrepaidAccept; PrepaidDecline; Reason(reason: RefusalReason)

@dataclass(frozen=True)
class ReplySpec:
    parts: tuple[TemplateRef, ...]     # joined into one message (09 §1.3)
    kind: Literal["reply","opener","reminder","stop_confirm","handover"] = "reply"

@dataclass(frozen=True)
class WriteRequest:
    action: Action; payload: ReattemptBody | AddressBody | PaymentModeBody | RtoBody | OptOutBody

@dataclass(frozen=True)
class Decision:
    changes: ConversationChanges       # 01 §3.1; never mode or assigned_to
    replies: tuple[ReplySpec, ...] = ()
    writes: tuple[WriteRequest, ...] = ()
    timeline: tuple[TimelineSpec, ...] = ()
    jobs: tuple[NewJob, ...] = ()
    suppress_contact: bool = False
    alerts: tuple[AlertKind, ...] = ()
```

### 1.5 Results

```python
@dataclass(frozen=True)
class TurnResult:
    outbound: list[MessageRow]          # in send order; the eval hook reads their text
    writes: list[WriteStatusView]       # {write_id, action, status, reject_code}
    state_after: State
    outcome: Outcome | None

class StopPlan(BaseModel):
    created_at: datetime
    rto_needed: bool | None             # None until in-flight fixes have settled
    steps_done: list[Literal["rto","opt_out"]] = []
    rto_refused_opted_out: bool = False
```

## 2. Method signatures

```python
class TurnService:
    async def start(self, conversation_id: str, *, deadline: Deadline) -> TurnResult: ...
        """First contact (F1 stage 5, or the eval start). Sends the opener."""
    async def handle_inbound(self, conversation_id: str, message_id: str, *, deadline: Deadline) -> TurnResult: ...
        """One customer turn (F2 in the worker, F3 inline in the web process)."""
    async def on_timer(self, conversation_id: str, kind: Literal["reminder","handover"]) -> TurnResult: ...
    async def on_write_settled(self, conversation_id: str, write_id: str) -> TurnResult: ...      # D5
    async def on_ndr_closed(self, conversation_id: str) -> TurnResult: ...                        # D5
    async def advance_stop_plan(self, conversation_id: str, *, deadline: Deadline) -> TurnResult: ...
    async def desk_action(self, conversation_id: str, user: OpsUser, action: DeskAction,
                          payload: dict, *, deadline: Deadline) -> WriteStatusView: ...           # 10 §2
    async def ops_resolved(self, conversation_id: str, user: OpsUser, note: MaskedText) -> None: ...

def decide(ctx: TurnContext, obs: Observation) -> Decision: ...             # pure
def decide_after_write(ctx: TurnContext, results: Sequence[WriteResult], *, live: bool) -> Decision: ...  # pure
def initial_flow(reason: ReasonCode, remark: str | None, brand: BrandConfig) -> tuple[Flow, Draft]: ...
def opener_language(preferred: str | None, brand_languages: Sequence[Language]) -> Language: ...
def compute_stop_plan(writes: WritesSummary) -> StopPlan: ...

class LeaseManager:
    async def acquire(self, conversation_id: str, owner: str, *, wait: Deadline | None) -> LeaseGrant: ...
        """wait=None: one try, raises LeaseBusy. Otherwise polls every 200 ms until the wait deadline."""
    async def release(self, grant: LeaseGrant) -> None: ...
```

Errors: `LeaseBusy`, `FencingLost` (01 §4), `ConversationNotFound` (404), `ConversationBusy` (409, eval and desk), `EvalSessionExpired` (409), `NotAssigned` (403, desk).

## 3. Algorithms

### 3.1 Flow table (data in `flows.py`)

| Flow | First question | Opener (09 §2.1) | Write after "yes" | Outcome on success |
|---|---|---|---|---|
| RESCHEDULE | DAY | `opener.<reason>` asks for a day and slot | `reattempt {date, slot, note}` | `rescued_reattempt` |
| ADDRESS | ADDRESS | asks for house/line1, landmark and pincode | `address {line1, landmark, city, pincode}` | `rescued_address` |
| PREPAID | ACCEPTANCE | offers to switch to online payment | `payment_mode {mode: prepaid}` | `rescued_prepaid` |
| REFUSAL | REASON | asks why the order was refused | the chosen fix's write, or `rto` | the fix's outcome, or `rto` |
| CANCEL | CONFIRM (cancel) | — (only reached mid-conversation) | `rto {reason}` | `rto` |

`initial_flow(reason, remark, brand)`:
- `CUSTOMER_NOT_REACHABLE`, `FUTURE_DELIVERY_REQUESTED` → RESCHEDULE.
- `ADDRESS_ISSUE` → ADDRESS. If the brand doesn't allow `address`, RESCHEDULE.
- `COD_NOT_READY` → PREPAID. If the brand doesn't allow `prepaid`, RESCHEDULE with COD kept, and the reschedule opener is used [LLD].
- `CUSTOMER_REFUSED` → REFUSAL, with `refusal_hint` from the remark: "Customer says not ordered" (130 in the data) → `not_ordered`; "Refused at door" (136) → `refused_at_door` [Derived].
- If no allowed action fits, the conversation starts anyway, and the first decision hands over with `no_allowed_action`.

RTO and opt-out can't be switched off per brand (07 §3.4).

### 3.2 First contact (`start`)

```text
lease = acquire(wait=None)              # first_contact job: Requeue(1) on LeaseBusy
ctx = load
guard: state == NEW and mode == agent, else return
if contact.opted_out:                    # an earlier STOP on this contact; Q8 still open
    commit: state CLOSED, outcome opted_out, outcome_reason 'suppressed_contact', no message, no TMS write
    (opened_at stays null, so this NDR does not count as attempted)
    return
if not ctx.caps.can_initiate: return     # only for a future provider that needs a link (09 §3.6)
lang = opener_language(contact.preferred_language, brand.languages)
d = Decision(state OPENED, flow, draft.question = first question, opened_at = now, language = lang,
             replies = [ReplySpec(parts=[opener(flow, reason)], kind='opener')],
             jobs = [reminder at now + delay (04 §3.4), dedupe reminder:<id>],
             timeline = [CONVERSATION_OPENED])
commit d (§3.5); send; release
```

`opener_language` (SD-15, SD-25, SD-30):
1. `preferred = "hi"` → `hi`: Hindi in Devanagari. `"ta"` → `ta`: Tamil in Tamil script. `"en"` → `en`: English in Latin script. Missing → `en` (SD-15). Each language uses its own script; only Hinglish (Hindi and English mixed) uses Latin script, and it is never an opener language, because the NDR data has no `hinglish` value (SD-30).
2. If that language is in the brand's list, use it. If not, use the brand's first listed language. The brand list limits the opener only (SD-25).

Eval start runs the same `start` inline, on the `eval` channel. The opener is returned in the HTTP response, which counts as first contact (SD-23).

### 3.3 A customer turn (`handle_inbound`)

```text
handle_inbound(cid, mid, deadline):
  1  lease = acquire(cid, wait = deadline - 10 s if eval else None)   # worker: LeaseBusy → Requeue(1)
  2  ctx = load(cid); msg = message(mid)
     if msg.processed_at is not null: release; return empty           # job ran twice
  3  if ctx.conv.mode == HUMAN:
        commit {mark processed}; release; return empty                 # stored and shown; no agent reply
  4  obs = observe(ctx, msg, deadline)                                 # §3.4
  5  d = decide(ctx, obs)
  6  tx:  for w in d.writes: h = writeback.request(tx, ctx, w, source=agent)
             if Refused: d = decide_refused(ctx, obs, h.reason)  and restart the tx
          commit_fenced(d.changes); queue d.replies; mark msg processed; timeline; jobs;
          if d.suppress_contact: contacts.set_opted_out; notify
  7  send the queued replies of step 6 (§3.5)
  8  if d.writes:
        results = [writeback.execute(h, deadline = min(deadline, now + 20 s), priority = P0)]
        d2 = decide_after_write(ctx', results, live = ctx.conv.channel != 'eval')
        tx: commit_fenced(d2.changes); queue d2.replies; timeline; jobs
        send the queued replies of d2
  9  if the conversation is now STOPPING: advance_stop_plan(cid, deadline) inline (§3.6)
 10  release lease; return TurnResult
```

Takeover needs no lease (HLD §3.7). If a desk user takes over during steps 4–9, the gate blocks every agent reply (I3), and the fenced commit never touches `mode`.

### 3.4 Observe (I/O, before the pure decision)

```text
observe(ctx, msg, deadline):
  if msg has no text (image, audio, sticker): return Observation(non_text = True, ...)
  text = msg.text.reveal()
  script = detect_script(text)                                    # 06 §2
  rule = rules.check(text, state, flow, question, language guess) # 06 §3.3
  u = None; failed = False; addr = None; pin = None
  if rule is NeedsLLM and llm_allowed(ctx):
      masked, _ = masker.mask(text, known_pii(ctx))               # 06 §3.4
      r = await gateway.understand(UnderstandInput(...), deadline = deadline.cap(12 s))
      u, failed = (r, False) if r is Understanding else (None, True)
  if rule is AddressText:                                        # address flow: never the LLM
      addr = parse_address(text, ctx.draft.address)               # 07 §3.2
      if addr.pincode_candidate and format ok: pin = await check_pincode(..., deadline = deadline.cap(8 s))
  language = derive_language(script, u, text, ctx.conv.language)  # 06 §3.2
  return Observation(...)

llm_allowed(ctx) = flow != ADDRESS
                   and (state != CLOSED or outcome in rescued_*)  # D11: only to spot a change request
```

### 3.5 Commit, then send (D1)

1. In one transaction: the fenced state change, one `message` row per `ReplySpec` with `delivery = queued` (the text is composed and sealed now, 09 §2.2), the outbox rows, jobs, timeline events and the `NOTIFY`.
2. After the commit, call `OutboundGate.send(message_id)` for each new message, in order. The gate reads opt-out and mode fresh (I3).
3. A retryable send error enqueues `send_message` (04). A crash between steps 1 and 2 is recovered by the maintenance sweep (04 §3.5).

### 3.6 STOP (HLD §3.6, SD-08, SD-09, SD-20, SD-21)

**Fast path when the message is stored (D6).** When an inbound text matches the exact STOP rule (06 §3.3), the transaction that stores it (09 §3.5) also sets `customer_contact.opted_out = true`. From that commit on, the gate blocks every message to that contact except the one STOP confirmation, including replies that were composed before the STOP arrived.

**The STOP turn:**
```text
decide, Sig.Stop:
  if state == STOPPING or contact already opted out and a stop_confirm was sent: Decision(no change)
  plan = compute_stop_plan(ctx.writes)
  Decision(state STOPPING, stop_plan = plan, suppress_contact = True,
           replies = [stop_confirm], jobs = [stop_plan job], timeline = [OPTED_OUT])

compute_stop_plan(w):
  if w.applied(RTO):                       → rto_needed = False           # SD-20: opt-out only
  elif w.any_fix_applied():                → rto_needed = True            # SD-08, SD-21
  elif w.any_fix_in_flight():              → rto_needed = None            # decide once they settle
  else:                                    → rto_needed = False           # SD-09: opt-out only
```

**`advance_stop_plan` (under the lease; run inline after the STOP turn and then by the `stop_plan` job):**
```text
plan = conv.stop_plan
if plan.rto_needed is None:
    for each in-flight fix write: writeback.execute(w, deadline)          # same key, safe to repeat
    if any still pending: live → Requeue(30 s); eval → needs_ops('stop_unsettled'), stop
    plan.rto_needed = writes.any_fix_applied()
if plan.rto_needed and 'rto' not in steps_done:
    h = writeback.request(rto, reason = 'customer_opted_out')            # L3 allows it, L5 dedupes
    r = writeback.execute(h)
    Pending → wait (live: write_retry job settles it, then the stop_plan job runs again)
    Rejected('OPTED_OUT') → plan.rto_refused_opted_out = True; needs_ops('stop_rto_refused')  # HLD §3.6.5
    else → steps_done += 'rto'
if rto finished (or not needed) and 'opt_out' not in steps_done:          # L4: opt_out after rto is final
    execute opt_out; Pending → wait; Confirmed/Reconciled/Rejected → steps_done += 'opt_out'
if 'opt_out' done: state CLOSED, outcome opted_out, resolved_at = now
```

The customer gets exactly one message, the STOP confirmation. It goes out right after the STOP turn's commit and does not wait for the TMS (Arch §7: suppression takes effect whatever the TMS returns).

### 3.7 `decide()`: interrupt precedence, then the flow

```text
decide(ctx, obs):
  sig = classify(ctx, obs)                        # §3.7.1
  if sig is Stop:                return stop_decision(ctx)
  if sig is Abuse:               return close(abuse_closed, reply abuse_close(ops_contact), abuse_flag,
                                              needs_ops = False, timeline ABUSE_FLAGGED)       # no write
  if state == CLOSED:            return closed_decision(ctx, sig)    # D11
  if state == STOPPING:          return no change                     # STOP already in progress
  if state == WRITING:           return reply write_pending_notice    # a write is in flight
  prefix = ()
  if state == HANDED_OVER:       ctx = resume(ctx)  # SD-22(c); takeover case never reaches here (step 3)
  if sig is Cancel:              return cancel_confirm(ctx, sig.not_ordered)                # interrupt 3
  if sig is Discount:            prefix = (decline_discount,)                                # interrupt 4
                                 if no details in obs: return ask_again(ctx, prefix)         # counts a try
  if sig is ChangeBooking:       treat as Schedule if obs has a day or slot, else Unclear
  if sig is OffTopic:            return ask_again(ctx, (steer_back,))                       # interrupt 6
  if sig is NonText:             return ask_current(ctx, (ask_text_only,))                  # no try
  if obs.gateway_failed or sig is Unclear: return ask_again(ctx, (clarify,))
  return FLOW[ctx.conv.flow](ctx, sig, obs, prefix)

ask_again(ctx, prefix):     tries[q] += 1; if tries[q] >= 3: return handover(tries_exhausted, handover_notice)
                            else reply prefix + question_template(q)
```

`closed_decision` (D11): if the outcome is `rescued_*` and the signal is `ChangeBooking`, `Cancel` or `Schedule`, reply `booking_stands(ops_contact)` and set `needs_ops('change_request')`. The outcome stays as it is (SD-13). In every other case: no reply, no change. The message is stored and shown in the console.

`resume`: state becomes `CONFIRMING` if the draft has a proposal, otherwise `COLLECTING`. The outcome and `needs_ops` are cleared, every `tries` counter is reset, and `CONVERSATION_RESUMED` is recorded. If the handover reason is `write_unresolved` and a write is still active, the conversation does not resume: the reply is `write_pending_notice`.

#### 3.7.1 `classify`

| Source | Becomes |
|---|---|
| `rule = Stop` | `Stop` |
| `rule = Abuse` | `Abuse` |
| `rule = CallbackRequest` | `CallbackRequest`: handover(`callback_request`) from any open state, never an opt-out (SD-34) |
| `rule = Cancel` (address flow lexicon) | `Cancel(not_ordered=False)` |
| `rule = Discount` (address flow lexicon) | `Discount` |
| `rule = AddressOk` | `AddressOk` |
| `rule = Yes` or `No` | `Yes` or `No` |
| `rule = AddressText` | `AddressGiven` |
| `non_text` | `NonText` |
| `u.confidence < 0.5` | `Unclear` [Prop, HLD §4.8] |
| `u.intent = stop` | `Stop` (LLM backup) |
| `u.intent = abuse` | `Abuse` (LLM backup) |
| `cancel_order` / `not_ordered` | `Cancel(not_ordered = intent == not_ordered)` |
| `discount_or_refund` | `Discount` (details in `u.schedule` are still used) |
| `change_booking` | `ChangeBooking` |
| `off_topic` | `OffTopic` |
| `confirm_yes` / `confirm_no` | `Yes` / `No` |
| `schedule` | `Schedule(u.schedule.day, slot or map_clock(u.schedule.clock_time))` |
| `accept_prepaid` / `decline_prepaid` | `PrepaidAccept` / `PrepaidDecline` |
| `give_reason` | `Reason(u.refusal_reason)` |
| `unclear` | `Unclear` |

`map_clock("HH:MM")`: before 12:00 morning, 12:00–15:59 afternoon, 16:00 onwards evening [Asm, H4].

### 3.8 Flow handlers

All are pure. `q = draft.question`. Every branch that asks again uses `ask_again`, so the 3-try rule holds everywhere.

**RESCHEDULE**
| State / signal | Decision |
|---|---|
| Collecting, `Schedule(day, slot)` | Merge with the draft. If there is a day, `resolve_day(day, slot, now)` (07 §3.1). `Rejected(reason, options)` → `ask_day_invalid(reason, options)`, `tries[day] + 1`, `q = DAY`. Valid with no slot → `ask_slot`, `q = SLOT`. Valid with a slot → proposal, `CONFIRMING`, `confirm_reattempt(weekday, date, slot)`, timeline `CONFIRM_REQUESTED`. Only a slot → `ask_day`. |
| Collecting, `No` or `PrepaidDecline` (does not want a re-attempt) | `fallback(declined = reattempt)` |
| `CONFIRMING`, `Yes` | Re-validate the proposal with `validate_concrete(date, slot, now)`, because a late "yes" can fall outside the window. Valid → `WRITING`, write `reattempt {date, slot, note = REATTEMPT_NOTE}`, timeline `CONFIRMED`. Invalid → `ask_day_invalid`, `COLLECTING`. |
| `CONFIRMING`, `No` | Clear the proposal, `ask_day`, `COLLECTING`. Not counted as a try. |
| `CONFIRMING`, `Schedule` | A correction: as in Collecting. |

**ADDRESS** (the LLM is never called, Arch §5.3)
| State / signal | Decision |
|---|---|
| Collecting, `AddressGiven` | Use the merged draft from `obs.address`. Bad pincode format → `bad_pincode(reason)`, `tries[pincode] + 1`, `q = PINCODE`. `NotServiceable` → `pincode_not_serviceable`, `tries[pincode] + 1`, the pincode is dropped from the draft. `CheckUnavailable` → `pincode_check_retry`, no try. Fields still missing → `ask_address_missing(missing)`, and `tries[address] + 1` only if this message added no field. Complete and serviceable → proposal with `city = draft.city or ndr.city` (T20), `CONFIRMING`, `confirm_address(formatted)`. |
| Collecting, `AddressOk` ("address is correct") | `fallback(declined = address)`. The re-attempt goes to the current address (SD-22a). |
| `CONFIRMING`, `Yes` | `WRITING`, write `address`. The pincode was checked in this conversation, within the cache lifetime (07 §3.3). |
| `CONFIRMING`, `No` | `ask_address` (what to correct), `COLLECTING`. The draft is kept. |
| `CONFIRMING`, `AddressGiven` | A correction: merge, re-check, confirm again. |

**PREPAID**
| State / signal | Decision |
|---|---|
| Collecting, `PrepaidAccept` or `Yes` | Proposal, `CONFIRMING`, `confirm_prepaid` ("Switch to online payment. The link comes from Dellivery."). |
| Collecting, `PrepaidDecline` or `No` | `fallback(declined = prepaid)`, which offers a re-attempt with COD (SD-22a). |
| `CONFIRMING`, `Yes` | `WRITING`, write `payment_mode`. |
| `CONFIRMING`, `No` | `fallback(declined = prepaid)`. |

**REFUSAL** (SD-04)
| Signal | Decision |
|---|---|
| `Reason(not_ordered)`, or `Cancel(not_ordered = True)` | `cancel_confirm(not_ordered)` |
| `Reason(not_home)` or `Schedule` | Switch to RESCHEDULE. With a day in the message, handle it there; otherwise `ask_day`. |
| `Reason(address_wrong)` | Switch to ADDRESS, `ask_address` (if the brand allows it; otherwise as `other`) |
| `Reason(no_cash)` | Switch to PREPAID and offer it, if allowed. Otherwise RESCHEDULE. |
| `Reason(changed_mind)` or `Reason(other)` | `refusal_options(allowed fixes, cancel last)`, `q = OPTIONS` |
| `q = OPTIONS`, a reply that picks a fix | Switch to that flow (Schedule → RESCHEDULE, PrepaidAccept → PREPAID, Cancel → `cancel_confirm`) |

**CANCEL** (reached from any flow)
| Signal | Decision |
|---|---|
| `cancel_confirm(not_ordered)` | Proposal `Cancel(cause)`, `CONFIRMING`, `confirm_cancel` ("Cancel and return the order?"). Never straight to RTO (SD-04). |
| `CONFIRMING`, `Yes` | `WRITING`, write `rto {reason: RTO_REASON[cause]}` |
| `CONFIRMING`, `No` | `fallback(declined = cancel)` |

**Fallback** (SD-22a)
```text
fallback(ctx, declined):
  declined_set = ctx.conv.declined + [declined]
  candidates = [reattempt, prepaid if payment_mode == COD, address if reason == ADDRESS_ISSUE]
               ∩ brand.allowed_actions − declined_set
  if candidates: switch to the first one's flow; reply offer_<fix>
  elif 'cancel' not in declined_set: cancel_confirm(not_ordered = False)        # cancel is always last
  else: handover(no_allowed_action, handover_notice)
```

**Handover** (any reason): `HANDED_OVER`, outcome `handed_over`, `outcome_reason`, `needs_ops = true` with the reason, timeline `HANDED_OVER`. The customer message depends on the reason:

| Reason | Customer message |
|---|---|
| `tries_exhausted`, `no_allowed_action`, `write_unresolved`, `callback_request` (SD-34) | `handover_notice(ops_contact)`, "a team member will contact you" (SD-22) |
| `change_request` | `booking_stands(ops_contact)` |
| `no_reply` | None (D3: one reminder only) |

### 3.9 After a write (`decide_after_write`, HLD §3.4)

| Result | Live conversation | Eval conversation |
|---|---|---|
| `Confirmed` or `Reconciled` | `CLOSED`, outcome from the flow table, `resolved_at`, reply `booking_confirmed(weekday, date, slot)` / `address_updated` / `prepaid_switched` / `rto_confirmed` | Same |
| `Rejected(BAD_DATE \| BAD_SLOT)` | `COLLECTING`, `q = DAY`, `ask_day_invalid(reason = 'tms')`, `tries[day] + 1`, alert `tms_validation_mismatch` (our code had accepted the date) | Same |
| `Rejected(BAD_PINCODE \| NOT_SERVICEABLE)` | `COLLECTING`, `q = PINCODE`, `pincode_not_serviceable`, `tries[pincode] + 1` | Same |
| `Rejected(OPTED_OUT)` | The TMS already has the customer opted out: suppress the contact, `CLOSED` with outcome `opted_out` and reason `tms_opted_out`, `needs_ops`, **no reply** | Same |
| Any other rejection | `handover(write_unresolved)` | Same |
| `Pending` | Stay `WRITING`, reply `write_pending_notice` ("we're confirming your booking"). The `write_retry` job settles it, then `on_write_settled` runs this table again. | `handover(write_unresolved)` with the `write_pending_notice` reply. No background retry [Arch §4.5]. |
| `Failed` (background only) | `handover(write_unresolved)` | — |

Desk writes (`source = human`) use the same table. Their state changes apply even in human mode, but **no** agent reply is queued.

### 3.10 Other entry points

- **`on_timer`**: the guards and actions in 04 §3.3.
- **`on_ndr_closed`**: if the conversation is `CLOSED`, nothing. If it has an active write, set that write's `next_retry_at = now` so reconciliation runs at once: our write probably closed the NDR. Otherwise `CLOSED` with outcome `closed_in_tms`, `resolved_at`, timeline `NDR_CLOSED_IN_TMS`, no message and no write (interrupt 7).
- **`desk_action`**: acquire the lease with a 5 s wait, else 409 `CONVERSATION_BUSY`. Check that the user is assigned, or is an ops lead (403 `NOT_ASSIGNED`). Map the desk action (`prepaid` → `payment_mode`). For `opt_out`, run the STOP plan exactly as for a customer STOP, but with no confirmation message, since the desk is talking to the customer itself [LLD]. For the others, validate with the domain checks: `validate_concrete` for dates (07 §3.1), the format check and `check_pincode` for an address, and the brand's allowed actions. Then `writeback.request(source = human)`, `execute(deadline 20 s)`, and `decide_after_write`. Return the write status. The console answers 202.
- **`ops_resolved`**: `needs_ops = false`. If the state is `HANDED_OVER`, it becomes `CLOSED` and keeps the outcome `handed_over`. Timeline `OPS_RESOLVED`.

### 3.11 Eval turns (HLD §3.3)

Eval turns use the same `handle_inbound`, with these differences:
- They run inline in the web process.
- The deadline is 35 s, and the lease wait is the deadline minus 10 s.
- TMS calls use `TmsClientFactory.for_eval(cid)`.
- `live = False` in `decide_after_write`.

If the grader's key is missing (after a restart):
- A `CLOSED` conversation still accepts non-STOP messages. They get no reply.
- Everything else raises `EvalSessionExpired`, because the turn might need the TMS.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Lease busy (worker) | `LeaseBusy` | `Requeue(1)` | Reply a second later |
| Lease busy past the wait (eval, desk) | `LeaseBusy` after the wait | 409 `CONVERSATION_BUSY` (HLD §4.1) | Grader or desk retries |
| Fencing lost | `FencingLost` on commit | Roll back, including outbox rows. Alert `lease_lost`. The worker job retries and decides afresh. In eval: 409 `CONVERSATION_BUSY`. | One delayed turn. No double effect: write keys are derived from the payload. |
| Turn crashes after step 6, before step 8 | Lease expires (60 s) | Outbox rows exist. `write_retry` (live) or the next turn sees `WRITING` and replies `write_pending_notice`. | Possibly a delayed confirmation |
| LLM invalid or timed out twice | `gateway_failed` | `clarify` plus the current question, counted as a try [Arch §8]. Never a write on unvalidated data. | One clarifying question |
| Ledger refuses a write | `Refused(reason)` in step 6 | `decide_refused`: `ALREADY_BOOKED` → `booking_stands` and `needs_ops(change_request)`; `AFTER_RTO` → `CLOSED`, no reply; `DUPLICATE` with a different payload → handover(`write_unresolved`) | Customer told the booking stands, or handed to ops |
| Pincode check unavailable | `CheckUnavailable` | `pincode_check_retry`, not counted as a try | Customer resends the pincode |
| A late "yes" for a date that has passed | `validate_concrete` fails | Ask for a new day | One more question |
| Draft can't be decrypted | `CryptoError` | Start a fresh draft at the flow's first question. Alert `draft_unreadable` [LLD]. | Customer asked again |
| A state the table has no branch for | `decide` raises `NoTransition` | The turn fails. The job retries, then goes dead with alert `jobs_dead`. Tests (§6) make sure the table covers every pair. | The desk picks it up from the alert |

## 5. Dependencies

Internal: `app.understanding` (rules, masker, gateway), `app.domain` (dates, address, pincode, brands), `app.writeback`, `app.outbound` (composer, gate), `app.channels` (capabilities), `app.jobs.queue`, `app.recorder`, `app.db.repos`, `app.tms` (factory). `decide()`, `decide_after_write()`, `compute_stop_plan()`, `initial_flow()` and `opener_language()` import only `app.core`, `app.domain` and the flow tables.

## 6. Test plan

**Table-driven tests of `decide`** (pure, no database). Each case is `(context fixture, observation) → expected decision`, in YAML under `tests/unit/decide/`:
- Every flow × every state × every signal, so `NoTransition` is impossible (a generated coverage test asserts every pair has a case).
- Interrupt precedence: STOP beats abuse, abuse beats cancel, cancel beats discount, and so on, using messages that trigger two rules.
- The gold examples from requirements §6.2: "parso subah" → confirm +2 days morning; "pincode 41102" → `bad_pincode`, then "411021" → confirm; "I never ordered this. Cancel it." → `confirm_cancel`, then yes → `rto`; STOP after a booking → plan `rto_needed = True`; a Tamil discount ask → decline plus re-offer with no promise; silence → reminder → handover with no message.
- SD-22: three unclear replies → `tries_exhausted`; declined prepaid → re-attempt offered; everything declined → cancel last → `no_allowed_action`; a late reply after a handover resumes, but not in human mode.
- SD-04: "refused at door" + `changed_mind` → options with cancel last; RTO only after an explicit yes.
- D11: a change request after `rescued_reattempt` → `booking_stands`, outcome unchanged.
- Window edge: a "yes" at 00:05 IST to a proposal for yesterday evening → asks for a new day.
- `compute_stop_plan`: all four HLD §3.6 cases plus "fix in flight".

**Integration** (PostgreSQL, fake TMS, fake LLM, eval channel)
- Lost response during a confirmed re-attempt: one TMS effect, outcome `rescued_reattempt`, timeline `WRITE_REPLAYED` (the HLD §3.3 sequence).
- STOP during a turn that is composing a reply: with the fast path, the composed reply is `blocked` and only the STOP confirmation is delivered. After a booking the TMS shows RTO then opt-out, in that order.
- Takeover during a turn: the agent reply is `blocked (human_mode)`, `mode` stays `human` after the commit.
- Two concurrent eval messages on one conversation: one runs, the other waits for the lease; both responses are correct and in order.
- Crash injection after step 6 (kill before the TMS call): on restart the write runs once and the customer gets one confirmation.
- 300 gold conversations replayed through the eval hooks with the fake LLM fed recorded understandings: outcome accuracy target ≥ 90%, 100% on `opt_out`, `no_promise` and `close_politely` (HLD §5.1). The full G1 harness is out of scope here.
