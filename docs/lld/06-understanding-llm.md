# LLD 06: Understanding and the LLM gateway

Implements HLD §4.8 (LLM gateway contract), §4.9 (Understanding port), invariants I2 (only masked text reaches the LLM) and I7 (LLM output is data, never a command), Arch §5.3 (no address text to the LLM), SD-05 (placeholders only) and B3 (native script).

## 1. Data structures

### 1.1 Script and language

`Script` and `Language` are defined in README §2. Script detection is deterministic. The LLM only separates English from Hinglish in Latin script (Arch §3).

### 1.2 Rule results

```python
class RuleResult:   # tagged union
    Stop()          # exact STOP match
    Abuse(lexicon_hit: Code)
    Yes(); No()     # whole-message keyword cover, only in CONFIRMING
    Cancel(); Discount(); AddressOk()      # address-flow lexicons (no LLM there)
    AddressText()   # address flow: hand the text to the address parser (07)
    NeedsLLM()
```

### 1.3 Masked text

```python
class MaskedText:
    """Text with PII replaced by placeholders. Only Masker.mask() can build one (I2)."""
    __slots__ = ("_value",)
    def __init__(self, value: str, *, _token: object) -> None:
        if _token is not _MASKER_TOKEN: raise TypeError("MaskedText is created only by Masker")
        self._value = value
    def __str__(self) -> str: return self._value

PLACEHOLDERS = ("[customer name]", "[phone number]", "[address]", "[pincode]", "[city]",
                "[landmark]", "[email]", "[number]")

@dataclass(frozen=True)
class KnownPII:          # from the context; revealed only inside the masker
    name_tokens: tuple[str, ...]; phone: str; line1: str; city: str; pincode: str
    draft_landmark: str | None; draft_line1: str | None
```

`_MASKER_TOKEN` is a module-private `object()` in `masker.py`. It stops accidental construction. A CI test also scans the imports (README §1).

### 1.4 Gateway contract (HLD §4.8)

```python
DayExpr = RelativeDay(offset_days: int) | WeekdayDay(weekday: Weekday) | CalendarDay(day: int, month: int)

class UnderstandInput(BaseModel, frozen=True):
    message: MaskedText
    recent_turns: tuple[tuple[Literal["customer","agent"], MaskedText], ...]   # at most 4
    flow: Literal["reschedule","prepaid","refusal","cancel","generic"]
    state: Literal["OPENED","REMINDED","COLLECTING","CONFIRMING","CLOSED"]      # CLOSED: D11 change requests
    expecting: tuple[Literal["day","slot","acceptance","reason","yes_no"], ...]
    language_hint: Language | None

class Understanding(BaseModel, frozen=True):
    language: Language
    intent: Intent           # the 14 values of HLD §4.8, plus callback_request (SD-34)
    schedule: Schedule | None        # {day: DayExpr | None, slot: Slot | None, clock_time: "HH:MM" | None}
    refusal_reason: RefusalReason | None
    confidence: float        # 0..1

class GatewayError(BaseModel, frozen=True):
    kind: Literal["timeout","transient","invalid_output","refused","misconfigured","deadline"]
```

### 1.5 Wire schema sent to the model

The nested `schedule.day` union is sent flattened, because a flat schema is easier for models to follow. `Understanding.from_wire()` rebuilds it, and rejects combinations that don't fit together. Gemini can enforce this schema. DeepSeek's JSON mode guarantees only a JSON object, not this schema, so the schema is also written into the system prompt (§3.8). Either way, our own validation (§3.7) decides what is accepted.

```json
{
  "type": "object", "additionalProperties": false,
  "required": ["language","intent","day_kind","offset_days","weekday","cal_day","cal_month",
               "slot","clock_time","refusal_reason","confidence"],
  "properties": {
    "language":   {"enum": ["en","hinglish","hi","ta"]},
    "intent":     {"enum": ["schedule","confirm_yes","confirm_no","accept_prepaid","decline_prepaid",
                            "give_reason","cancel_order","not_ordered","discount_or_refund",
                            "change_booking","callback_request","off_topic","abuse","stop","unclear"]},
    "day_kind":   {"enum": ["relative","weekday","calendar","none"]},
    "offset_days":{"type": ["integer","null"]},
    "weekday":    {"enum": ["mon","tue","wed","thu","fri","sat","sun", null]},
    "cal_day":    {"type": ["integer","null"]},
    "cal_month":  {"type": ["integer","null"]},
    "slot":       {"enum": ["morning","afternoon","evening", null]},
    "clock_time": {"type": ["string","null"]},
    "refusal_reason": {"enum": ["not_ordered","not_home","address_wrong","no_cash","changed_mind","other", null]},
    "confidence": {"type": "number"}
  }
}
```

The schema has **no free-text field**. The model can't produce text that reaches a customer (T10), and no placeholder can leak back out (I7).

## 2. Method signatures

```python
# app/understanding/script.py
def detect_script(text: str) -> Script: ...

# app/understanding/rules.py
class Rules:
    def __init__(self, lexicons: Lexicons) -> None: ...      # loaded from app/understanding/lexicons/*.txt
    def check(self, text: str, *, state: State, flow: Flow, language: Language | None) -> RuleResult: ...
    def is_exact_stop(self, text: str) -> bool: ...          # also used by the STOP fast path (05 §3.6)
    def hinglish_hint(self, text: str) -> bool: ...

def derive_language(script: Script, u: Understanding | None, text: str, previous: Language | None,
                    rules: Rules) -> Language: ...

# app/understanding/masker.py
class Masker:
    def mask(self, text: str, known: KnownPII) -> tuple[MaskedText, PlaceholderMap]: ...
    def mask_outbound(self, text: str, known: KnownPII) -> MaskedText: ...   # agent texts in recent_turns
PlaceholderMap = Mapping[str, tuple[str, ...]]    # placeholder → originals; stays in the process

# app/understanding/gateway.py
class LlmGateway:
    def __init__(self, provider: LlmProvider, recorder: Recorder, db, clock: Clock, settings: Settings) -> None: ...
    async def understand(self, inp: UnderstandInput, *, conversation: ConversationRef,
                         deadline: Deadline) -> Understanding | GatewayError: ...

class LlmProvider(Protocol):
    async def complete_json(self, *, system: str, user: str, schema: dict,
                            timeout_s: float) -> ProviderResult: ...      # raises ProviderError

@dataclass(frozen=True)
class ProviderResult:
    text: str; model: str; input_tokens: int; output_tokens: int
    cache_read_tokens: int; cache_write_tokens: int; latency_ms: int; request_id: str | None

class ProviderError(Exception):
    kind: Literal["timeout","transient","refused","truncated","empty","misconfigured"]

# app/understanding/providers/
class DeepSeekProvider(LlmProvider): ...        # §3.6, the default
class GeminiProvider(LlmProvider): ...          # §3.6, the alternative
def build_provider(settings: Settings) -> LlmProvider: ...   # by LLM_PROVIDER
```

## 3. Algorithms

### 3.1 Script detection

1. NFC-normalise. Count letters by Unicode block: Devanagari U+0900–U+097F, Tamil U+0B80–U+0BFF, and Latin (`A–Z`, `a–z` and Latin-1 letters). Digits, punctuation and emoji are ignored.
2. No letters at all → `NONE`.
3. One script has at least 60% of the letters → that script.
4. Otherwise → `MIXED`, and the majority script is used when deriving the language.

### 3.2 Language derivation (reply follows the customer, SD-25)

| Script | Language |
|---|---|
| Devanagari (or mixed with a Devanagari majority) | `hi` |
| Tamil (or mixed with a Tamil majority) | `ta` |
| Latin, LLM called | `u.language` if it is `en` or `hinglish`. Otherwise fall through. |
| Latin, no LLM call | `hinglish` if `hinglish_hint(text)` finds a word from the Hinglish list (haan, nahi, kal, parso, theek, hai, mein, ghar, subah, shaam, …), otherwise the previous language if it was `en` or `hinglish`, otherwise `en` |
| `NONE` (only digits or emoji) | The previous language, or `en` |

### 3.3 Code rules

Tokenisation splits on whitespace and on punctuation of category `P*` or `S*`, after NFC and casefolding. It does not use `\b`: Python's word boundary breaks inside Devanagari and Tamil words, because combining vowel signs are not `\w`. Lexicons hold phrases of one or more tokens, matched as token sequences.

```text
check(text, state, flow, language):
  t = tokens(text)
  if is_exact_stop(text): return Stop
  if any abuse phrase in t: return Abuse
  if flow == ADDRESS:                                   # never NeedsLLM in the address flow
      if any cancel phrase in t: return Cancel
      if any discount phrase in t: return Discount
      if state == CONFIRMING and covers(t, yes): return Yes
      if state == CONFIRMING and covers(t, no):  return No
      if any address_ok phrase in t and no digit in text: return AddressOk
      return AddressText
  if state == CONFIRMING:
      if covers(t, yes): return Yes
      if covers(t, no):  return No
  return NeedsLLM

is_exact_stop(text):  strip whitespace, a trailing run of . ! and emoji, casefold;
                      equal to one of {"stop", "स्टॉप", "ஸ்டாப்"} [Prop]
covers(t, lexicon):   1 ≤ len(t) ≤ 5, and the whole token list is a concatenation of phrases from the
                      lexicon (greedy, longest phrase first). "Haan sahi hai" → "haan" + "sahi hai" → Yes.
                      "yes but friday" has tokens left over → no cover → NeedsLLM.
```

Lexicons live in `app/understanding/lexicons/<name>.<lang>.txt`, one phrase per line, and are reviewed like code [LLD]:

| Lexicon | Examples (not complete) |
|---|---|
| `yes` | yes, ok, okay, sure, confirm, correct, haan, ha, ji, theek hai, sahi hai, bilkul, हाँ, हां, जी, ठीक है, सही है, ஆம், சரி, ஓகே |
| `no` | no, nope, nahi, nahin, नहीं, ना, இல்லை. **Not** "don't want" words such as வேண்டாம் or "nahi chahiye": in a cancel confirmation they are ambiguous, so they go to the LLM. |
| `cancel` | cancel, cancel kar do, nahi chahiye, रद्द, कैंसल, ரத்து |
| `discount` | discount, refund, cashback, offer, free delivery, chhoot, paisa wapas, छूट, रिफंड, தள்ளுபடி |
| `address_ok` | address sahi hai, address is correct, same address, पता सही है, முகவரி சரி |
| `abuse` | maintained privately in the same format. It is checked in with the code, with no customer data in it. |
| `hinglish` | haan, nahi, kal, parso, theek, hai, mein, ghar, subah, shaam, bhai, kya |

`CallbackRequest` (SD-34): the whole message is an opt-out phrase plus a "call me" phrase (`callback.*`, `callback_filler.*`), checked in every flow after `abuse`. It hands the conversation to the desk and does not opt the customer out.

The LLM intents `stop`, `abuse` and `callback_request` are a backup for anything these rules miss (Arch §3). `callback_request` catches freely phrased "call me instead" messages, which also go to the desk and are not an opt-out (SD-34).

### 3.4 PII masking

Applied in this order. Each step replaces its matches with the placeholder:
1. Phone: the known phone in any of its forms (10 digits, `+91`, a leading `0`, spaces or dashes inside), then any `(?<!\d)[6-9]\d{9}(?!\d)` → `[phone number]`.
2. Email: `\S+@\S+\.\w+` → `[email]`.
3. Address spans found by the address parser's `detect_spans` (07 §2): a pincode-like number next to a pin marker, landmark-marker phrases, and the known `line1` and draft line1 (compared without case or extra spaces) → `[address]`. Any remaining 6-digit number → `[pincode]`.
4. The known city → `[city]`. The known landmark → `[landmark]`.
5. Name: each known name token of 3 or more letters, compared without case, plus the phrase after a self-introduction marker ("my name is", "main … bol raha", "मेरा नाम", "என் பெயர்"), up to 2 tokens → `[customer name]`.
6. Digit runs of 8 or more → `[number]`.

Known limit (H10): a name written in Devanagari or Tamil when the NDR has it only in Latin script is caught by step 5 only after a self-introduction marker. The CI canary measures recall on transliterated names. If recall is low, transliterated variants are added later.

`mask_outbound` applies the same steps to agent messages, because confirm-back texts contain the address. That way `recent_turns` never carries raw PII either.

### 3.5 `understand` (the gateway)

```text
understand(inp, conversation, deadline):
  user = canonical_json({flow, state, expecting, language_hint,
                         recent_turns: [{role, text: str(m)}], message: str(inp.message)})
  for attempt in (1, 2):                              # one retry [Arch §8]
      if not deadline.fits(1.0): return GatewayError("deadline")
      try:
          r = await provider.complete_json(system = SYSTEM_PROMPT, user = user,
                                           schema = WIRE_SCHEMA, timeout_s = deadline.cap(8.0))
      except ProviderError as e:
          record(attempt, ok = False, kind = e.kind)
          if e.kind == "misconfigured": raise alert llm_misconfigured; return GatewayError("misconfigured")
          continue
      record_cost(r)                                  # cost_record + timeline LLM_CALL (metadata only)
      try:
          u = Understanding.from_wire(json.loads(r.text))       # enums, ranges, consistency (§3.7)
      except (ValueError, ValidationError):
          record(attempt, ok = False, kind = "invalid_output"); continue
      timeline INTENT {intent, language, confidence}
      return u
  return GatewayError(last kind)
```

### 3.6 LLM providers: DeepSeek or Gemini

The project owner chose a DeepSeek flash model or Gemini on 2026-12-24 (ARCHITECTURE.md §11). Both sit behind the `LlmProvider` port, so switching is a configuration change and nothing in the gateway depends on the provider. `LLM_PROVIDER` picks one (`deepseek`, the default, or `gemini`), and `LLM_MODEL` names the model.

The facts below come from the providers' documentation as read on 2026-12-24. Model IDs and SDK details change, so the build checks them again before coding against them.

| | DeepSeek (default) | Gemini (alternative) |
|---|---|---|
| Model | `deepseek-flash` (DeepSeek-V4.1-Flash). `deepseek-v4-pro` also exists. | `gemini-3.8-flash` (stable). `gemini-3.5-flash-lite` is a cheaper stable option. |
| API and SDK | OpenAI-compatible, base URL `https://api.deepseek.com`. Called with the `openai` Python SDK (`AsyncOpenAI(base_url=…)`). | The `google-genai` SDK (`from google import genai`). The docs show structured output on the Interactions API (`client.interactions.create(..., response_format={…, "mime_type": "application/json", "schema": …})`). The async form isn't stated, so the build confirms it. |
| JSON output | `response_format={"type": "json_object"}`. A JSON object only, no schema enforcement. The prompt must contain the word "json" and an example. Invalid output comes back as **blank content** with `finish_reason = stop`, which must be retried. | Schema enforced from the JSON schema (a Pydantic model's `model_json_schema()` is accepted). |
| Caching | Automatic prefix caching, best effort. Usage reports `prompt_cache_hit_tokens` and `prompt_cache_miss_tokens`. | Implicit caching on 2.5 and newer models, with a minimum prefix of 4,096 tokens on 3.x models. Usage reports `total_input_tokens` and `total_cached_tokens` (Interactions API). Our prompt may be shorter than 4,096 tokens, and then it is simply not cached. |
| Price (per 1 M tokens, USD) | Cache hit $0.003–0.006, miss $0.15–0.30, output $0.60–1.20 (off-peak to peak) | See the provider's price page at build time |

```python
class DeepSeekProvider:
    def __init__(self, api_key: SecretStr, model: str = "deepseek-flash") -> None:
        self._client = openai.AsyncOpenAI(api_key=api_key.get_secret_value(),
                                          base_url="https://api.deepseek.com",
                                          max_retries=0,            # the gateway does the single retry
                                          timeout=10.0)
        self._model = model

    async def complete_json(self, *, system, user, schema, timeout_s) -> ProviderResult:
        t0 = monotonic()
        try:
            r = await self._client.with_options(timeout=timeout_s).chat.completions.create(
                model=self._model,
                messages=[{"role": "system", "content": system},     # static: the cached prefix
                          {"role": "user", "content": user}],
                response_format={"type": "json_object"},
                max_tokens=400,                                      # the output is small (§1.5)
            )
        except openai.APITimeoutError:                                  raise ProviderError("timeout")
        except (openai.RateLimitError, openai.APIConnectionError,
                openai.InternalServerError):                            raise ProviderError("transient")
        except (openai.AuthenticationError, openai.PermissionDeniedError,
                openai.NotFoundError, openai.BadRequestError):          raise ProviderError("misconfigured")
        choice = r.choices[0]
        if choice.finish_reason == "length":         raise ProviderError("truncated")
        text = (choice.message.content or "").strip()
        if not text:                                 raise ProviderError("empty")    # DeepSeek's invalid-JSON signal
        u = r.usage
        return ProviderResult(text, r.model, u.prompt_tokens, u.completion_tokens,
                              cache_read_tokens=getattr(u, "prompt_cache_hit_tokens", 0) or 0,
                              cache_write_tokens=0,
                              latency_ms=int((monotonic() - t0) * 1000), request_id=r.id)
```

`GeminiProvider` has the same shape:
- It sends `system` as the system instruction, `user` as the input, and the schema in the JSON response format.
- It maps SDK timeouts and HTTP 429 or 5xx errors to `transient` or `timeout`, auth and bad-request errors to `misconfigured`, and a blocked or empty response to `refused` or `empty`.
- It reads the cached-token count from the usage fields in the table.

The exact Gemini calls are written once the SDK version is pinned.

Notes:
- **Prompt caching.** Both providers cache a repeated prefix automatically. The system prompt is therefore a frozen string, with no dates, ids or per-conversation data, and it always comes first. Everything that changes goes in the user message.
- **Third-party AI rule.** Only `MaskedText` reaches either provider (I2, SD-05). Whether a provider's data-retention terms and data location are acceptable for production is still ARCHITECTURE.md Q2.
- **Request id.** The provider's request id is logged, as an allow-listed field, so failures can be traced.

### 3.7 Output validation (I7)

`Understanding.from_wire(d)` raises unless all of these hold:
- Every enum value is valid. `confidence` is between 0 and 1.
- `day_kind = relative` ⇒ `offset_days` is between −7 and 14. Values outside 0..3 are passed on, so that `resolve_day` can reply with the right reason, such as "past" or "beyond the window".
- `day_kind = weekday` ⇒ `weekday` is set.
- `day_kind = calendar` ⇒ `cal_day` is 1–31 and `cal_month` is 1–12.
- `day_kind = none` ⇒ all the day fields are null.
- `clock_time` matches `^([01]\d|2[0-3]):[0-5]\d$`.
- `intent = give_reason` ⇒ `refusal_reason` is set.

The model returns the expression (for example "+2 days" or "Friday"). Code resolves the date (07 §3.1, Req §9). `stop` and `abuse` from the model are acted on (05 §3.7.1), but STOP is matched in code first.

### 3.8 System prompt outline (`app/understanding/prompts/understand_v1.md`)

1. The task: classify one customer message in a delivery-rescue chat. Output only the JSON schema.
2. Placeholders: `[customer name]`, `[address]` and the others are masked values. Never guess what they are.
3. The intent definitions, one line each, with the precedence rule: if a message both gives a day and asks for a discount, use `discount_or_refund` and still fill the day fields.
4. Day expressions: aaj / आज / இன்று = 0. kal / कल / நாளை = +1 when it refers to delivery. parso / परसों / நாளை மறுநாள் = +2. narso = +3. Weekday names in the 4 languages. "5 baje" → `clock_time` 17:00 unless "subah" or "morning" is said.
5. Language: `hinglish` means Hindi words in Latin script.
6. Few-shot examples: two per intent across the 4 languages, all synthetic and masked.
7. The output format: the word "json", the wire schema of §1.5 written out field by field, and one complete example object. DeepSeek's JSON mode needs this (§3.6), and it does no harm with Gemini.

The prompt is versioned (`_v1`). The version is stored in the `LLM_CALL` timeline details, so G1 results can be traced to a prompt.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Timeout or transient error | `ProviderError(timeout \| transient)` | One retry within the deadline, then `GatewayError` | A clarifying question (05) |
| Invalid JSON or a failed validation | `ValidationError` | One retry, then `GatewayError("invalid_output")` | A clarifying question. Never a write [Arch §8]. |
| Refusal, truncation or blank content | Provider result (`finish_reason`, empty text) | Treated as an invalid output: retry once | A clarifying question |
| Bad API key, unknown model, bad request | `ProviderError(misconfigured)` | No retry. Alert `llm_misconfigured`. Every LLM turn then gets the clarifying reply. | The agent can't understand free text. The desk sees the alert. |
| Deadline nearly spent | `deadline.fits(1)` fails | `GatewayError("deadline")` | A clarifying question |
| Prices not configured | Recorder | `cost_inr` is null (Q1) | Metrics show `prices_configured: false` |
| Raw PII would reach the gateway | A type error: the gateway accepts only `MaskedText` | Caught at development time. The CI canary catches the rest (§6). | — |
| Lexicon file missing at start-up | Loader | Start-up fails with an error | Deploy fails visibly |

## 5. Dependencies

- `openai` (async client pointed at DeepSeek's OpenAI-compatible API), or `google-genai` for Gemini. Only the chosen one is needed at runtime. Also `pydantic`.
- Internal: `app.recorder` (cost, timeline, alerts), `app.domain.address.detect_spans`, `app.core`.
- Configuration: `LLM_PROVIDER` (new, planned: `deepseek` or `gemini`), `LLM_API_KEY`, `LLM_MODEL` (`deepseek-flash` by default), `PRICE_LLM_INPUT_PER_MTOK`, `PRICE_LLM_CACHED_INPUT_PER_MTOK` (new, planned), `PRICE_LLM_OUTPUT_PER_MTOK`. Each is added to `.env.example` when the code first reads it.

## 6. Test plan

**Unit**
- `detect_script`: Hinglish, Devanagari, Tamil, a mixed Tamil-English message (majority Tamil), only emoji (`NONE`).
- Script per language (SD-30): `ta` replies are in Tamil script, `hi` in Devanagari, `en` and `hinglish` in Latin script.
- `is_exact_stop`: "STOP", " stop. ", "Stop!!" are true; "stop calling me" and "don't stop" are false.
- `covers`: "Haan sahi hai" → Yes; "ஆம் சரி" → Yes; "yes but Friday" → no cover; "nahi chahiye" is not in `no`.
- Address flow: a message with a pincode → `AddressText`; "cancel kar do" → `Cancel`; with `state = CONFIRMING`, "haan" → `Yes`; the LLM is never called (the fake LLM fails the test if it is).
- Masker: the known phone in 5 formats; a different 10-digit mobile; the known line1 with different case and spacing; "mandir ke paas" → `[address]`; "मेरा नाम कव्या है" → the name masked after the marker; an 8-digit order number → `[number]`.
- `from_wire`: every consistency rule, each with a passing and a failing case.
- `derive_language`: all rows of §3.2.

**Gateway** (fake provider)
- Valid output on the first try; invalid then valid (2 calls, 2 cost records); blank content then valid (the DeepSeek case); invalid twice → `GatewayError`; `misconfigured` → no retry and an alert; a deadline with 0.5 s left → no call.

**PII canary** (CI, required to merge; HLD §5.1)
- Seed 50 fake contacts whose names, phones, addresses and pincodes are unique random strings. Run the 300 gold conversations and a paraphrase set through the eval hooks with a recording fake provider. Fail the build if any seeded value appears in a captured `system` or `user` payload, in any log line, or in any `timeline_event.details`.

**Provider contract** (manual or nightly, real API, small budget, for whichever provider is configured)
- One call per language returns JSON that `from_wire` accepts. The DeepSeek check also measures how often JSON mode returns something that fails the schema; above 2% [Prop] it is a reason to try Gemini.
- A second identical-prefix call reports cached tokens (`prompt_cache_hit_tokens > 0` on DeepSeek). The usage fields are recorded in `cost_record`.

**Accuracy** (G1 hook, out of scope here): the eval harness reports intent accuracy per language on the 300 gold samples.
