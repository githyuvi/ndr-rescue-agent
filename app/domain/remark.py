"""What the courier's remark says about the parcel itself (SD-74)."""

import re

_PARCEL = r"(?:parcel|package|packet|shipment|consignment|box|item|product|order|goods|saman|samaan|maal)"
_HARM = (
    r"(?:lost|missing|damaged?|broken|torn|crushed|leaking|wet|untraceable|not (?:found|traceable)"
    r"|gum|kho (?:gaya|gayi)|toot (?:gaya|gayi)|phat (?:gaya|gayi))"
)
_GONE = re.compile(
    "|".join(
        (
            r"\b(?:stolen|theft|pilfer(?:ed|age)|chori|(?:lost|damaged) in transit)\b",
            rf"\b{_PARCEL}\b[\w ]{{0,20}}?\b{_HARM}\b",
            rf"\b(?:lost|damaged|broken|missing) {_PARCEL}\b",
            r"^\W*(?:lost|damaged)\W*$",
            r"(?:पार्सल|सामान|डिब्बा)[^।.]{0,20}?(?:खो|गुम|टूट|फट|चोरी)",
            r"(?:பார்சல்|பொருள்)[^.]{0,20}?(?:தொலைந்|சேதம்|உடைந்|திருட)",
        )
    ),
    re.IGNORECASE,
)


def parcel_is_gone(remark: str | None) -> bool:
    """Lost, damaged or stolen: nothing the customer says can fix it, whatever the reason code is."""
    return bool(remark and _GONE.search(remark))


__all__ = ["parcel_is_gone"]
