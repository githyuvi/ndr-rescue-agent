"""Keys, TMS response models and write bodies (LLD 02 sections 1.1 to 1.3).

Response models ignore unknown fields, because the TMS docs are thin and new fields must not break us.
Customer fields are left out of every repr.
"""

import datetime as dt
import json
import unicodedata
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.core.enums import ReasonCode, Slot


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
    preferred_language: Literal["en", "hi", "ta"] | None = None


class TmsAddress(_Response):
    line1: str = Field(repr=False)
    city: str
    pincode: str = Field(repr=False)
    landmark: str | None = Field(default=None, repr=False)


class TmsItem(_Response):
    sku: str
    name: str
    qty: int


class NdrItem(_Response):
    ndr_id: str
    awb: str
    brand: str
    reason_code: ReasonCode
    courier_remark: str | None = Field(default=None, repr=False)
    attempt_no: int
    attempted_at: dt.datetime
    payment_mode: str
    cod_amount: Decimal | None = None
    customer: TmsCustomer
    address: TmsAddress
    items: list[TmsItem]
    status: Literal["open", "closed"] | None = None  # sent only for a lookup by awb


class NdrPage(_Response):
    data: list[NdrItem]
    page: int
    per_page: int
    total: int
    next_page: int | None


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
