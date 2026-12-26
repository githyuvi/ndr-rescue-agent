"""The flow table as data (LLD 05 §3.1) and the two choices made at first contact. Pure."""

from collections.abc import Sequence

from app.conversation.types import Draft, Question
from app.core.enums import Action, Flow, Language, Outcome, ReasonCode
from app.domain.brands import BrandConfig
from app.domain.reasons import read_language

FIRST_QUESTION: dict[Flow, Question] = {
    Flow.RESCHEDULE: Question.DAY,
    Flow.ADDRESS: Question.ADDRESS,
    Flow.PREPAID: Question.ACCEPTANCE,
    Flow.REFUSAL: Question.REASON,
    Flow.CANCEL: Question.CONFIRM,
    Flow.GENERAL: Question.ORDER,
}

OUTCOME: dict[Action, Outcome] = {
    Action.REATTEMPT: Outcome.RESCUED_REATTEMPT,
    Action.ADDRESS: Outcome.RESCUED_ADDRESS,
    Action.PAYMENT_MODE: Outcome.RESCUED_PREPAID,
    Action.RTO: Outcome.RTO,
}
RESCUED = (Outcome.RESCUED_REATTEMPT, Outcome.RESCUED_ADDRESS, Outcome.RESCUED_PREPAID)

# A declined or refused fix, by the name brands use (07 §3.4), and the flow that offers it.
FIX_FLOW: dict[str, Flow] = {"reattempt": Flow.RESCHEDULE, "address": Flow.ADDRESS, "prepaid": Flow.PREPAID}
OFFER: dict[str, str] = {
    "reattempt": "offer_reattempt",
    "address": "offer_address",
    "prepaid": "offer_prepaid",
}

_REFUSAL_HINTS = {"customer says not ordered": "not_ordered", "refused at door": "refused_at_door"}


def initial_flow(reason: ReasonCode | None, remark: str | None, brand: BrandConfig) -> tuple[Flow, Draft]:
    """The flow of the NDR reason, or the general one when the reason is unknown (SD-59).
    A brand that does not allow the reason's fix gets a re-attempt instead."""
    allowed = brand.allowed_actions
    hint = None
    match reason:
        case None:
            flow = Flow.GENERAL
        case ReasonCode.ADDRESS_ISSUE:
            flow = Flow.ADDRESS if "address" in allowed else Flow.RESCHEDULE
        case ReasonCode.COD_NOT_READY:
            flow = Flow.PREPAID if "prepaid" in allowed else Flow.RESCHEDULE
        case ReasonCode.CUSTOMER_REFUSED:
            flow = Flow.REFUSAL
            hint = _REFUSAL_HINTS.get((remark or "").strip().casefold())
        case _:
            flow = Flow.RESCHEDULE
    return flow, Draft(question=FIRST_QUESTION[flow], refusal_hint=hint)


_REASON_FLOW = {
    ReasonCode.ADDRESS_ISSUE: Flow.ADDRESS,
    ReasonCode.COD_NOT_READY: Flow.PREPAID,
    ReasonCode.CUSTOMER_REFUSED: Flow.REFUSAL,
}


def opener_key(flow: Flow, reason: ReasonCode | None) -> str:
    """The reason's own opener, or the plain reschedule one when the brand does not allow its fix."""
    if reason is None:
        return "opener.general"
    if flow is Flow.RESCHEDULE and reason in _REASON_FLOW:
        return "opener.reschedule"
    return f"opener.{reason.value}"


def opener_language(preferred: str | None, brand_languages: Sequence[Language]) -> Language:
    """SD-15, SD-25, SD-30, SD-58. ``preferred`` is the TMS value as sent: any text, or nothing."""
    wanted = read_language(preferred) or Language.EN
    return wanted if wanted in brand_languages else brand_languages[0]
