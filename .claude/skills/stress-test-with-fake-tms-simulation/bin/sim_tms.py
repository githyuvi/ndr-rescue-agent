"""The fake TMS of a stress run: local HTTP, one tenant (our key), sandbox faults, live controls.

    .venv/bin/python <this file> --run <run dir> [--port 8099] [--error-rate 0.05] [--lost-rate 0.02]

It starts with the 2,000 existing NDRs only (``local/ndr_events.jsonl``, fresh times), all open.
The sandbox API (``/v1/...``) is ``tests/integration/fake_tms.py`` unchanged: 30 requests per minute
per key, random 500s, lost write responses, idempotency replays. Only the run's key is accepted.

``/_sim/...`` stands for people and systems inside the TMS company. It needs the same key, is not
rate-limited and never fails at random. Every change is appended to ``<run>/tms/actions.jsonl``,
the truth the lead judges the app against:

  GET  /_sim/stats                       counts, statuses, writes applied twice
  GET  /_sim/open?sample=N               up to N random open AWBs
  GET  /_sim/ndr/<awb>                   every NDR of the AWB and its shipment, as the TMS has them
  POST /_sim/ndr        {"template","overrides","same_phone_as","by"}   a new NDR at the feed's end
  POST /_sim/ndr/batch  {"count":40} or {"items":[{...as above}, ...]}, "by"   many at once (max 200)
  POST /_sim/ndr/<awb>/close    {"by"}                                  closed in the TMS
  POST /_sim/ndr/<awb>/attempt  {"reason_code","courier_remark","by"}   failed again: a new NDR, old closed
  POST /_sim/ndr/<awb>/patch    {"fields":{...},"by"}                   the open record changed in place
  POST /_sim/raw        {"record":{...},"by"}                           any record as it is, odd ones too
  POST /_sim/faults     {"error_rate","lost_rate","limit","script":[...],"outage_s"}
"""

import argparse
import asyncio
import json
import random
import sys
import time
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from app.core.clock import SystemClock  # noqa: E402
from eval_harness.simulated.cases import load_cases  # noqa: E402
from eval_harness.simulated.catalogue import Catalogue  # noqa: E402
from tests.integration.fake_tms import FakeTms, Tenant, _error  # noqa: E402

BATCH_DEFAULT, BATCH_MAX = 40, 200


def _stamp(clock, minutes_ago: float = 0) -> str:
    moment = clock.now() - timedelta(minutes=minutes_ago)
    return moment.isoformat(timespec="milliseconds").replace("+00:00", "Z")


class SimTms(FakeTms):
    def __init__(self, clock, key: str, catalogue: Catalogue, run: Path, seed: int) -> None:
        super().__init__(clock, seed=seed)
        self.key, self.run = key, run
        self.templates = {e.id: e for e in catalogue.new}
        self.cases = {c.id for c in load_cases() if c.new_event}
        self.rng = random.Random(seed + 1)
        self.created = 0
        self.deck: list[str] = []
        self.outage_until = 0.0
        self.fail = lambda path, query: time.time() < self.outage_until
        tenant = Tenant(0, "")
        for event in catalogue.existing:
            tenant.load(event.at(clock.now()))
        self.tenants[key] = tenant
        self.tenant = tenant
        self.log = (run / "tms" / "actions.jsonl").open("a", encoding="utf-8")
        self._note("start", "sim-tms", open=len(tenant.ndrs), templates=len(self.templates))

    # Every change, for the lead's oracle.
    def _note(self, action: str, by: str, **detail) -> None:
        row = {"at": _stamp(self.clock), "action": action, "by": by} | detail
        self.log.write(json.dumps(row, ensure_ascii=False) + "\n")
        self.log.flush()

    def _handle(self, method: str, target: str, headers: dict, raw: bytes):
        url = urlsplit(target)
        if not url.path.startswith("/_sim/"):
            answer = super()._handle(method, target, headers, raw)
            if url.path.endswith("/rto") and answer and answer[0] == 200 and headers.get("x-sim-actor"):
                self._note("tms_rto", headers["x-sim-actor"], awb=url.path.split("/")[3])
            return answer
        if headers.get("authorization", "") != f"Bearer {self.key}":
            return (*_error(401, "UNAUTHORIZED"), {})
        try:
            body = json.loads(raw) if raw else {}
            status, response = self._control(method, url.path, parse_qs(url.query), body)
        except (ValueError, KeyError, TypeError) as exc:
            status, response = _error(422, "BAD_REQUEST")
            response["error"]["message"] = str(exc)[:200]
        return status, response, {}

    # Controls.

    def _entries(self, awb: str) -> list[dict]:
        return [n for n in self.tenant.ndrs.values() if n.get("awb") == awb]

    def _open(self, awb: str) -> dict:
        found = [n for n in self._entries(awb) if n.get("status") == "open"]
        if not found:
            raise KeyError(f"no open NDR for {awb}")
        return found[-1]

    def _control(self, method: str, path: str, query: dict, body: dict):
        parts = path.strip("/").split("/")[1:]
        by = str(body.get("by") or "unknown")[:40]
        if method == "GET" and parts == ["stats"]:
            return 200, self._stats()
        if method == "GET" and parts == ["open"]:
            n = min(int(query.get("sample", ["10"])[0]), 500)
            awbs = sorted(
                {x.get("awb") for x in self.tenant.ndrs.values() if x.get("status") == "open"} - {None}
            )
            return 200, {"awbs": self.rng.sample(awbs, min(n, len(awbs)))}
        if method == "GET" and len(parts) == 2 and parts[0] == "ndr":
            entries = self._entries(parts[1])
            if not entries:
                return _error(404, "NOT_FOUND")
            return 200, {
                "ndrs": entries,
                "shipment": self.tenant.shipments.get(parts[1]),
                "applied": {op: c for (a, op), c in self.applied.items() if a == parts[1]},
            }
        if method == "POST" and parts == ["ndr"]:
            return 201, self._create(body, by)
        if method == "POST" and parts == ["ndr", "batch"]:
            items = body.get("items")
            if items is None:
                items = [{} for _ in range(int(body.get("count", BATCH_DEFAULT)))]
            if not isinstance(items, list) or not 1 <= len(items) <= BATCH_MAX:
                raise ValueError(f"a batch has 1 to {BATCH_MAX} items")
            for item in items:  # check them all first: a batch is created whole or not at all
                if not isinstance(item, dict) or (
                    item.get("template") and item["template"] not in self.templates
                ):
                    raise KeyError(f"bad item or unknown template: {str(item)[:80]}")
                if item.get("same_phone_as"):
                    self._open_or_any(item["same_phone_as"])
            made = [self._create(item, by) for item in items]
            return 201, {
                "created": len(made),
                "items": [
                    {"awb": m["record"]["awb"], "template": m["template"], "case": m["case"]} for m in made
                ],
            }
        if method == "POST" and parts == ["raw"]:
            record = body["record"]
            if not isinstance(record, dict):
                raise TypeError("record must be an object")
            self.tenant.load(record)
            self._note("raw", by, record=record)
            return 201, {"loaded": True}
        if method == "POST" and len(parts) == 3 and parts[0] == "ndr":
            awb, verb = parts[1], parts[2]
            if verb == "close":
                closed = [n["ndr_id"] for n in self._entries(awb) if n.get("status") == "open"]
                if not closed:
                    raise KeyError(f"no open NDR for {awb}")
                for n in self._entries(awb):
                    n["status"] = "closed"
                self._note("close", by, awb=awb, ndr_ids=closed, why=body.get("why"))
                return 200, {"closed": closed}
            if verb == "attempt":
                return 201, self._attempt(awb, body, by)
            if verb == "patch":
                ndr = self._open(awb)
                fields = body["fields"]
                for name, value in fields.items():
                    if name in ("ndr_id", "awb", "status"):
                        raise KeyError(f"{name} cannot be patched")
                    if isinstance(value, dict) and isinstance(ndr.get(name), dict):
                        ndr[name] = ndr[name] | value
                    else:
                        ndr[name] = value
                self._note("patch", by, awb=awb, ndr_id=ndr["ndr_id"], fields=fields)
                return 200, ndr
        if method == "POST" and parts == ["faults"]:
            for name in ("error_rate", "lost_rate"):
                if name in body:
                    setattr(self, name, max(0.0, min(1.0, float(body[name]))))
            if "limit" in body:
                self.limit = max(1, int(body["limit"]))
            if "script" in body:
                self.script.extend(str(s) for s in body["script"])
            if "outage_s" in body:
                self.outage_until = time.time() + max(0.0, float(body["outage_s"]))
            self._note("faults", by, **{k: v for k, v in body.items() if k != "by"})
            return 200, self._faults()
        return _error(404, "NOT_FOUND")

    def _create(self, body: dict, by: str) -> dict:
        name = body.get("template") or self._deal()
        template = self.templates[name]  # KeyError for an unknown one
        self.created += 1
        record = deepcopy(dict(template.at(self.clock.now())))
        awb = f"STR{self.created:07d}"
        record |= {
            "ndr_id": f"NDR{awb}",
            "awb": awb,
            "attempted_at": _stamp(self.clock, self.rng.uniform(1, 20)),
        }
        customer = record.get("customer")
        if isinstance(customer, dict):
            if body.get("same_phone_as"):
                customer["phone"] = self._open_or_any(body["same_phone_as"])["customer"]["phone"]
            elif isinstance(customer.get("phone"), str) and any(c.isdigit() for c in customer["phone"]):
                customer["phone"] = self._fresh_phone(customer["phone"])
        for field, value in (body.get("overrides") or {}).items():
            record[field] = (
                record[field] | value
                if isinstance(value, dict) and isinstance(record.get(field), dict)
                else value
            )
        self.tenant.load(record)
        case = name.removeprefix("NDRSIM-") if name.removeprefix("NDRSIM-") in self.cases else None
        self._note(
            "create",
            by,
            awb=awb,
            ndr_id=record["ndr_id"],
            template=name,
            case=case,
            family=template.family,
            readings=sorted(template.readings),
            phone=(customer or {}).get("phone") if isinstance(customer, dict) else None,
            language=(customer or {}).get("preferred_language") if isinstance(customer, dict) else None,
        )
        return {"record": record, "template": name, "case": case}

    def _deal(self) -> str:
        """The next of all 2,000 new events, in a shuffled order; every one is used before any repeats."""
        if not self.deck:
            self.deck = list(self.templates)
            self.rng.shuffle(self.deck)
        return self.deck.pop()

    def _fresh_phone(self, phone: str) -> str:
        """The template's number with its last five digits from the run counter: one new customer each."""
        digits = iter(f"{(70_000 + self.created) % 100_000:05d}")
        places = [i for i, c in enumerate(phone) if c.isdigit()][-5:]
        return "".join(next(digits) if i in places else c for i, c in enumerate(phone))

    def _open_or_any(self, awb: str) -> dict:
        entries = self._entries(awb)
        if not entries:
            raise KeyError(f"unknown awb {awb}")
        return entries[-1]

    def _attempt(self, awb: str, body: dict, by: str) -> dict:
        last = self._open_or_any(awb)
        for n in self._entries(awb):
            n["status"] = "closed"
        record = {k: deepcopy(v) for k, v in last.items() if k != "status"}
        number = len(self._entries(awb)) + 1
        record |= {
            "ndr_id": f"NDR{awb}-A{number}",
            "attempt_no": int(last.get("attempt_no") or 1) + 1,
            "attempted_at": _stamp(self.clock, self.rng.uniform(1, 10)),
        }
        for field in ("reason_code", "courier_remark"):
            if field in body:
                record[field] = body[field]
        self.tenant.load(record)
        shipment = self.tenant.shipments.get(awb)
        if shipment is not None:
            shipment["status"] = "NDR"
            shipment["timeline"].append(
                {
                    "at": record["attempted_at"],
                    "event": "DELIVERY_FAILED",
                    "detail": record.get("reason_code"),
                }
            )
        self._note(
            "attempt",
            by,
            awb=awb,
            ndr_id=record["ndr_id"],
            attempt_no=record["attempt_no"],
            reason_code=record.get("reason_code"),
            courier_remark=record.get("courier_remark"),
        )
        return record

    def _faults(self) -> dict:
        return {
            "error_rate": self.error_rate,
            "lost_rate": self.lost_rate,
            "limit": self.limit,
            "script_left": len(self.script),
            "outage_s_left": max(0.0, round(self.outage_until - time.time(), 1)),
        }

    def _stats(self) -> dict:
        ndrs = list(self.tenant.ndrs.values())
        twice = sorted(
            f"{a}:{op}"
            for (a, op), c in self.applied.items()
            if c > 1 and op in ("reattempt", "address", "payment-mode")
        )
        return {
            "open": sum(n.get("status") == "open" for n in ndrs),
            "closed": sum(n.get("status") == "closed" for n in ndrs),
            "created_by_sim": self.created,
            "requests": len(self.requests),
            "statuses": {str(k): v for k, v in self.statuses.items()},
            "busiest_minute": max(self.per_minute.values(), default=0),
            "writes_applied": sum(self.applied.values()),
            "applied_more_than_once": twice,
            "faults": self._faults(),
        }


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--error-rate", type=float, default=0.05)
    parser.add_argument("--lost-rate", type=float, default=0.02)
    parser.add_argument("--limit", type=int, default=30)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--events", type=Path, default=ROOT / "local" / "ndr_events.jsonl")
    args = parser.parse_args()
    run = args.run.resolve()
    (run / "tms").mkdir(parents=True, exist_ok=True)
    key = (run / "tms" / "key").read_text().strip()
    catalogue = Catalogue.build(args.events, [c.new_event for c in load_cases() if c.new_event])
    tms = SimTms(SystemClock(), key, catalogue, run, args.seed)
    tms.error_rate, tms.lost_rate, tms.limit = args.error_rate, args.lost_rate, args.limit
    await tms.start(args.port)
    print(
        f"sim TMS on {tms.url}: {len(tms.tenant.ndrs)} open NDRs, {len(tms.templates)} templates", flush=True
    )
    await asyncio.Event().wait()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
