# LLD 07: Domain rules

Implements HLD §4.9 `DomainRules`: date and slot resolution (Req §9, Arch A2), the address parser (Arch §5.3), the pincode check (B2) and brand config (G2, SD-22, SD-25). Everything here is pure except `check_pincode` and `BrandService`.

## 1. Data structures

### 1.1 Dates

```python
@dataclass(frozen=True) class Resolved: date: date; slot: Slot | None
@dataclass(frozen=True)
class Rejected:
    reason: Literal["past","beyond_window","sunday","slot_passed","ambiguous"]
    options: tuple[date, ...]          # valid dates to offer in the reply
DateResult = Resolved | Rejected

WINDOW_DAYS = 3                        # today … today + 3, IST [Req]
SLOT_CUTOFF_IST = {Slot.MORNING: time(12, 0), Slot.AFTERNOON: time(16, 0), Slot.EVENING: None}  # [Asm, H4+]
REATTEMPT_NOTE = "Customer confirmed via NDR Rescue chat"   # fixed text: keeps the idempotency key stable (HLD §4.10)
RTO_REASON = {"not_ordered": "Customer says not ordered; confirmed cancellation",
              "customer_cancel": "Customer confirmed cancellation",
              "customer_opted_out": "Customer sent STOP after a fix (SD-08, SD-21)"}
```

### 1.2 Address

```python
@dataclass(frozen=True)
class Span: start: int; end: int; kind: Literal["pincode","pin_candidate","landmark","line1","city"]

@dataclass(frozen=True)
class AddressParse:
    draft: AddressDraft                # merged with the previous draft (05 §1.3)
    added: frozenset[str]              # fields this message supplied
    pincode_candidate: str | None      # digits as typed, normalised
    pincode_format: Literal["ok","too_short","too_long","leading_zero","none"]
    missing: tuple[Literal["line1","landmark","pincode"], ...]
```

### 1.3 Pincode

```python
@dataclass(frozen=True) class BadFormat: reason: Literal["too_short","too_long","leading_zero","not_digits","unknown"]
@dataclass(frozen=True) class Serviceable: pincode: str
@dataclass(frozen=True) class NotServiceable: pincode: str
@dataclass(frozen=True) class CheckUnavailable: pass
PincodeResult = BadFormat | Serviceable | NotServiceable | CheckUnavailable
```

### 1.4 Brand config

```python
class BrandConfig(BaseModel, frozen=True):
    brand: str
    tone: Literal["neutral","warm","formal"]
    languages: tuple[Language, ...]                                  # opener only (SD-25)
    allowed_actions: frozenset[Literal["reattempt","address","prepaid"]]
    ops_contact: str                                                 # shown to customers (SD-22)
```

## 2. Method signatures

```python
# app/domain/dates.py
def resolve_day(expr: DayExpr, slot: Slot | None, now: datetime) -> DateResult: ...
def validate_concrete(d: date, slot: Slot | None, now: datetime) -> DateResult: ...   # desk writes and late "yes"
def valid_dates(now: datetime) -> tuple[date, ...]: ...

# app/domain/address.py
def normalise_digits(text: str) -> str: ...
def parse_address(raw: str, previous: AddressDraft, *, known_cities: frozenset[str]) -> AddressParse: ...
def detect_spans(raw: str) -> list[Span]: ...      # used by the masker too (06 §3.4)
def format_address(p: AddressProposal, language: Language) -> str: ...

# app/domain/pincode.py
def pincode_format(raw: str) -> tuple[str | None, Literal["ok","too_short","too_long","leading_zero","not_digits"]]: ...
async def check_pincode(raw: str, *, tms: TmsClient, cache: PincodeCacheRepo, db, deadline: Deadline) -> PincodeResult: ...

# app/domain/brands.py
class BrandService:
    async def get(self, brand: str) -> BrandConfig: ...          # cached 30 s; '_default' when unknown
    async def update(self, brand: str, patch: BrandPatch, user: OpsUser) -> BrandConfig: ...   # ops lead only (SD-24)
    def invalidate(self, brand: str) -> None: ...                # on NOTIFY brand_config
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
        try d = date(today.year, mm, dd) except ValueError: return Rejected("ambiguous", options)
        if d < today and (today - d) > 7 days: d = date(today.year + 1, mm, dd)   # "2 Jan" said on 30 Dec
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
- A weekday name means the next one on or after today (HLD §4.9). Said on a Friday, "Friday" means today.
- The cut-off for today's slots is an assumption that extends H4. Morning can be booked before 12:00 IST, afternoon before 16:00, and evening at any time today. The confirm-back catches mistakes, and a `BAD_SLOT` from the TMS raises `tms_validation_mismatch`, which would show the assumption is wrong.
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

```text
parse_address(raw, previous, known_cities):
  t = normalise_digits(NFC(raw))            # Devanagari ०-९ and Tamil ௦-௯ to ASCII; collapse spaces
  spans = detect_spans(t)
  # 1. pincode
  marked = r"(?:pin\s*code|pincode|pin|पिन(?:कोड)?|பின்(?:கோடு)?)\s*[:\-]?\s*([\d\s]{4,9})"
  if marked matches: cand = digits only of group 1
  else: cand = the last standalone run of 6 digits; if none, the last run of 5 or 7 digits
        at the end of the text (an attempted pincode)
  fmt = pincode_format(cand) if cand else "none"
  # 2. landmark: the marker table
  for each marker in LANDMARK_MARKERS (longest first):
     preposition (near, opp, opposite, behind, next to, beside, in front of, landmark[:]):
         landmark = marker + following text up to , . ; newline, a pin marker, or the end
     postposition (ke paas, ke saamne, ke peeche, ke bagal, के पास, के सामने, के पीछे, அருகில், எதிரில், பின்புறம்):
         landmark = the text before the marker back to the previous delimiter + the marker
  # 3. city: only if an explicit "city:" label is used, or a whole token sequence matches a city in
  #    known_cities (cities seen in the NDR data)
  # 4. line1: the rest after removing the pincode, landmark and city spans and filler phrases
  #    ("my address is", "mera address", "address:", "hai", "is", "pincode"), trimmed of punctuation.
  #    Accepted only if it has 6 or more letters and digits and contains a digit, or a keyword
  #    (flat, house, h.no, plot, sector, gali, street, road, nagar, colony, लेन, தெரு …).
  merged = previous with each field replaced only if this message supplied it
  if this message supplied a pincode, pincode_status = "unchecked"
  missing = [f for f in (line1, landmark, pincode) if merged.f is None]
```

The parser is deliberately simple. The confirm-back catches mistakes. It is tested on the 55 gold address samples **and** a paraphrase set, because the hidden conversations will be phrased more freely than the gold samples (Arch §5.3).

`format_address` builds the confirm-back text in the conversation's language: `line1, landmark, city – pincode`, with the field labels translated.

### 3.3 Pincode check (B2)

```text
pincode_format(raw):
  d = normalise_digits(raw) with spaces removed
  not all digits → not_digits;  len < 6 → too_short;  len > 6 → too_long;  d[0] == '0' → leading_zero
  else ok                                                             # ^[1-9][0-9]{5}$

check_pincode(raw, tms, cache, deadline):
  (pin, fmt) = pincode_format(raw); if fmt != ok: return BadFormat(fmt)     # never sent to the TMS (HLD §4.7)
  hit = cache.get(pin) where checked_at > now - 24 h [Prop; Arch §6 left the lifetime TBD]
  if hit: return from hit
  try info = tms.check_pincode(pin, deadline)                               # P0
  except TmsNotFound: return BadFormat("unknown")
  except (TmsUnavailable, TmsDeadline, TmsRateLimited): return CheckUnavailable()
  cache.put(pin, info.valid, info.serviceable)
  return BadFormat("unknown") if not info.valid else Serviceable(pin) if info.serviceable else NotServiceable(pin)
```

The cache is shared by every key, on the assumption that serviceability is the same for every tenant [Asm].

### 3.4 Brand config

- The table is seeded by `cli seed-brands` with the 10 brands in the data [Derived] and a `_default` row. All 4 languages, all 3 fixes, tone `neutral`, and an ops contact that is clearly fake, such as `+91-00000-00000 (demo)` (SD-22).
- `allowed_actions` covers the fixes only. RTO after a confirmed cancellation and the opt-out are not configurable [LLD]: SD-04 requires that a confirmed cancellation can always be written, and the STOP rule requires the opt-out.
- `update` validates the patch: `languages` must be non-empty and a subset of the 4; `allowed_actions` a subset of the 3 fixes; `ops_contact` 3–80 characters; `tone` one of the values. It sends `NOTIFY brand_config` so both processes drop their cache.

## 4. Error handling

| Error case | Detection | Handling | User impact |
|---|---|---|---|
| Invalid calendar date ("31 Feb") | `ValueError` | `Rejected("ambiguous")` | Asked again, with options |
| Window has no valid day (for example, late Saturday with Sunday next) | `valid_dates` can't be empty: today+1…+3 always contains a non-Sunday day | — | — |
| Parser finds nothing | Nothing in `added` | The caller asks for the missing fields and counts a try (05 §3.8) | Asked again |
| Pincode typed in Devanagari or Tamil digits | `normalise_digits` | Converted before the checks | None |
| TMS pincode check unavailable | Client error | `CheckUnavailable`. No try counted. No address write without a check. | Asked to resend |
| Unknown brand | No row | `_default` config, and the brand name is logged once a day | Default tone and actions |
| Invalid brand patch | Validation | 422 `VALIDATION_FAILED` with the field reasons (10 §2) | The ops lead fixes the input |

## 5. Dependencies

- Standard library (`zoneinfo`, `unicodedata`, `re`). `app.tms` and `app.db` for `check_pincode` and `BrandService` only.
- Data: `app/domain/data/landmark_markers.yaml`, `known_cities.txt` and `address_keywords.yaml`, reviewed like code.

## 6. Test plan

**Dates** (frozen clock; property tests with `hypothesis` over every hour of a 3-week span that crosses the year end)
- `resolve_day` never returns `Resolved` with a Sunday, a past date or a date beyond +3.
- "parso" (`+2`) on Thursday 24 Dec 2026 → Saturday 26 Dec; on Friday 25 Dec at 10:00 → Sunday 27 Dec → `Rejected("sunday")` with the options [Fri 25, Sat 26, Mon 28].
- "Friday" said on a Friday at 10:00 → today; "kal" at 23:30 IST → tomorrow, even though UTC is still the same day.
- "2 Jan" on 30 Dec → 2027-01-02 (inside the window); "20 Dec" on 24 Dec → `past`.
- Today morning at 12:05 IST → `slot_passed`; today evening at 22:00 → resolved.

**Address** (the 55 gold samples plus at least 100 paraphrases across the 4 languages)
- Every gold sample gives the gold `line1`, `landmark` and `pincode` after normalisation; target 100% on gold and ≥ 90% on the paraphrases [Prop].
- "pincode 41102" → `too_short`; "411 021" → `411021`; "४११०२१" → `411021`; "mandir ke paas" → landmark "mandir ke paas"; "near City Mall" → landmark "near City Mall".
- Merging: the first message gives line1 and landmark, the second only the pincode → complete; a correction replaces only the field it supplies.
- `detect_spans` finds the same spans as `parse_address` (they share code).

**Pincode**
- A bad format never calls the TMS (the fake TMS fails the test if it is called); a cache hit doesn't call it; TMS `valid = false` → `BadFormat("unknown")`; unserviceable → `NotServiceable`; a TMS 5xx after retries → `CheckUnavailable`.

**Brands**
- An unknown brand gets `_default`; an update by a desk user is refused at the API (10); an update clears the cache in the other process within 1 s.
