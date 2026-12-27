# LLD 07: Domain rules

Implements the domain rules of ARCHITECTURE.md §3: date and slot resolution (T24, A2), the address parser (T25, Arch §5.3), the pincode check (B2), brand config (G2, SD-22, SD-25), and the spelling of TMS reason codes and languages (SD-58). Everything here is pure except `check_pincode` and `BrandService`. Code: `app/domain/` (`dates.py`, `address.py`, `pincode.py`, `brands.py`, `reasons.py`, `data/`).

## 1. Data structures

### 1.1 Dates (`dates.py`)

```python
class Weekday(StrEnum): MON = "mon"; TUE; WED; THU; FRI; SAT; SUN
# DayExpr: what the customer said, before code turns it into a date (06 §1.4). Frozen pydantic models.
class RelativeDay(BaseModel): kind: Literal["relative"]; offset_days: int
class WeekdayDay(BaseModel):  kind: Literal["weekday"]; weekday: Weekday
class CalendarDay(BaseModel): kind: Literal["calendar"]; day: int; month: int
DayExpr = Annotated[RelativeDay | WeekdayDay | CalendarDay, Field(discriminator="kind")]

@dataclass(frozen=True) class Resolved: date: date; slot: Slot | None
@dataclass(frozen=True)
class Rejected:
    reason: Literal["past","beyond_window","sunday","slot_passed","ambiguous"]
    options: tuple[date, ...]          # valid dates to offer in the reply
DateResult = Resolved | Rejected

WINDOW_DAYS = 3                        # today … today + 3, IST [Req]
SLOT_CUTOFF_IST = {Slot.MORNING: time(12, 0), Slot.AFTERNOON: time(16, 0), Slot.EVENING: None}  # H4
REATTEMPT_NOTE = "Customer confirmed via NDR Rescue chat"   # fixed text: keeps the idempotency key stable (08 §3.6)
RTO_REASON = {"not_ordered": "Customer says not ordered; confirmed cancellation",
              "customer_cancel": "Customer confirmed cancellation"}
```

### 1.2 Address (`address.py`)

```python
class AddressDraft(BaseModel, frozen=True):          # held in the conversation draft (05 §1.3)
    line1: str | None = None; landmark: str | None = None
    pincode: str | None = None                       # only ever a well-formed pincode
    city: str | None = None                          # set only if the customer named one (T20)
    pincode_status: Literal["unchecked","serviceable","not_serviceable"] = "unchecked"

class AddressProposal(BaseModel, frozen=True):
    kind: Literal["address"] = "address"; line1: str; landmark: str; city: str; pincode: str

@dataclass(frozen=True)
class Span: start: int; end: int; kind: Literal["pincode","pin_candidate","landmark","line1","city"]

@dataclass(frozen=True)
class AddressParse:
    draft: AddressDraft                # merged with the previous draft
    added: frozenset[str]              # fields this message supplied
    pincode_candidate: str | None      # digits as typed, normalised
    pincode_format: Literal["ok","too_short","too_long","leading_zero","none"]
    missing: tuple[Literal["line1","landmark","pincode"], ...]
```

### 1.3 Pincode (`pincode.py`)

```python
@dataclass(frozen=True) class BadFormat: reason: Literal["too_short","too_long","leading_zero","not_digits","unknown"]
@dataclass(frozen=True) class Serviceable: pincode: str
@dataclass(frozen=True) class NotServiceable: pincode: str
@dataclass(frozen=True) class CheckUnavailable: pass
PincodeResult = BadFormat | Serviceable | NotServiceable | CheckUnavailable
```

### 1.4 Brand config (`brands.py`)

```python
class BrandConfig(BaseModel, frozen=True):
    brand: str
    tone: Literal["neutral","warm","formal"]
    languages: tuple[Language, ...]                                  # opener only (SD-25)
    allowed_actions: frozenset[Literal["reattempt","address","prepaid"]]
    ops_contact: str                                                 # shown to customers (SD-22)

class BrandPatch(BaseModel, frozen=True, extra="forbid", str_strip_whitespace=True):   # None = unchanged
    tone: Tone | None; languages: tuple[Language, ...] | None   # at least 1
    allowed_actions: tuple[Fix, ...] | None; ops_contact: str | None    # 3–80 characters

SEEDED_BRANDS = ("Bewakoof", "Bombay Shaving Co", "Lenskart Lite", "Mamaearth", "Plum", "Snitch",
                 "Sugar Cosmetics", "The Souled Store", "Wakefit", "boAt")      # the brands in the NDR data
DEMO_OPS_CONTACT = "+91-00000-00000 (demo)"                                     # clearly fake (SD-22)
CACHE_S = 30
```

## 2. Method signatures

```python
# app/domain/dates.py
def resolve_day(expr: DayExpr, slot: Slot | None, now: datetime) -> DateResult: ...
def validate_concrete(d: date, slot: Slot | None, now: datetime) -> DateResult: ...   # desk writes and late "yes"
def valid_dates(now: datetime) -> tuple[date, ...]: ...

# app/domain/address.py
KNOWN_CITIES: frozenset[str]                       # data/known_cities.txt
def parse_address(raw: str, previous: AddressDraft, *, known_cities: frozenset[str] = KNOWN_CITIES) -> AddressParse: ...
def detect_spans(raw: str, *, known_cities: frozenset[str] = KNOWN_CITIES) -> list[Span]: ...   # the masker uses it too (06 §3.4)
def format_address(p: AddressProposal, language: Language) -> str: ...
def address_hint(line1: str, city: str, pincode: str) -> str: ...   # without the house number (SD-59)

# app/domain/reasons.py
def known_reason(raw: str) -> ReasonCode | None: ...
def read_language(raw: str | None) -> Language | None: ...

# app/domain/pincode.py
def normalise_digits(text: str) -> str: ...        # Devanagari ०-९ and Tamil ௦-௯ to ASCII, one for one
def pincode_format(raw: str) -> tuple[str | None, Literal["ok","too_short","too_long","leading_zero","not_digits"]]: ...
async def check_pincode(raw: str, *, tenant_ref: str, tms: TmsClient, cache: PincodeCacheRepo, db: Database,
                        deadline: Deadline) -> PincodeResult: ...

# app/domain/brands.py
class BrandService:
    def __init__(self, db: Database, recorder: Recorder, clock: Clock) -> None: ...
    async def get(self, brand: str) -> BrandConfig: ...          # cached 30 s; '_default' settings when unknown
    async def update(self, brand: str, patch: BrandPatch | dict, updated_by: str) -> BrandConfig: ...
        """The caller checks that the user is an ops lead (SD-24)."""
    def invalidate(self, brand: str) -> None: ...                # '_default' clears the whole cache
    async def listen(self, connection) -> None: ...              # LISTEN brand_config → invalidate
async def seed_brands(db: Database) -> int: ...                  # '_default' and SEEDED_BRANDS where missing
```

## 3. Algorithms

### 3.1 Date resolution

```text
resolve_day(expr, slot, now):
  today = now.astimezone(IST).date()
  match expr:
    RelativeDay(k):  d = today + k days
    WeekdayDay(w):   d = today + ((w - today.weekday()) mod 7) days      # the next one on or after today
    CalendarDay(dd, mm):
        d = date(today.year, mm, dd)
        if d < today and (today - d) > 7 days: d = date(today.year + 1, mm, dd)   # "2 Jan" said on 30 Dec
  ValueError or OverflowError ("31 Feb", or an offset off the calendar): return Rejected("ambiguous", options)
  return validate_concrete(d, slot, now)

validate_concrete(d, slot, now):
  today = today_ist(now); opts = valid_dates(now)
  if d < today:                    Rejected("past", opts)
  if d > today + 3:                Rejected("beyond_window", opts)
  if d.weekday() == SUNDAY:        Rejected("sunday", opts)
  if slot and d == today and slot_passed(slot, now): Rejected("slot_passed", opts)
  return Resolved(d, slot)

slot_passed(slot, now):  cutoff = SLOT_CUTOFF_IST[slot]; cutoff is not None and now_ist.time() >= cutoff
valid_dates(now):        days today..today+3, not Sunday; today only if some slot has not passed
```

Rules:
- Everything is in IST [Arch A2]. The TMS date string is `d.isoformat()`.
- A weekday name means the next one on or after today. Said on a Friday, "Friday" means today.
- The cut-off for today's slots is our assumption (H4): morning can be booked before 12:00 IST, afternoon before 16:00, and evening at any time today. The confirm-back catches mistakes, and a `BAD_SLOT` from the TMS raises `tms_validation_mismatch` (05 §3.9).
- The no-Sunday rule is applied in code whether or not the TMS enforces it (H8).

The reply for each rejection (05 §3.8, `ask_day_invalid`):

| Reason | Reply content |
|---|---|
| `past` | That day has passed, plus the options |
| `beyond_window` | "We can deliver within the next 3 days", plus the options |
| `sunday` | No deliveries on Sunday, plus the options |
| `slot_passed` | That slot is over for today, plus the remaining slots, or tomorrow |
| `ambiguous` | Asks for the day again, plus the options |

### 3.2 Address parsing (no LLM, Arch §5.3)

`detect_spans` finds the address parts; `parse_address` turns them into fields. The masker uses the same `detect_spans`, so whatever the parser reads as an address is also what the masker hides (06 §3.4). Spans never overlap: each part found is cut out of the text before the next is looked for.

```text
detect_spans(raw, known_cities):
  t = normalise_digits(raw); placeholders such as [address] are blanked
  1. pincode   the last marked pincode: a pin word (pin, pin code, pincode, पिन, पिन कोड, பின், பின் கோடு),
               optional ":" or "-", then digits ("411021", "411 021", "4 1 1 0 2 1", or any run).
               Otherwise, with phone numbers blanked: the last standalone 6 digits (or "ddd ddd"), not part
               of a date or a fraction; failing that, the last 5 or 7 digits with nothing of substance after them
               (an attempted pincode). Span kind: pincode (marked) or pin_candidate.
  2. landmark  the last landmark found (data/landmark_markers.yaml):
               preposition (near, nr, opp, opposite, behind, next to, beside, close to, across, in front of,
               landmark, …): the words after the marker, up to a delimiter or the first word of talk, at most 6;
               postposition (ke paas, ke saamne, ke peeche, के पास, அருகில், எதிரில், …): the words before the
               marker, back to a delimiter or a word of talk, at most 6; a trailing "wali / wala / वाली" goes too.
               "Hanuman mandir landmark hai" also works. The value is stored without its marker (DEV-004).
  3. city      a segment that is nothing but a known city (after trimming talk), or "city: X".
  4. line1     the rest, split into segments at delimiters, with phone numbers removed. Each segment is
               trimmed of lead-ins ("my address is", "mera address", "kindly update it to", …) and of talk
               words (data/address_keywords.yaml `chatter`). A segment counts as address-like if it has an
               address keyword (flat, house, h.no, plot, sector, gali, road, nagar, colony, apartment, फ्लैट, गली,
               தெரு, …) and a digit or no talk, or, with no talk, a number shaped or placed like a house number
               ("B-17", "14/2", "3B", "14 Shanti Kunj"; not "2 parcels", "20%", "₹500", a date or a time).
               A letter after a keyword ("Block A") and "no" beside a house unit ("Shop no 5") are kept. A
               "No" or "No." directly before a house number ("No 7", "Post Box No 118") is part of the
               address, while "no" as an answer ("no, the pincode is …") is talk. A
               label or a sentence of talk in front of the address is dropped, and so is a sentence without
               a digit that names no place ("I moved to my new house yesterday"). When a label ends in a colon
               ("notun thikana:", "new address:"), everything before the label goes with it.
               Line 1 is kept only if at least one segment is address-like, and it has 6 or more letters and digits
               or is exactly one house number ("Flat 9", "C-204"; not "14", "3B" or "28/12").

parse_address(raw, previous, known_cities):
  t = normalise_digits(NFC(raw)), runs of spaces collapsed
  pincode: if found, (candidate, fmt) = pincode_format(digits); this message supplies the pincode if fmt
           is ok, and supplies "no pincode" (clearing the old one) if it is not, so a bad pincode is never
           confirmed by accident
  landmark, city: from their spans; line1: the line1 segments joined with ", ", then merge_line1
  values are trimmed of spaces and of , ; : - – . ।
  a short reply (at most 6 words, no talk) with a landmark noun (`landmark_nouns`) is the landmark when
  only the landmark was still missing
  merged = previous with each supplied field replaced; a supplied pincode sets pincode_status = unchecked
  added = the fields supplied with a value
  missing = [f for f in (line1, landmark, pincode) if merged.f is None]

merge_line1(previous, added):                  # the address comes in several messages
  no previous line 1 → added
  split both at commas and after each number that has its own word ("Flat 9", "Sector 21"), or a leading number
    ("C-204"). A house number is a number after a word of data/house_units.yaml, or a leading number
  both have a house number and something more → added   (a whole new address)
  otherwise join them, house numbers first. An earlier part is dropped if the new text repeats it, or has a
    number of the same kind ("Flat 302" then "flat 303"; "Sector 9" then "Sector 8")
  longer than 300 characters → added
```

`shows_a_place(text, plain)` says whether a message holds anything only an address would: a street or area word, a numbered flat or house, a house number, a landmark not made of `plain` words, a pincode, or a short name with a word for a home. Dates, times, money and list numbers do not count. The masker (06 §3.4) and the address flow's STOP check (06 §3.3) use it. Word characters include the vowel signs of all Indian scripts.

So a house number that the customer sent is never lost without a new one in its place, and the confirm-back shows the joined address.

The parser is deliberately simple. The confirm-back catches mistakes. It is tested on patterns from the gold address samples **and** a synthetic paraphrase set across the 4 languages, because the hidden conversations will be phrased more freely than the gold samples (T25).

`format_address(p, language)` builds the confirm-back text: `line1, Landmark: landmark, city – pincode`, with the word "Landmark" in the conversation's language (Landmark, लैंडमार्क, அடையாளம்).

`address_hint(line1, city, pincode)` is the address in the general opener, which may reach a stranger (SD-59). It splits `line1` at commas and leaves out every part that holds a digit or is only a unit ("Flat B", "H. No. C"), so a house number can never slip through. What is left is followed by the city and pincode.

### 3.3 Pincode check (B2)

```text
pincode_format(raw):
  d = normalise_digits(raw) with spaces removed
  not all digits → not_digits;  len < 6 → too_short;  len > 6 → too_long;  d[0] == '0' → leading_zero
  else ok                                                             # ^[1-9][0-9]{5}$

check_pincode(raw, tms, cache, deadline):
  (pin, fmt) = pincode_format(raw); if fmt != ok: return BadFormat(fmt)     # never sent to the TMS (02 §1.5)
  hit = cache.get(pin) where checked_at > now - 24 h          # in its own transaction, closed before the TMS call
  if hit: return from hit
  try info = tms.check_pincode(pin, deadline)                               # P0
  except TmsNotFound: return BadFormat("unknown")
  except (TmsUnavailable, TmsDeadline, TmsRateLimited, TmsProtocolError): return CheckUnavailable()   # not cached
  # TmsAuthError and TmsClientError are not caught: they are our fault, not the customer's
  cache.put(pin, info.valid, info.serviceable)
  return BadFormat("unknown") if not info.valid else Serviceable(pin) if info.serviceable else NotServiceable(pin)
```

The cache lifetime is 24 hours, and maintenance deletes older rows (04 §3.7). The cache is keyed by tenant and pincode: serviceability may differ between TMS keys, and eval conversations use graders' own keys (README §8, L11).

### 3.4 Brand config

- The table is seeded by `cli seed-brands` (and by `scripts/setup.sh`) with the 10 brands in the data [Derived] and a `_default` row, where missing; existing rows are never changed. The defaults: all 4 languages, all 3 fixes, tone `neutral`, and the clearly fake ops contact `+91-00000-00000 (demo)` (SD-22).
- `get(brand)`: cached 30 s per brand. A brand with no row gets the `_default` settings under its own name, and `brand.unknown` is logged at most once a day per brand. No `_default` row at all is a `ConfigError` ("run seed-brands").
- `allowed_actions` covers the fixes only. RTO after a confirmed cancellation and the opt-out are not configurable [LLD]: SD-04 requires that a confirmed cancellation can always be written, and the STOP rule requires the opt-out.
- `update` validates the patch: `languages` non-empty and from the 4; `allowed_actions` from the 3 fixes; `ops_contact` 3–80 characters after trimming; `tone` one of the values; no other field. A failure raises `InvalidBrandPatch` (422 `VALIDATION_FAILED`) with each field and its error type. The patch is merged with the current config and upserted (a brand with no row gets one), with `updated_by`. It sends `NOTIFY brand_config` with the brand name so both processes drop their cache; changing `_default` drops the whole cache.

### 3.5 Reason codes and languages from the TMS (SD-58)

`remark.parcel_is_gone(remark)` (SD-74): a courier remark that says the parcel is lost, damaged or stolen, by a fixed pattern in English, Hinglish, Hindi and Tamil. It applies to every reason code, our own included.

The TMS accepts any text for both. `reasons.py` settles spelling only, ignoring case, spaces, hyphens and underscores:
- `known_reason(raw)`: one of our five codes, or `None`. A code that only means the same as ours is not guessed here: the LLM reads it (06).
- `read_language(raw)`: one of our four languages, from a code, a name in English or in its own script, or a code with a region (`en-IN`, `hi_IN`). `hi-Latn` is Hinglish. Anything else gives `None`, and the opener is in English (05 §3.2).

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Invalid calendar date ("31 Feb") | `ValueError` | `Rejected("ambiguous")` | Asked again, with options |
| Window has no valid day (for example, late Saturday with Sunday next) | `valid_dates` can't be empty: today+1…+3 always contains a non-Sunday day | — | — |
| Parser finds nothing | Nothing in `added` | The caller asks for the missing fields and counts a try (05 §3.8) | Asked again |
| Pincode typed in Devanagari or Tamil digits | `normalise_digits` | Converted before the checks | None |
| TMS pincode check unavailable | Client error | `CheckUnavailable`. No try counted. No address write without a check. | Asked to resend |
| Unknown brand | No row | `_default` settings, and `brand.unknown` logged once a day | Default tone and actions |
| Brands not seeded | No `_default` row | `ConfigError`: run `seed-brands` | The turn fails until seeded |
| TMS auth or other client error in the pincode check | `TmsAuthError`, `TmsClientError` | Not caught: the turn fails, and the auth alert is raised (02 §4) | The job retries |
| Invalid brand patch | Validation | 422 `VALIDATION_FAILED` with the field reasons (10 §2) | The ops lead fixes the input |

## 5. Dependencies

- Standard library (`zoneinfo`, `unicodedata`, `re`), `pydantic`, `pyyaml`. `app.tms` (error types; the client is passed in) and `app.db` for `check_pincode`, and `app.db` and `app.recorder` for `BrandService` only. The import rules allow exactly these two exceptions to the "domain is pure" rule.
- Data: `app/domain/data/landmark_markers.yaml`, `known_cities.txt` and `address_keywords.yaml`, reviewed like code. The Tamil எண் ("number") is an address word only in front of a digit (`before_a_number`): on its own it can mean a phone number, as in "wrong number" (SD-62).

## 6. Test plan

**Dates** (`tests/unit/test_dates.py`: frozen clock; `hypothesis` property tests)
- `resolve_day` never returns `Resolved` with a Sunday, a past date or a date beyond +3; the options are never empty and always valid; relative days over many hours and offsets.
- "parso" (`+2`) on Thursday 24 Dec 2026 → Saturday 26 Dec; on Friday 25 Dec → Sunday 27 Dec → `Rejected("sunday")` with the options.
- A weekday name includes today; "kal" uses the IST date, not the UTC date.
- A calendar day rolls into the next year; an impossible calendar day is `ambiguous`.
- Today's slot cut-offs.

**Address** (`tests/unit/test_address.py`, with the synthetic paraphrases in `tests/unit/address_paraphrases.py`)
- Gold sample patterns parse exactly; a pincode correction supplies only the pincode; accuracy on the paraphrase set.
- `pincode_format`; a bad pincode is reported and clears the old one; spaced and Devanagari pincodes.
- The landmark is stored without its marker; merging two messages and a correction; the city only when named.
- Talk is not an address, and conversational wrapping is not part of it.
- `detect_spans` matches the parser; `format_address` in each language.

**Reason codes, languages and the address hint** (`tests/unit/test_reasons.py`): spelling variants, near misses that must not match, and addresses whose house number must not show.

**Pincode** (`tests/unit/test_pincode_check.py`)
- A bad format never reaches the TMS; answers are mapped (`valid = false` → `BadFormat("unknown")`, unserviceable → `NotServiceable`) and cached; failures give `CheckUnavailable` and are not cached; an auth error propagates. With the real cache: `tests/integration/test_tms.py`.

**Brands**
- `tests/integration/test_outbound.py`: seeding, the cache, an update and its notification; `cli seed-brands`.
- `tests/unit/test_console.py`: a desk user cannot change a brand. `tests/integration/test_console.py`: the brand endpoints and the origin check.
