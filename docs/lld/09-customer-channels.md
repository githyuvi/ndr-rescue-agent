# LLD 09: Customer channels, reply composer, guardrail and outbound gate

Implements the reply composer, outbound gate and channel adapters of ARCHITECTURE.md §3, invariant I3 (only the gate calls a channel) and T19 (at-least-once delivery). Decisions applied: SD-16 (a WhatsApp-style **web chat**, no WhatsApp), SD-23 (first contact), SD-24 (desk guardrail), SD-30 (a script per language), SD-32 (the STOP confirmation during a takeover) and SD-59 to SD-62 (the general question, the off-topic close and the wrong-number notice). Code: `app/channels/` (`port.py`, `registry.py`, `inbound.py`, `webchat/`, `eval/`), `app/outbound/` (`composer.py`, `guardrail.py`, `gate.py`, `templates/`, `promise_terms.yaml`), `app/core/channels.py`, `app/core/replies.py`.

**What the channel is now.** Customers use a WhatsApp-style web chat in the same frontend as the ops console (10 §3.12). A customer signs in by typing their phone number. There is no password and no verification: security is ignored on purpose, for the hackathon (SD-16). The agent never sends anything to a phone. It posts messages into the customer's **chat inbox**, and the customer's browser picks them up live over SSE.

**Why there is still a port.** The project owner asked for a swappable provider, and the web chat itself replaced WhatsApp. So the module stays a **provider-neutral port**: each provider declares what its platform allows (`ChannelCapabilities`), and the gate enforces rules from those declarations. Two providers are built, `webchat` and `eval`. WhatsApp and Telegram are described only as examples of how a provider would be added (§3.6).

```mermaid
flowchart LR
  TS["TurnService"] --> COMP["ReplyComposer<br/>catalogue + guardrail"]
  COMP -->|"queued message rows"| GATE["OutboundGate<br/>rules from capabilities"]
  GATE --> REG["ChannelRegistry"]
  REG --> WC["WebChatProvider<br/>(inbox + SSE)"]
  REG --> EV["EvalProvider<br/>(pickup by the eval hook)"]
  REG -.-> OTHER["WhatsApp, Telegram …<br/>(not built)"]
  CHAT["Customer chat UI<br/>POST /api/chat/…/messages"] --> IR["InboundRouter<br/>dedupe, STOP fast path"]
  IR --> JOBS["process_inbound job"]
  WC -->|"NOTIFY → SSE"| CHAT
```

## 1. Data structures

### 1.1 Capabilities (`app/core/channels.py`; in core so the decision code may read them)

```python
ChannelName  # app/core/enums.py: "webchat", "eval"
DeliveryStatus = Literal["sent", "delivered", "read", "failed"]

@dataclass(frozen=True)
class ChannelCapabilities:
    can_initiate: bool                     # may the business send the first message unprompted?
    session_window: timedelta | None       # free text only within this time after the customer's last message
    supports_templates: bool               # sends pre-approved templates by name
    delivery_receipts: frozenset[DeliveryStatus]
    max_text_chars: int
    pickup_delivery: bool                  # replies are collected by a caller instead of pushed (eval)
```

| Capability | `webchat` (built) | `eval` (built) | `whatsapp` (example, not built) | `telegram` (example, not built) |
|---|---|---|---|---|
| `can_initiate` | yes: posts into the inbox | yes | yes, with a template | no: the customer must start the bot |
| `session_window` | none | none | 24 h | none |
| `supports_templates` | no | no | yes | no |
| `delivery_receipts` | delivered (the chat screen fetched it), read (the thread was on screen) | none: delivered at pickup | sent, delivered, read, failed | none |
| `max_text_chars` | 2000 | 2000 | 4096 | 4096 |
| `pickup_delivery` | no | yes | no | no |

The web chat has no window, no templates and no cost per message, so for the two built providers the gate's window and template rules never fire. The rules stay in the gate so that a provider with those limits can be added without changing it.

### 1.2 Neutral content and events (`app/channels/port.py`)

```python
@dataclass(frozen=True) class TextContent: body: str
@dataclass(frozen=True) class TemplateContent:   # used only by providers with supports_templates
    key: str; language: Language; params: tuple[str, ...]; rendered: str
OutboundContent = TextContent | TemplateContent

@dataclass(frozen=True)
class SendReceipt: external_id: str | None; delivery: Literal["sent", "awaiting_pickup"]

class ChannelError(Exception):        # carries no message text
    kind: Literal["provider_down", "recipient_unreachable", "bad_content", "unknown"]
    retryable: bool; code = kind      # read by the job queue's error label

@dataclass(frozen=True)
class InboundMessage:
    channel: ChannelName; conversation_id: str     # the customer picks the thread, so no routing guess
    client_message_id: str                         # from the client: dedupes a double submit
    text: str; sent_at: datetime
```

On the web chat the customer chooses the thread they write in, so an inbound message always names its conversation. No routing by phone number is needed.

### 1.3 Templates and composed messages

`TemplateRef(key, values)` and `ReplySpec(parts, kind)` are in `app/core/replies.py` (05 §1.4). `values` hold data, not text: the composer writes dates, slots, codes, items and the payment in the reply language. `brand`, `item` and `ops_contact` come from the compose context.

```python
# app/outbound/composer.py
TONES = ("neutral", "warm", "formal")
MAX_ITEMS = 3; MAX_ITEM_CHARS = 60; MAX_ADDRESS_CHARS = 200     # in opener.general; the TMS sets no limit
TEMPLATE_PARAMS: dict[str, tuple[str, ...]]   # every key the code may ask for, with its slots (below)

@dataclass(frozen=True)
class ComposeContext: brand: str; item: str; ops_contact: str; max_text_chars: int = 2000

@dataclass(frozen=True)
class ComposedMessage:
    body: str                        # the final text, stored in message.text
    template_keys: tuple[str, ...]
    language: Language
    params: tuple[str, ...] = ()     # slot values, only for a message made of one template
    blocked: Block | None = None     # set when the guardrail replaced the text with fallback_safe
    def outbound(self, *, message_id, conversation_id, channel, kind) -> NewOutbound: ...
        # content = {templates: [...], params?: [...]}; author 'system' for stop_confirm, else 'agent'

@dataclass(frozen=True)
class Catalogue:
    templates: Mapping[Language, Mapping[str, str]]; words: Mapping[Language, Words]
    @classmethod
    def load(cls, directory: Path = TEMPLATE_DIR) -> "Catalogue": ...   # the start-up check; ConfigError
```

The STOP confirmation is a `system` message, so that the gate also lets it through during a takeover (SD-32).

**Template catalogue.** One file per language: `app/outbound/templates/{en,hinglish,hi,ta}.yaml`, each with `templates` and `words` (weekday and month names, and the tables `slot`, `greeting`, `day_reason`, `pincode_reason`, `missing`, `fix`, `payment`, `items`). The start-up check makes sure every key in `TEMPLATE_PARAMS` exists in all 4 files with exactly its slots, every word table is complete, and every text (slots removed) is in its language's own script by the rule of 06 §3.1: English and Hinglish in Latin script, Hindi in Devanagari, Tamil in Tamil script (SD-30).

| Group | Keys | Slots |
|---|---|---|
| Business-started | `opener.<5 reason codes>`, `opener.reschedule`, `reminder` | greeting, brand, item |
| General opener | `opener.general` (SD-59) | greeting, brand, `awb`, `items`, `address`, `payment` |
| Questions | `ask_day`, `ask_slot`, `ask_day_invalid`, `ask_address`, `ask_address_missing`, `offer_prepaid`, `offer_reattempt`, `offer_address`, `ask_refusal_reason`, `refusal_options`, `ask_order`, `ask_what_wrong`, `ask_whose` | `day_reason`, `dates`; `missing`; `options` |
| Validation | `bad_pincode`, `pincode_not_serviceable`, `pincode_check_retry` | `pincode_reason` |
| Confirm-backs | `confirm_reattempt`, `confirm_address`, `confirm_prepaid`, `confirm_cancel` | `date`, `slot`; `address` |
| Results | `booking_confirmed`, `address_updated`, `prepaid_switched`, `rto_confirmed`, `write_pending_notice` | `date`, `slot` |
| Interrupt prefixes | `decline_discount`, `steer_back`, `no_clear_reason`, `clarify`, `ask_text_only` | — |
| Closings | `stop_confirm`, `abuse_close`, `off_topic_close` (SD-61), `handover_notice`, `wrong_number_notice` (SD-62), `booking_stands`, `rto_override` (SD-53) | `ops_contact` (not `stop_confirm` and `wrong_number_notice`) |
| Special cases | `condolence` (SD-67), `received_notice` (SD-73), `other_parcel_notice` (SD-75), `day_not_chosen` (SD-70) | `ops_contact` (the first two) |
| System | `fallback_safe` | — |

`opener.reschedule` is used when the brand does not allow the reason's own fix (05 §3.1). `opener.general` is used when nobody could tell why the delivery failed (SD-59): it states no cause, and shows the order number, items, address and payment on separate lines. It may reach a stranger, so the caller passes the address without the house number (`address_hint`, 07 §3.2). `wrong_number_notice` goes to a stranger too: it thanks them and promises no contact.

Tone changes only the greeting (`Hello!`, `Hi there!`, `Dear customer,` in English): one wording per template to review. No template may promise a refund, discount, free delivery or waiver [Req], or a time for a call. Tests enforce this (§6). No outside approval is needed, because there are no Meta templates (SD-29).

## 2. Method signatures

```python
# app/channels/port.py
class ChannelProvider(Protocol):
    name: ChannelName
    capabilities: ChannelCapabilities
    async def send(self, conversation: ConversationRef, content: OutboundContent, *,
                   deadline: Deadline) -> SendReceipt: ...       # hand to the platform; raises ChannelError
    async def on_sent(self, tx: Tx, conversation: ConversationRef, message_id: str, *,
                      contact_key: str) -> None: ...             # in the transaction that marks it sent

# app/channels/registry.py (imported only by the gate and the entry points, I3)
class ChannelRegistry:
    def __init__(self, providers: Iterable[ChannelProvider]) -> None: ...
    def get(self, name: str) -> ChannelProvider: ...             # raises UnknownChannel
def build_registry(settings: Settings, recorder: Recorder) -> ChannelRegistry: ...
    # webchat always; eval when EVAL_HOOKS_ENABLED

# app/channels/inbound.py
class InboundRouter:
    def __init__(self, db, recorder, jobs: JobQueue, clock, contacts: ContactRepo, rules: Rules | None = None) -> None: ...
    async def accept(self, msg: InboundMessage) -> str: ...       # returns message_id; the chat API and eval hooks
    async def mark_delivered(self, conversation_id: str, message_ids: Sequence[str], at: datetime) -> None: ...
    async def mark_read(self, conversation_id: str, up_to_message_id: str, at: datetime) -> None: ...
    async def take_pickup(self, conversation_id: str) -> list[MessageRow]: ...   # eval only

# app/outbound/composer.py
class ReplyComposer:
    def __init__(self, catalogue: Catalogue | None = None, guardrail: Guardrail | None = None) -> None: ...
    def compose(self, spec: ReplySpec, *, language: Language, tone: str, ctx: ComposeContext) -> ComposedMessage: ...
async def record_guardrail_trip(recorder, tx, ref: ConversationRef, block: Block) -> None: ...

# app/outbound/guardrail.py (pure)
class Guardrail:
    def __init__(self, path: Path = PROMISE_TERMS) -> None: ...          # promise_terms.yaml; ConfigError
    def promise_term(self, text: str) -> str | None: ...
    def check(self, body: str, language: Language | None, *, reviewed_template: bool,
              max_chars: int = 2000) -> Pass | Block: ...
@dataclass(frozen=True) class Block: reason: Literal["placeholder", "promise_term", "too_long"]; term: str | None = None

# app/outbound/gate.py
class OutboundGate:
    def __init__(self, db, registry: ChannelRegistry, recorder, jobs: JobQueue, clock, guardrail=None) -> None: ...
    def capabilities(self, channel: str) -> ChannelCapabilities: ...
    async def send(self, message_id: str) -> Sent | Blocked | Deferred | Failed: ...
def send_job(message_id: str, conversation_id: str, due_at) -> NewJob: ...   # 04 §1.1
@dataclass(frozen=True) class Sent: external_id: str | None; delivery: str
@dataclass(frozen=True) class Blocked:
    reason: Literal["opted_out", "human_mode", "reminder_already_sent", "window_closed", "cannot_initiate", "guardrail"]
@dataclass(frozen=True) class Deferred: error: str      # retryable: still queued, a send_message job retries
@dataclass(frozen=True) class Failed: error: str
```

## 3. Algorithms

### 3.1 Compose

```text
compose(spec, language, tone, ctx):
  for ref in spec.parts:
      values = {greeting: tone (neutral if unknown), brand, item, ops_contact, **ref.values},
               keeping the slots of TEMPLATE_PARAMS[ref.key], each localised:
                 greeting, slot, day_reason, pincode_reason → the language's word table
                 date → "Sat, 26 Dec" in the language's names; dates → joined with "; "
                 missing → joined with ", "; options → one "• <fix>" line each
                 address → format_address(proposal, language) (07 §3.2); a string is cut to 200 characters
                 items (name, qty) → "Kurta × 1, Socks × 2": at most 3, names cut to 60 characters,
                       then the language's "+2 more"; "—" when there are none
                 payment (mode, amount) → COD: the word for cash on delivery, and ", ₹399" when the
                       amount is known; any other mode: the word for online payment
      parts.append(template.format_map(values))       # a missing value or unknown key raises: a bug
  body = "\n\n".join(parts)
  g = guardrail.check(body, language, reviewed_template = True, max_chars = ctx.max_text_chars)
  if g is Block: log composer.guardrail_block; return ComposedMessage(fallback_safe, (fallback_safe,), blocked = g)
  return ComposedMessage(body, keys, language, params (only for a single template))
```

The turn records a block with `record_guardrail_trip`: timeline `GUARDRAIL_TRIPPED {reason}` and alert `guardrail_template_block` (05 §3.5). `ops_contact` comes from brand config (SD-22).

### 3.2 Guardrail (T10, SD-24)

Text is folded before matching: NFKD, zero-width characters, soft hyphens and the Devanagari nukta dropped, NFC, casefolded, whitespace collapsed. The promise list (`promise_terms.yaml`) has `words` (whole words), `stems` (anywhere, because Indian words take endings) and `patterns` (regular expressions), in all 4 languages, and every list is checked whatever the language: people mix them.

| Check | Agent templates (`reviewed_template = True`) | Desk text, and agent text not from a reviewed template |
|---|---|---|
| A leftover `{param}` or a placeholder from 06 §1.3 | Block (`placeholder`, with the match) | Block |
| Longer than the channel's `max_text_chars` | Block (`too_long`, a bug) | Block |
| Promise terms (discount, % off, refund, cashback, free delivery, waive, voucher, coupon, "paisa wapas", "free mein", छूट, रिफंड, मुफ्त, தள்ளுபடி, இலவச, …) | Skipped: a reviewed "we can't offer a discount" would trip it | Block (`promise_term`), and return the term so the desk can rephrase (SD-24) |

Script per language is checked once for the templates, when the catalogue loads (§1.3). Desk text is not script-checked: desk users may write as they like.

### 3.3 Gate (I3): rules from capabilities

```text
send(message_id):                             # call it outside a transaction; safe to call again
  one transaction:
    lock the message row; m = message (must be outbound)
    if m.delivery != queued: return what happened to it (Sent, Blocked or Failed)
    ctx = SendContext of the conversation, locking the conversation and the contact     # T3
    p = registry.get(ctx.channel)                # UnknownChannel → Failed(unknown_channel)
    caps = p.capabilities
    1 opt-out:   a stop_confirm passes only if no stop_confirm was sent to this contact yet;
                 any other message to an opted-out contact → Blocked(opted_out)
    2 takeover:  m.author == agent and ctx.mode == human → Blocked(human_mode)   # stop_confirm is 'system'
    3 reminder:  m.kind == reminder and a reminder was already sent in this conversation → Blocked(reminder_already_sent)
    4 channel:   not caps.can_initiate and nothing exchanged yet → Blocked(cannot_initiate)
                 caps.session_window, the message is not a single template the provider supports, and the
                 customer's last message is older than the window (or none) → Blocked(window_closed)
    5 guardrail: reviewed = m.author != human and the message came from templates
                 guardrail.check(m.text, m.language, reviewed_template = reviewed, max_chars = caps.max_text_chars)
                 Block → Blocked(guardrail)
    6 send:      content = TemplateContent if caps.supports_templates and m is a single template, else TextContent
                 r = p.send(conversation, content), within 5 s
                 ChannelError not retryable → delivery failed (the kind), Failed
                 ChannelError retryable, or the 5 s ran out → log gate.send_failed; enqueue send_message
                       (due in 2 s; a no-op while one is active), Deferred
                 else mark_sent(m, r.external_id, r.delivery); p.on_sent(tx, …, contact_key);
                      timeline MESSAGE_OUT {message_id, kind}; for a reminder also REMINDER_SENT
  on Blocked:    delivery = blocked, block_reason; timeline MESSAGE_BLOCKED {message_id, reason}
  every outcome: notify message.created
```

The checks and the send share one transaction that locks the message, the conversation and the contact. A STOP or a takeover therefore either commits first and blocks the message, or waits until it is marked sent, and two senders cannot both pass the "only one" rules. A provider that called a network would hold that connection for up to 5 s; the built providers do no I/O in `send`.

The gate is the only module that calls a provider's `send` (an import rule, README §1). Every message passes these checks, whoever wrote it: the agent, the reminder timer, a desk user or the STOP confirmation. With the web chat, step 4 never blocks. It is kept so the gate needs no change when a provider with a window or templates is added.

### 3.4 Web chat provider (`app/channels/webchat/`)

**Send.** The message row is already stored. "Sending" means making it visible in the customer's inbox and telling their browser:
- `send` does nothing and returns `SendReceipt(external_id = None, delivery = 'sent')`.
- `on_sent`, in the gate's transaction: `NOTIFY chat_events {contact_key, conversation_id, message_id}`.

`contact_key` is the first 16 hex characters of the contact's keyed phone hash (README §5), never the number itself, so NOTIFY carries no PII (T11). A chat session computes the same key from its own phone hash, so it can match events even for a contact created after the customer signed in. The web process's chat SSE hub (10 §3.7) forwards the event to that customer's open browser tabs. The browser then fetches the thread.

**Delivery receipts.**
- *Delivered:* the customer's chat screen fetched the messages (`GET /api/chat/threads/{id}/messages`, 10 §3.5). `InboundRouter.mark_delivered` moves the returned outbound `sent` messages to `delivered`.
- *Read:* the thread was on screen. The browser calls `POST /api/chat/threads/{id}/read` with the newest message id it showed, and every outbound `sent` or `delivered` message up to it becomes `read`.
- Each change records timeline `MESSAGE_DELIVERY {message_id, status}`. If the opener is among them, `first_contact_at` is set the first time (SD-23).
- Status only ever moves forward (01 §3.4).

**Inbound.** The chat API (10 §3.5) calls `InboundRouter.accept` (§3.5). Replies come back through the job, the gate and SSE, normally in a few seconds (Arch §9.1).

**What the customer sees.** The web chat conversations of their contact on our own TMS tenant, in any state, newest first (by the last visible message, or the conversation's creation when nothing is visible yet), one thread per order (brand and item), each with an unread count. A conversation that ended or went to the desk before we wrote anything, such as one with a reason the customer can't fix (SD-60), is not listed: an empty thread would look as if an answer were coming. It appears once the desk writes in it. The customer can write in every thread they see, closed ones included. Inside a thread: messages with `direction = in`, and outbound messages whose delivery is `sent`, `delivered` or `read`. Messages that are `queued`, `blocked` or `failed` are never shown. Eval conversations belong to the graders' tenants and don't appear in the web chat.

### 3.5 Inbound

```text
InboundRouter.accept(msg):
  tx:
    ctx = SendContext of msg.conversation_id; its channel must be msg.channel, else NotFound
    m = messages.insert_inbound(conversation, channel, external_id = msg.client_message_id, text)
    if m is None (double submit, dedupe on (channel, external_id)):
        the first message with that id, if it is in this conversation → return its id
        else → 400 BAD_REQUEST (ClientMessageIdReused)
    conversation.last_inbound_at = msg.sent_at
    if rules.is_exact_stop(msg.text): contacts.set_opted_out(contact)      # D6 fast path
    if msg.channel != eval: enqueue process_inbound (P0, due now, dedupe inbound:<m.id>)
    timeline MESSAGE_IN {message_id}; notify message.created
  return m.id
```

Eval turns run inline instead of through the job (10 §3.9), so `accept` doesn't enqueue for them. `first_contact_at`, `last_inbound_at` and the delivery fields are not conversation **state**, so updating them outside the lease doesn't break I4. The fenced commit never writes these columns (01 §3.1).

### 3.6 Adding a provider later (WhatsApp, Telegram, SMS)

1. Implement `ChannelProvider` in `app/channels/<name>/` with its capabilities, `send` and `on_sent`. Add a webhook route for its inbound messages and delivery statuses. That route turns the provider's payload into an `InboundMessage` (routing by sender address to a conversation) and delivery updates.
2. Add the conversation's address on that channel (a phone number or chat id) to the schema, and the provider's environment variables to `.env.example` (CLAUDE.md §1).
3. Register it in `build_registry`, and make `Settings.live_channel` (README §6) an environment variable.
4. If the provider can't start a conversation (`can_initiate = false`, like Telegram), a link-issuing step is also needed. So is a new stakeholder decision on when "first contact" happens (SD-23).
5. Messaging real phones would reopen the questions WhatsApp raised: opt-in (SD-27), which numbers may be messaged (SD-28) and template approval (SD-29).

Nothing in the conversation engine, the composer or the gate changes.

### 3.7 Eval provider (`app/channels/eval/`)

- `send()` touches no network and returns `SendReceipt(None, "awaiting_pickup")`; `on_sent` does nothing.
- After a turn, the eval hook calls `InboundRouter.take_pickup(conversation_id)`, which locks every `awaiting_pickup` message, marks it `delivered`, records `MESSAGE_DELIVERY`, and returns them in send order. A reminder posted earlier by the worker is therefore returned **first** in the next response. The opener's pickup sets `first_contact_at` (SD-23).

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Double submit from the browser | Unique `(channel, external_id)` on the client message id | The existing message id is returned. No second turn. | None |
| Customer's browser is offline | No SSE connection | Messages wait in the inbox as `sent`. They are fetched and marked delivered when the chat opens. | The customer sees them on their next visit |
| SSE event missed | Client reconnects with `Last-Event-ID` (10 §3.7) | Replay or `resync`. The client refetches its threads. | A brief reload |
| Database down during send | Exception | Message stays `queued`. The stale-message sweep gives it a `send_message` job (04 §3.5). | A delayed reply |
| Provider error | `ChannelError` | Retryable: `Deferred`, retried by `send_message`; after 3 dead rounds the message is `failed` (04 §3.5). Otherwise `failed` at once. | A delayed reply, or the desk sees a failed message |
| A client message id reused in another thread | Dedupe hit with another conversation | 400 `BAD_REQUEST` | The client sends a new id |
| Customer writes to a closed thread | State `CLOSED` | Stored, and handled as a turn. STOP, a change request after a rescue (05 §3.7, D11) and, after an off-topic close, a message about the delivery (SD-63) have an effect. | Otherwise no reply |
| Guardrail blocks an agent template | Composer | `fallback_safe` text, timeline `GUARDRAIL_TRIPPED`, alert `guardrail_template_block` | The customer gets a safe generic message |
| Guardrail blocks a desk message | Guardrail in the console API (10 §3.4) | 422 `GUARDRAIL_BLOCKED` with the term; nothing is stored | The desk user rephrases |
| A template, word or slot is missing or in the wrong script; the promise list is missing | Start-up check (`ConfigError`) | Start-up fails | Deploy fails visibly |

## 5. Dependencies

- `pyyaml` (catalogue). No external messaging service.
- Internal: `app.db.repos` (messages, conversations, contacts, outbound), `app.jobs.queue`, `app.recorder`, `app.understanding.rules` (`is_exact_stop`), `app.understanding.script` (catalogue check), `app.understanding.masker` (`PLACEHOLDERS`), `app.domain.address` (`format_address`).
- Configuration: `EVAL_HOOKS_ENABLED` only. No channel credentials.

## 6. Test plan

**Gate** (`tests/unit/test_gate.py`: table-driven over capabilities, message and context)
- The rules that hold on every channel: an opted-out contact gets only one `stop_confirm`; human mode blocks agent messages but not human ones or the `system` STOP confirmation; a second reminder is blocked.
- The session window (a WhatsApp-like fake provider) at different ages; a channel that cannot initiate (Telegram-like). This proves the gate holds no provider-specific code.
- A reminder is recorded as one; a retryable error keeps the message queued with a job; a final error fails the message; a message that is no longer queued is not sent again.

**Gate and inbound** (`tests/integration/test_outbound.py`, PostgreSQL)
- Opt-out and takeover are read fresh at send time (T3); exactly one STOP confirmation, also during a takeover; exactly one reminder; a STOP waits for a send in progress and then blocks everything.
- A double submit creates one message; inbound is refused for the wrong thread or channel.
- A web chat send notifies and receipts only move forward; eval replies are picked up in order and no job is made.
- A retryable send error is retried by the send job; the sweep gives a forgotten message a job.

**Composer and guardrail** (`tests/unit/test_templates.py`)
- Every template renders in every language; each language is in its own script; every reason renders; values are written in the reply language, items and payment included; the general opener is one fact a line and still goes out with very long values; tone changes the greeting and parts are joined; every reason code has an opener; the STOP confirmation row is a `system` message.
- A missing value is a bug; a blocked template falls back.
- No template contains a promise, or promises a time for a call; the wrong-number notice promises no contact; desk promises are blocked in each language; ordinary desk text passes; placeholders and length.
- The words a confirm-back asks for are understood by the yes and no lexicons.
- Start-up fails on a bad catalogue or without a language file; the wording review list is complete.

**Web chat** (`tests/integration/test_chat_api.py`, 10 §6)
- The thread from opener to reply and read; blocked and queued messages stay hidden; a conversation handed over without a message is not a thread; a customer can write in a closed thread; one customer cannot reach another's thread; events reach only the owning customer.
