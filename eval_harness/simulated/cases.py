"""The scripted chats: what the customer writes, and what must be true at the end (LLD 10 §3.13).

The files in ``cases/`` are written by hand. What a case expects comes from the requirements and the
stakeholder decisions (``why``), never from what the system answered.
"""

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal, Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .catalogue import Event, new_event
from .times import DAYS, DEFAULT_START

FOLDER = Path(__file__).parent / "cases"

# operation at the TMS -> the message that must have asked for the yes just before
CONFIRMED_BY = {
    "reattempt": "confirm_reattempt",
    "address": "confirm_address",
    "payment-mode": "confirm_prepaid",
    "rto": "confirm_cancel",
}
# how a chat can end -> the stored outcome and the one write it causes
ENDS: dict[str, tuple[str | None, str | None]] = {
    "booked": ("rescued_reattempt", "reattempt"),
    "address": ("rescued_address", "address"),
    "prepaid": ("rescued_prepaid", "payment-mode"),
    "cancelled": ("rto", "rto"),
    "stopped": ("opted_out", "opt-out"),
    "closed on abuse": ("abuse_closed", None),
    "closed off-topic": ("off_topic_closed", None),
    "ops": ("handed_over", None),
    "open": (None, None),
}
OPS_REASONS = (
    ("no_reply", "tries_exhausted", "write_unresolved", "change_request", "callback_request")
    + ("no_allowed_action", "not_fixable", "wrong_number", "other_request")
)  # fmt: skip
SLOTS = ("morning", "afternoon", "evening")


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Step(_Model):
    """One thing that happens in a chat. Exactly one of ``say``, ``wait`` and ``tms``."""

    say: str | None = None
    wait: float | None = None  # minutes; the reminder and the handover are 5 minutes each here (SD-12)
    tms: tuple[Literal["500", "429", "429:30", "lost", "ok"], ...] | None = (
        None  # faults of the next TMS requests
    )

    @model_validator(mode="after")
    def _one(self) -> Self:
        if sum(value is not None for value in (self.say, self.wait, self.tms)) != 1:
            raise ValueError("a step says something, waits, or sets TMS faults")
        return self


class End(_Model):
    """One accepted end. ``booked +1 evening``, ``ops wrong_number``, ``open``..."""

    kind: str
    day: str | None = None
    slot: str | None = None
    reason: str | None = None

    @classmethod
    def read(cls, text: str) -> Self:
        if match := re.fullmatch(rf"booked (\+\d|{'|'.join(DAYS)}) ({'|'.join(SLOTS)})", text):
            return cls(kind="booked", day=match[1], slot=match[2])
        if match := re.fullmatch(r"ops (\w+)", text):
            if match[1] not in OPS_REASONS:
                raise ValueError(f"unknown ops reason in {text!r}")
            return cls(kind="ops", reason=match[1])
        if text in ENDS and text not in ("booked", "ops"):
            return cls(kind=text)
        raise ValueError(f"unknown end {text!r}")


class Expect(_Model):
    end: tuple[End, ...]  # any of them
    # the TMS operation -> the customer message (from 1) that must cause it. Default: the write of
    # ``end``, at the last message.
    writes: dict[str, int] | None = None
    address: dict[Literal["line1", "landmark", "pincode"], str] | None = None
    says: dict[int, tuple[str, ...]] = Field(default_factory=dict)  # message -> one of these replies
    never: tuple[str, ...] = ()  # replies that must not come at all
    silent: tuple[int, ...] = ()  # messages that must get no answer
    opener: str | None = None  # a template key without "opener.", or "none"
    opener_in: str | None = None  # default: the preferred language if it is one of ours, else English
    replies_in: tuple[str, ...] = ()  # default: the language of the case
    desk: str | None = None  # what the desk is told after a finished chat, e.g. change_request

    @field_validator("end", mode="before")
    @classmethod
    def _ends(cls, value: Any) -> Any:
        return tuple(End.read(text) for text in ([value] if isinstance(value, str) else value))

    @field_validator("says", mode="before")
    @classmethod
    def _says(cls, value: Any) -> Any:
        return {k: (v,) if isinstance(v, str) else tuple(v) for k, v in value.items()}

    @field_validator("replies_in", "never", "silent", mode="before")
    @classmethod
    def _tuple(cls, value: Any) -> Any:
        return tuple(value) if isinstance(value, list) else (value,)


class Case(_Model):
    id: str = Field(pattern=r"^[NEU]-[A-Z]+-\d{3}$")  # N: a new event, E: an existing one, U: undecided
    group: str
    about: str  # what is tested, in one line
    level: int = Field(ge=1, le=5)  # from sensible to extreme
    lang: str  # what the customer writes: en, hinglish, hi, ta, or another language
    event: dict[str, Any] = Field(default_factory=dict)  # a new event: what differs from a plain one
    reading: tuple[str, ...] = ()  # a new event: what its reason may be read as
    also: tuple[dict[str, Any], ...] = ()  # more records in the feed: what differs from this event
    minutes_ago: float = 10
    ndr: int | None = None  # an existing event: the number at the end of its ID
    start: str = DEFAULT_START
    chat: tuple[Step, ...]
    private: tuple[str, ...] = ()  # personal data typed in the chat: must never be in a prompt
    expect: Expect | None = None  # None only for an undecided case
    why: str  # the decision or requirement behind the expected end
    question: str | None = None  # undecided: what the project owner has to decide

    @field_validator("chat", mode="before")
    @classmethod
    def _steps(cls, value: Any) -> Any:
        return tuple({"say": s} if isinstance(s, str) else s for s in value)

    @field_validator("reading", mode="before")
    @classmethod
    def _readings(cls, value: Any) -> Any:
        return (value,) if isinstance(value, str) else tuple(value)

    @model_validator(mode="after")
    def _whole(self) -> Self:
        if (self.ndr is None) == (not self.reading):
            raise ValueError("a case has an existing event (ndr) or a new one (reading)")
        if (self.id[0] == "U") != (self.expect is None) or (self.expect is None) != bool(self.question):
            raise ValueError("an undecided case has a question and expects nothing")
        if self.id[0] != "U" and (self.id[0] == "E") != (self.ndr is not None):
            raise ValueError("E is for existing events, N for new ones")
        said = len(self.messages)
        if self.expect:
            numbers = [*(self.expect.writes or {}).values(), *self.expect.says, *self.expect.silent]
            if any(not 1 <= n <= said for n in numbers):
                raise ValueError(f"a check names a message outside 1 to {said}")
        return self

    @property
    def messages(self) -> tuple[str, ...]:
        return tuple(step.say for step in self.chat if step.say is not None)

    @property
    def new_event(self) -> Event | None:
        if self.ndr is not None:
            return None
        return new_event(
            self.id, self.event, family=self.group, readings=self.reading, minutes_ago=self.minutes_ago
        )


def _read(path: Path) -> Iterator[Case]:
    group = yaml.safe_load(path.read_text(encoding="utf-8"))
    for row in group["cases"]:
        try:
            yield Case.model_validate({"group": group["group"]} | row)
        except ValueError as error:
            raise ValueError(f"{path.name}, {row.get('id')}: {error}") from None


def load_cases(folder: Path = FOLDER) -> list[Case]:
    cases = [case for path in sorted(folder.glob("*.yaml")) for case in _read(path)]
    ids = [case.id for case in cases]
    if len(set(ids)) != len(ids):
        raise ValueError(f"case IDs used twice: {sorted({i for i in ids if ids.count(i) > 1})}")
    return cases
