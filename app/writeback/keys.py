"""Canonical payload, hash and idempotency key (LLD 08 section 3.6, HLD section 4.10)."""

import hashlib
from collections.abc import Mapping
from typing import Any

from app.core.enums import Action
from app.domain.dates import REATTEMPT_NOTE, RTO_REASON
from app.tms.models import (
    AddressBody,
    OptOutBody,
    PaymentModeBody,
    ReattemptBody,
    RtoBody,
    canonical_json,
)

WriteBody = ReattemptBody | AddressBody | PaymentModeBody | RtoBody | OptOutBody

BODY_MODELS: dict[Action, type[WriteBody]] = {
    Action.REATTEMPT: ReattemptBody,
    Action.ADDRESS: AddressBody,
    Action.PAYMENT_MODE: PaymentModeBody,
    Action.RTO: RtoBody,
    Action.OPT_OUT: OptOutBody,
}


def canonicalise(action: Action, body: WriteBody | Mapping[str, Any] | None = None) -> WriteBody:
    """The body that is stored, hashed and sent: fixed note, fixed reason, tidy strings.

    ``body`` may be a plain mapping, so that code without TMS imports can describe a write.
    """
    model = BODY_MODELS[Action(action)]
    if body is None:
        body = {}
    if not isinstance(body, Mapping):
        if type(body) is not model:
            raise ValueError("the body does not fit the action")
        body = body.model_dump()
    values = dict(body)
    if model is ReattemptBody:
        values["note"] = REATTEMPT_NOTE  # any other text would change the key
    if model is AddressBody:
        values["pincode"] = "".join(c for c in str(values.get("pincode", "")) if c.isdigit())
    result = model.model_validate(values)
    if isinstance(result, RtoBody) and result.reason not in RTO_REASON.values():
        raise ValueError("an RTO reason must be one of RTO_REASON")
    return model.model_validate_json(canonical_json(result))


def payload_hash(body: WriteBody) -> str:
    return hashlib.sha256(canonical_json(body)).hexdigest()[:16]


def idempotency_key(conversation_id: str, action: Action, body: WriteBody) -> str:
    return f"ndr1:{conversation_id}:{Action(action).value}:{payload_hash(body)}"
