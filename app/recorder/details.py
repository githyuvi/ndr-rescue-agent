"""MaskedDetails: what may go on the timeline (I6, LLD 01 sections 1.9 and 3.3).

A value is a number, a boolean, a short code (an id, enum or error code) or MaskedText.
Free text is refused.
"""

import logging
from collections.abc import Mapping
from typing import Annotated, Any, ClassVar

from pydantic import ConfigDict, InstanceOf, StringConstraints, TypeAdapter, ValidationError

from app.core.errors import AppError
from app.understanding.masker import MaskedText

log = logging.getLogger(__name__)

Code = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_\-:.]{1,64}$")]
DetailValue = int | float | bool | None | Code | InstanceOf[MaskedText] | list[Code]
MaskedDetails = dict[str, DetailValue]

_ADAPTER: TypeAdapter[MaskedDetails] = TypeAdapter(
    dict[Code, DetailValue], config=ConfigDict(strict=True, hide_input_in_errors=True)
)


class UnmaskedDetail(AppError):
    code: ClassVar[str] = "UNMASKED_DETAIL"


def check_details(details: Mapping[str, Any] | None) -> dict[str, Any]:
    """The details as plain JSON values. Raises UnmaskedDetail; only the key is logged."""
    if not details:
        return {}
    try:
        checked = _ADAPTER.validate_python(dict(details))
    except ValidationError as exc:
        key = str(exc.errors()[0]["loc"][0]) if exc.errors()[0]["loc"] else "?"
        if not (key.isidentifier() and len(key) <= 64):
            key = "?"  # a bad key could itself be the data
        log.error("recorder.unmasked_detail", extra={"code": key})
        raise UnmaskedDetail("unmasked timeline detail", key=key) from None
    return {k: str(v) if isinstance(v, MaskedText) else v for k, v in checked.items()}
