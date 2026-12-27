"""Keys, TMS response models and write bodies (LLD 02 sections 1.1 to 1.3).

Response models ignore unknown fields, because the TMS docs are thin and new fields must not break us.
Customer fields are left out of every repr.
"""

import dataclasses
import datetime as dt
import json
import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StringConstraints,
    ValidationError,
    field_validator,
)

from app.core.enums import Slot


@dataclass(frozen=True)
class KeyRef:
    kind: Literal["own", "eval"]
    label: str  # 'own:<tenant_ref>' or 'eval:<tenant_ref>': the limiter key, safe to log
    tenant_ref: str
    secret: SecretStr  # never logged, never stored in plain text

    def __repr__(self) -> str:
        return f"KeyRef({self.label})"


class _Response(BaseModel):
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


class TmsCustomer(_Response):
    name: str = Field(repr=False)
    phone: str = Field(repr=False)
    preferred_language: str | None = None  # any text (SD-58)

    @field_validator("preferred_language", mode="before")
    @classmethod
    def _text_or_none(cls, value: Any) -> Any:
        return value if isinstance(value, str) else None


class TmsAddress(_Response):
    line1: str = Field(repr=False)
    city: str
    pincode: str = Field(repr=False)
    landmark: str | None = Field(default=None, repr=False)


class TmsItem(_Response):
    sku: str
    name: str
    qty: int


# Ids are opaque, but they go into logs, paths and the timeline, so odd characters are refused.
NdrId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_\-:.]{1,64}\z")]
Awb = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_\-]{1,64}\z")]


class NdrItem(_Response):
    ndr_id: NdrId
    awb: Awb
    brand: str
    reason_code: str = Field(default="", repr=False)  # any text (SD-58): it could hold customer data
    courier_remark: str | None = Field(default=None, repr=False)
    attempt_no: int
    attempted_at: dt.datetime
    payment_mode: str
    cod_amount: Decimal | None = None
    customer: TmsCustomer
    address: TmsAddress
    items: list[TmsItem]
    status: Literal["open", "closed"] | None = None  # sent only for a lookup by awb

    @field_validator("reason_code", mode="before")
    @classmethod
    def _text_or_empty(cls, value: Any) -> Any:
        return value if isinstance(value, str) else ""

    @field_validator("payment_mode")
    @classmethod
    def _one_spelling_of_cod(cls, value: str) -> str:
        """Cash on delivery decides what may be offered, so "cod" and "Cod " are read as "COD"."""
        return "COD" if value.strip().upper() == "COD" else value


@dataclass(frozen=True)
class BadItem:
    """A feed record that cannot be used. It never hides the other records of its page."""

    ndr_id: str | None  # when that field was readable
    field: str  # path of the first bad field, such as "customer.phone"; never a value
    raw: Any = dataclasses.field(repr=False)  # as received


class NdrEnvelope(_Response):
    """A page of the feed. The records are read one by one, by :func:`read_item`."""

    data: list[Any] = Field(repr=False)
    page: int
    per_page: int
    total: int
    next_page: int | None


@dataclass(frozen=True)
class FeedPage:
    items: list[NdrItem | BadItem]  # in feed order
    page: int
    total: int
    next_page: int | None


_ID = re.compile(r"[A-Za-z0-9_\-:.]{1,64}")
_NOT_A_FIELD = re.compile(r"[^A-Za-z0-9_.]")


def _storable(value: Any) -> bool:
    """PostgreSQL text takes neither NUL nor half of a surrogate pair, and JSON can carry both."""
    if isinstance(value, str):
        return not any(c == "\x00" or "\ud800" <= c <= "\udfff" for c in value)
    if isinstance(value, dict):
        return all(_storable(v) for v in value.values())
    return all(map(_storable, value)) if isinstance(value, list) else True


def read_item(raw: Any) -> NdrItem | BadItem:
    try:
        item = NdrItem.model_validate(raw)
        if _storable(raw):
            return item
        path = "text"
    except ValidationError as exc:
        path = ".".join(str(part) for part in exc.errors()[0]["loc"]) or "record"
    ndr_id = raw.get("ndr_id") if isinstance(raw, dict) else None
    readable = isinstance(ndr_id, str) and _ID.fullmatch(ndr_id)
    return BadItem(ndr_id if readable else None, _NOT_A_FIELD.sub("_", path)[:64], raw)


class NextAttempt(_Response):
    date: dt.date
    slot: Slot


class ShipmentEvent(_Response):
    at: dt.datetime
    event: str
    detail: str | None = Field(default=None, repr=False)  # can hold an address


class ShipmentSnapshot(_Response):
    """What a write response carries: no brand, amount or timeline."""

    awb: str
    status: str
    payment_mode: str
    address: TmsAddress | None = None
    next_attempt: NextAttempt | None = None  # still set after an RTO: trust ``status``
    opted_out: bool


class Shipment(ShipmentSnapshot):
    """``GET /v1/shipments/{awb}``."""

    brand: str
    cod_amount: Decimal | None = None
    timeline: list[ShipmentEvent]


class PincodeInfo(_Response):
    pincode: str = Field(repr=False)
    valid: bool
    serviceable: bool


@dataclass(frozen=True)
class WriteResponse:
    shipment: ShipmentSnapshot | None  # None when a 2xx body could not be read
    replayed: bool  # header idempotent-replay: true
    http_status: int


class _Body(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)


class ReattemptBody(_Body):
    date: dt.date
    slot: Slot
    note: str


class AddressBody(_Body):
    line1: str = Field(repr=False)
    landmark: str = Field(repr=False)
    city: str
    pincode: str = Field(repr=False)


class PaymentModeBody(_Body):
    mode: Literal["prepaid"] = "prepaid"


class RtoBody(_Body):
    reason: str


class OptOutBody(_Body):
    pass


def _tidy(value: object) -> object:
    if isinstance(value, str):
        return " ".join(unicodedata.normalize("NFC", value).split())
    return value


def canonical_json(body: BaseModel) -> bytes:
    """The bytes sent as a write body, and the bytes to hash for its idempotency key (LLD 08 section 3.6).

    Strings are NFC-normalised, trimmed and have their inner whitespace collapsed. Keys are sorted.
    """
    values = {key: _tidy(value) for key, value in body.model_dump(mode="json").items()}
    return json.dumps(values, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
