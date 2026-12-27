"""The 4,000 NDRs of the simulated TMS: the 2,000 of the client's sample and 2,000 new ones.

The new ones are the events written in the cases, topped up from the pools in ``events/``. No
run changes them: the same ID always is the same event. Only its time moves (``times.py``).
"""

import json
import random
import re
from collections.abc import Iterable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from app.core.crypto import normalise_phone
from eval_harness.dataset import load_jsonl

EXISTING, NEW = 2_000, 2_000
POOLS = Path(__file__).parent / "events"
NEWEST = timedelta(minutes=10)  # the newest existing event failed this long before the start
READINGS = frozenset(
    ("CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED", "ADDRESS_ISSUE", "COD_NOT_READY")
    + ("CUSTOMER_REFUSED", "NOT_FIXABLE", "UNKNOWN")
)
PARKED = "PARKED"  # not a reading: the record is unusable and must not hold up the others (SD-65)

_LONG = {"code": "reason_code", "remark": "courier_remark"}
_DEFAULT = {
    "brand": "Plum",
    "courier_remark": None,
    "attempt_no": 1,
    "payment_mode": "COD",
    "cod_amount": 499,
    "customer": {"name": "Demo Customer", "phone": "9000000000", "preferred_language": None},
    "address": {"line1": "Flat 7, Demo Residency", "city": "Pune", "pincode": "411001"},
    "items": [{"sku": "SIM-1", "name": "Kurta", "qty": 1}],
}


@dataclass(frozen=True)
class Event:
    """``record`` is what the TMS sends, without its time. ``ago`` is how long before the start of the
    run, or of the chat, the delivery failed."""

    record: Mapping[str, Any] = field(repr=False)
    ago: timedelta
    family: str
    readings: frozenset[str]  # what the reason may be read as; more than one when people would differ

    @property
    def id(self) -> str:
        return self.record["ndr_id"]

    def at(self, start: datetime) -> dict[str, Any]:
        record = deepcopy(dict(self.record))
        stamp = (start - self.ago).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        return record | ({} if "attempted_at" in record else {"attempted_at": stamp})


def _merge(base: Mapping[str, Any], changes: Mapping[str, Any]) -> dict[str, Any]:
    """Nested objects are merged, and "-" removes a field."""
    merged = deepcopy(dict(base))
    for name, value in changes.items():
        if value == "-":
            merged.pop(name, None)
        elif isinstance(value, Mapping) and isinstance(merged.get(name), dict):
            merged[name] = _merge(merged[name], value)
        else:
            merged[name] = deepcopy(value)
    return merged


def new_event(
    ident: str,
    *changes: Mapping[str, Any],
    family: str,
    readings: Iterable[str],
    minutes_ago: float = 10,
) -> Event:
    """``changes`` use the names of the TMS, with ``code`` and ``remark`` for the two long ones, and are
    applied one after the other."""
    record = {"ndr_id": f"NDRSIM-{ident}", "awb": f"SIM-{ident}"} | _DEFAULT
    for change in changes:
        record = _merge(record, {_LONG.get(name, name): value for name, value in change.items()})
    readings = frozenset(readings)
    if unknown := readings - READINGS - {PARKED}:
        raise ValueError(f"{ident}: unknown readings {sorted(unknown)}")
    return Event(record, timedelta(minutes=minutes_ago), family, readings)


def existing_events(path: Path) -> list[Event]:
    """The client's sample keeps the gaps between its events: the newest one failed just now."""
    if not path.exists():
        raise SystemExit(f"error: {path} is missing. It is client data and not in the repository")
    rows = load_jsonl(path)
    times = [datetime.fromisoformat(row["attempted_at"]) for row in rows]
    newest = max(times)
    events = []
    for row, failed_at in zip(rows, times, strict=True):
        record = {name: value for name, value in row.items() if name != "attempted_at"}
        ago = NEWEST + (newest - failed_at)
        events.append(Event(record, ago, "existing", frozenset({row["reason_code"]})))
    return events


def pool_events(count: int, folder: Path = POOLS) -> list[Event]:
    """``count`` events from the pools, spread over the families in proportion to their weight."""
    files = [yaml.safe_load(path.read_text(encoding="utf-8")) for path in sorted(folder.glob("*.yaml"))]
    families = [family for file in files for family in file.get("families", ())]
    people = next(file["people"] for file in files if "people" in file)
    total = sum(f["weight"] for f in families)
    events: list[Event] = []
    for position, family in enumerate(families):
        done = sum(f["weight"] for f in families[:position])
        size = count * (done + family["weight"]) // total - count * done // total
        for number in range(size):
            ident = f"{family['id']}-{number:04d}"
            events.append(_from_pool(ident, family, people, number))
    return events


def _from_pool(ident: str, family: dict, people: dict, number: int) -> Event:
    rng = random.Random(ident)  # its own, so that a new family or a larger pool elsewhere changes nothing
    codes, remarks = family["codes"], family["remarks"]
    quantity = rng.choice((1, 1, 1, 2, 3))
    changes: dict[str, Any] = {
        # every code and every remark is used before a pair can repeat
        "code": codes[number % len(codes)],
        "remark": remarks[(number + number // len(codes)) % len(remarks)],
        "brand": rng.choice(people["brands"]),
        "attempt_no": rng.choice((1, 1, 2, 2, 3)),
        "cod_amount": rng.choice(people["amounts"]),
        "customer": {
            "name": rng.choice(people["names"]),
            "preferred_language": rng.choice((None, "en", "hi", "ta")),
        },
        "address": rng.choice(people["addresses"]),
        "items": [
            {"sku": f"SIM-{rng.randrange(10_000)}", "name": rng.choice(people["items"]), "qty": quantity}
        ],
    }
    variants = family.get("data") or [{}]
    readings = family["reading"]
    return new_event(
        ident,
        changes,
        variants[number % len(variants)],
        family=family["id"],
        readings=[readings] if isinstance(readings, str) else readings,
        minutes_ago=10 + rng.randrange(5 * 24 * 60),
    )


def _own_phone(event: Event, number: int) -> Event:
    """Two events with one phone number are one customer, so a usable number may not stay shared. Only its
    last five digits change, not the way it is written."""
    customer = event.record.get("customer")
    phone = customer.get("phone") if isinstance(customer, dict) else None
    if not isinstance(phone, str) or PARKED in event.readings or _usable(phone) is None:
        return event
    digits = iter(f"{number:05d}")
    places = [i for i, char in enumerate(phone) if char.isdigit()][-5:]
    written = "".join(next(digits) if i in places else char for i, char in enumerate(phone))
    return replace(event, record=dict(event.record) | {"customer": customer | {"phone": written}})


def _usable(phone: str) -> str | None:
    try:
        return normalise_phone(phone)
    except ValueError:
        return None


_ID = re.compile(r"NDRSAMPLE(\d{5})")


@dataclass(frozen=True)
class Catalogue:
    existing: tuple[Event, ...]
    new: tuple[Event, ...]

    @classmethod
    def build(cls, sample: Path, written: Iterable[Event]) -> "Catalogue":
        """``written`` are the events of the cases; the pools fill up the rest of the 2,000."""
        written = tuple(written)
        new = (*written, *pool_events(NEW - len(written)))
        catalogue = cls(tuple(existing_events(sample)), tuple(_own_phone(e, n) for n, e in enumerate(new, 1)))
        ids = [event.id for event in catalogue.all()]
        if len(ids) != EXISTING + NEW or len(set(ids)) != len(ids):
            raise ValueError(f"{len(ids)} events with {len(set(ids))} IDs, expected {EXISTING + NEW}")
        return catalogue

    def all(self) -> tuple[Event, ...]:
        return (*self.existing, *self.new)

    def sample(self, number: int) -> Event:
        """The existing event whose ID ends in this number."""
        event = self.existing[number - 1]
        if (match := _ID.fullmatch(event.id)) is None or int(match[1]) != number:
            raise ValueError(f"event {number} is not where it was: the sample file has changed")
        return event


def dump(events: Iterable[Event], start: datetime) -> str:
    return "".join(json.dumps(e.at(start), ensure_ascii=False) + "\n" for e in events)
