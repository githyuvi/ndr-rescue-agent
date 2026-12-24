# LLD 09: Customer channels, reply composer, guardrail and outbound gate

Implements HLD §3.2 stages 1 and 8, invariant I3 (only the gate calls a channel) and T19 (at-least-once delivery). Decisions applied: SD-16 (changed 2026-12-24: a WhatsApp-style **web chat**, no WhatsApp), SD-23 (first contact) and SD-24 (desk guardrail).

**What the channel is now.** Customers use a WhatsApp-style web chat in the same frontend as the ops console (10 §3.10). A customer signs in by typing their phone number. There is no password and no verification: security is ignored on purpose, for the hackathon (SD-16). The agent never sends anything to a phone. It posts messages into the customer's **chat inbox**, and the customer's browser picks them up live over SSE.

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

### 1.1 Capabilities

```python
ChannelName = NewType("ChannelName", str)          # "webchat", "eval"; later perhaps "whatsapp", "telegram"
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
| `max_text_chars` | 2000 [LLD] | 2000 | 4096 | 4096 |
| `pickup_delivery` | no | yes | no | no |

The web chat has no window, no templates and no cost per message, so for the two built providers the gate's window and template rules never fire. The rules stay in the gate so that a provider with those limits can be added without changing it.

### 1.2 Neutral content and events

```python
@dataclass(frozen=True)
class TextContent:
    body: str

@dataclass(frozen=True)
class TemplateContent:            # used only by providers with supports_templates
    key: TemplateKey; language: Language; params: tuple[str, ...]; rendered: str

OutboundContent = TextContent | TemplateContent

@dataclass(frozen=True)
class SendReceipt:
    external_id: str | None
    delivery: Literal["sent", "awaiting_pickup"]

class ChannelError(Exception):
    kind: Literal["provider_down", "recipient_unreachable", "bad_content", "unknown"]
    retryable: bool

@dataclass(frozen=True)
class InboundMessage:
    channel: ChannelName; conversation_id: str     # the customer picks the thread, so no routing guess
    client_message_id: str                         # UUID from the browser: dedupes a double submit
    text: str; sent_at: datetime
```

On the web chat the customer chooses the thread they write in, so an inbound message always names its conversation. The earlier "several active conversations for one phone" routing rule (T21) is no longer needed.

### 1.3 Templates and composed messages

```python
TemplateKey = NewType("TemplateKey", str)

class TemplateDef(BaseModel, frozen=True):
    key: TemplateKey
    text: str                        # with {param} slots
    params: tuple[str, ...]
    tone_variants: Mapping[str, str] = {}

@dataclass(frozen=True)
class TemplateRef:
    key: TemplateKey
    values: Mapping[str, str] = field(default_factory=dict)

@dataclass(frozen=True)
class ComposedMessage:
    content: OutboundContent
    body: str                        # the final text, stored in message.text
    template_keys: tuple[TemplateKey, ...]
    language: Language
```

**Template catalogue.** One file per language: `app/outbound/templates/{en,hinglish,hi,ta}.yaml`. A start-up check makes sure every key exists in all 4 files. Each file is in its language's own script: Tamil in Tamil script, English and Hinglish in Latin script, Hindi in Devanagari (SD-30).

| Group | Keys | Values |
|---|---|---|
| Business-started | `opener.<5 reason codes>`, `reminder` | brand, item |
| Questions | `ask_day`, `ask_slot`, `ask_day_invalid`, `ask_address`, `ask_address_missing`, `offer_prepaid`, `offer_reattempt`, `offer_address`, `ask_refusal_reason`, `refusal_options` | reason, options, missing |
| Validation | `bad_pincode`, `pincode_not_serviceable`, `pincode_check_retry` | reason |
| Confirm-backs | `confirm_reattempt`, `confirm_address`, `confirm_prepaid`, `confirm_cancel` | weekday, date, slot, address |
| Results | `booking_confirmed`, `address_updated`, `prepaid_switched`, `rto_confirmed`, `write_pending_notice` | weekday, date, slot |
| Interrupt prefixes | `decline_discount`, `steer_back`, `clarify`, `ask_text_only` | — |
| Closings | `stop_confirm`, `abuse_close`, `handover_notice`, `booking_stands` | ops_contact |
| System | `fallback_safe` | — |

The wording is written during the build. No template may promise a refund, discount, free delivery or waiver [Req]. A test enforces this (§6). No outside approval is needed, because there are no Meta templates (SD-29).

## 2. Method signatures

```python
# app/channels/port.py
class ChannelProvider(Protocol):
    name: ChannelName
    capabilities: ChannelCapabilities
    async def send(self, conversation: ConversationRef, content: OutboundContent, *,
                   deadline: Deadline) -> SendReceipt: ...       # raises ChannelError

# app/channels/registry.py
class ChannelRegistry:
    def __init__(self, providers: Iterable[ChannelProvider]) -> None: ...
    def get(self, name: ChannelName) -> ChannelProvider: ...      # raises UnknownChannel
def build_registry(settings: Settings) -> ChannelRegistry: ...    # webchat always; eval when EVAL_HOOKS_ENABLED

# app/channels/inbound.py
class InboundRouter:
    async def accept(self, msg: InboundMessage) -> str: ...       # returns message_id; used by the chat API and eval hooks
    async def mark_delivered(self, conversation_id: str, message_ids: Sequence[str], at: datetime) -> None: ...
    async def mark_read(self, conversation_id: str, up_to_message_id: str, at: datetime) -> None: ...

# app/outbound/composer.py
class ReplyComposer:
    def compose(self, spec: ReplySpec, *, language: Language, tone: str, ctx: ComposeContext) -> ComposedMessage: ...

# app/outbound/guardrail.py
class Guardrail:
    def check(self, body: str, language: Language, *, reviewed_template: bool) -> Pass | Block: ...
@dataclass(frozen=True) class Block: reason: Literal["placeholder", "promise_term", "too_long"]; term: Code | None = None

# app/outbound/gate.py
class OutboundGate:
    async def send(self, message_id: str) -> Sent | Blocked: ...
@dataclass(frozen=True) class Sent: external_id: str | None; delivery: str
@dataclass(frozen=True) class Blocked:
    reason: Literal["opted_out", "human_mode", "reminder_already_sent", "window_closed", "cannot_initiate", "guardrail"]
```

## 3. Algorithms

### 3.1 Compose

```text
compose(spec, language, tone, ctx):
  parts = []
  for ref in spec.parts:
      t = catalogue[language][ref.key]
      text = t.tone_variants.get(tone, t.text)
      values = localise(ref.values, language)          # weekday, month and slot names; dates as "Sat, 26 Dec"
      parts.append(text.format_map(StrictMap(values)))  # a missing value raises: a bug, caught by tests
  body = "\n\n".join(parts)
  g = guardrail.check(body, language, reviewed_template = True)
  if g is Block: body = catalogue[language]["fallback_safe"]; record GUARDRAIL_TRIPPED; alert guardrail_template_block
  return ComposedMessage(TextContent(body), body, keys, language)
```

Weekday, month and slot names follow SD-30: English names for `en`, English names in Latin script for `hinglish`, Devanagari for `hi` and Tamil script for `ta`. `ops_contact` comes from brand config (SD-22).

### 3.2 Guardrail (T10, SD-24)

| Check | Agent templates (`reviewed_template = True`) | Desk text, and any future LLM text |
|---|---|---|
| A leftover `{param}` or a placeholder from 06 §1.3 | Block | Block |
| Script matches the language (the 60% rule of 06 §3.1, ignoring the values filled in) | Checked once, when the catalogue loads. Start-up fails on a mismatch. | Not checked: desk users may write as they like |
| Promise terms in the 4 languages (discount, % off, refund, cashback, free delivery, waive, voucher, coupon, "paisa wapas", "free mein", छूट, रिफंड, मुफ्त, தள்ளுபடி, இலவச, பணம் திருப்பி …) | Skipped: a reviewed "we can't offer a discount" would trip it (HLD §4.9) | Block, and return the term so the desk can rephrase (SD-24) |
| Longer than the channel's `max_text_chars` | Block (a bug) | Block |

### 3.3 Gate (I3): rules from capabilities

```text
send(message_id):
  m = message row (must be queued)
  one short read transaction (fresh, not from the turn):      # T3
      conv = conversation(m.conversation_id); opted_out = contact.opted_out
      p = registry.get(conv.channel); caps = p.capabilities
  1 opt-out:   if opted_out and not (m.kind == stop_confirm and no stop_confirm was sent to this contact yet):
                   → Blocked(opted_out)
  2 takeover:  if m.author == agent and conv.mode == human → Blocked(human_mode)
  3 reminder:  if m.kind == reminder and a reminder was already sent in this conversation → Blocked(reminder_already_sent)
  4 content:   if this is the first message and not caps.can_initiate → Blocked(cannot_initiate)
               if caps.session_window and the window is closed and m.content is TextContent → Blocked(window_closed)
               if m.content is TemplateContent and not caps.supports_templates: send TextContent(rendered)
  5 send:      r = p.send(conv, content, deadline = 5 s)
               mark_sent(m, r.external_id, r.delivery); timeline MESSAGE_OUT {message_id, kind}
               if m.kind == reminder: timeline REMINDER_SENT
  on Blocked:  message.delivery = blocked, block_reason; timeline MESSAGE_BLOCKED {reason}
  on ChannelError: retryable → stay queued and enqueue send_message (04); otherwise delivery = failed
```

The gate is the only module that calls a provider's `send` (an import-linter contract, README §1). Every message passes these checks, whoever wrote it: the agent, the reminder timer, a desk user or the STOP confirmation. With the web chat, step 4 never blocks. It is kept so the gate needs no change when a provider with a window or templates is added.

### 3.4 Web chat provider (`app/channels/webchat/`)

**Send.** The message row is already stored. "Sending" means making it visible in the customer's inbox and telling their browser:
```text
send(conv, content):
  in one transaction: delivery = 'sent', sent_at = now; pg_notify('chat_events', {contact_key, conversation_id, message_id})
  return SendReceipt(external_id = None, delivery = 'sent')
```
`contact_key` is the first 16 hex characters of the contact's keyed phone hash (README §5), never the number itself, so NOTIFY carries no PII (HLD §3.8). A chat session computes the same key from its own phone hash, so it can match events even for a contact created after the customer signed in. The web process's chat SSE hub (10 §3.7) forwards the event to that customer's open browser tabs. The browser then fetches the message.

**Delivery receipts.**
- *Delivered:* the customer's chat screen fetched the message (`GET /api/chat/conversations/{id}/messages`, 10 §3.10). `InboundRouter.mark_delivered` sets `delivery = delivered` on every outbound message returned. If the opener is among them and `first_contact_at` is null, it sets `first_contact_at` (SD-23).
- *Read:* the thread was on screen. The browser calls `POST …/read` with the newest message id it showed, and every outbound message up to it becomes `read`.
- Status only ever moves forward (01 §3.4).

**Inbound.** The chat API (10 §3.10) calls `InboundRouter.accept` (§3.5). Replies come back through the job, the gate and SSE, normally in a few seconds (HLD §5.1: live reply p95 ≤ 10 s).

**What the customer sees.** Every conversation of their contact on our own TMS tenant, newest first, one thread per order (brand and item), each with an unread count. Inside a thread: messages with `direction = in`, and outbound messages whose delivery is `sent`, `delivered` or `read`. Messages that are `queued` or `blocked` are never shown. Eval conversations belong to the graders' tenants and don't appear in the web chat.

### 3.5 Inbound

```text
InboundRouter.accept(msg):
  tx:
    conv = conversation(msg.conversation_id)
    m = messages.insert_inbound(msg.channel, external_id = msg.client_message_id, conv, msg.text)
    if m is None: return the existing message id                # double submit: dedupe on (channel, external_id)
    update conv: last_inbound_at = msg.sent_at, last_message_at = now
    if rules.is_exact_stop(msg.text): contacts.set_opted_out(conv.contact)   # D6 fast path
    if conv.channel != 'eval': jobs.enqueue(process_inbound, conversation, message, dedupe inbound:<m.id>)
    timeline MESSAGE_IN {message_id}; notify message.created
  return m.id
```

Eval turns run inline instead of through the job (10 §3.9), so `accept` doesn't enqueue for them. `first_contact_at`, `last_inbound_at` and the delivery fields are not conversation **state**, so updating them outside the lease doesn't break I4. The fenced commit never writes these columns (01 §3.1).

### 3.6 Adding a provider later (WhatsApp, Telegram, SMS)

1. Implement `ChannelProvider` in `app/channels/<name>/` with its capabilities and `send`. Add a webhook route for its inbound messages and delivery statuses. That route turns the provider's payload into an `InboundMessage` (routing by sender address to a conversation) and delivery updates.
2. Add the conversation's address on that channel (a phone number or chat id) to the schema, and the provider's environment variables to `.env.example` (CLAUDE.md §1).
3. Register it in `build_registry`, and make `Settings.live_channel` (README §6) an environment variable.
4. If the provider can't start a conversation (`can_initiate = false`, like Telegram), a link-issuing step is also needed. So is a new stakeholder decision on when "first contact" happens (SD-23).
5. Messaging real phones would reopen the questions WhatsApp raised: opt-in (SD-27), which numbers may be messaged (SD-28) and template approval (SD-29).

Nothing in the conversation engine, the composer or the gate changes.

### 3.7 Eval provider

- `send()` touches no network and returns `SendReceipt(None, "awaiting_pickup")`.
- After a turn, the eval hook calls `MessageRepo.take_awaiting_pickup(conversation_id)`, which returns every `awaiting_pickup` message in `created_at` order and marks it `delivered`. A reminder posted earlier by the worker is therefore returned **first** in the next response (H1 proposal). The opener's pickup sets `first_contact_at` (SD-23).

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Double submit from the browser | Unique `(channel, external_id)` on the client message id | The existing message id is returned. No second turn. | None |
| Customer's browser is offline | No SSE connection | Messages wait in the inbox as `sent`. They are fetched and marked delivered when the chat opens. | The customer sees them on their next visit |
| SSE event missed | Client reconnects with `Last-Event-ID` (10 §3.7) | Replay or `resync`. The client refetches its threads. | A brief reload |
| Database down during send | Exception | Message stays `queued`. `send_message` job retries (04). | A delayed reply |
| Customer writes to a closed thread | State `CLOSED` | Stored. Only STOP, or a change request after a rescue, has an effect (05 §3.7, D11). | Usually no reply |
| Guardrail blocks an agent template | Composer | `fallback_safe` text, alert | The customer gets a safe generic message |
| Guardrail blocks a desk message | Composer for desk text (10 §2) | 422 `GUARDRAIL_BLOCKED` with the term | The desk user rephrases |
| A template is missing for a language | Start-up check | Start-up fails | Deploy fails visibly |

## 5. Dependencies

- `pyyaml` (catalogue). No external messaging service.
- Internal: `app.db.repos` (messages, conversations, contacts), `app.jobs.queue`, `app.recorder`, `app.understanding.rules.is_exact_stop`.
- Configuration: `EVAL_HOOKS_ENABLED` only. No channel credentials.

## 6. Test plan

**Port contract** (run against every registered provider, plus a `FakeProvider` with configurable capabilities)
- The gate tests below pass with WhatsApp-like capabilities (a 24 h window, templates) and Telegram-like ones (`can_initiate = false`). This proves the gate holds no provider-specific code.

**Gate** (table-driven over capabilities × state)
- An opted-out contact: everything is blocked except exactly one `stop_confirm`; a second `stop_confirm` is blocked.
- Human mode blocks agent messages but not human ones. A second reminder is blocked.
- A takeover committed between compose and send blocks the reply (T3).
- With a 24 h window (fake provider): text at 23 h 59 m passes, at 24 h 01 m is blocked; with `can_initiate = false` the first message is blocked.

**Composer and guardrail**
- Every key renders in all 4 languages with sample values. No template contains a promise term (a lexicon scan in CI). The script check passes for every template, including Tamil in Tamil script and Hindi in Devanagari (SD-30). Sample bodies stay under 2000 characters.
- Desk text "I can give you 10% off" in each language → `Block(promise_term)`.

**Web chat** (PostgreSQL, worker running)
- Opener posted at first contact → the customer signs in with the NDR phone → the thread lists the opener → fetching marks it `delivered` and sets `first_contact_at` → `POST …/read` marks it `read`.
- The customer sends "parso subah" → the reply arrives over SSE within 10 s; a double submit with the same client message id creates one message and one turn.
- STOP while a reply is being composed: only the STOP confirmation becomes visible (D6).
- `queued` and `blocked` messages never appear in `GET …/messages`.
- A customer of another tenant (an eval conversation) is not listed.
