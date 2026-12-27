"""The scripted TMS-side actors of a stress run, with our tenant key. Standard library only.

    python3 <this file> --run <run dir> [--create-per-min 500] [--max-new 16000] [--batch 40]

- creator: new NDRs on the fly, drawn from all 2,000 new events of the eval catalogue (the 750 of
  the 1,500 cases that bring their own event, topped up from the pools; every one is used before
  any repeats). Each batch is a full ``--batch`` (``--burst-share`` of the time) or 1 to 5, sent at
  once through ``/_sim/ndr/batch``. After each batch the TMS webhook ``ndr.created`` is sent to the
  app for each new NDR, and dropped ``--webhook-drop`` of the time, like the real one.
- updater: a person at the TMS changing open NDRs: closes, new failed attempts, RTOs from the TMS
  side (through the rate-limited ``/v1`` API, as the app's own calls are), edited remarks and phone
  numbers, unusable records, a record listed twice, and repeat customers.

Every change lands in ``<run>/tms/actions.jsonl`` (written by the fake TMS). Stops by itself when
``run.json`` says ``"status": "stopped"``.
"""

import argparse
import json
import random
import time
import urllib.error
import urllib.request
from pathlib import Path

REMARKS = [
    "customer asked to come tomorrow",
    "phone switched off again",
    "gate locked, no one home",
    "address incomplete, landmark missing",
    "customer said cash not ready",
    "refused at door",
    "रिसीवर ने कल आने को कहा",
    "வீட்டில் யாரும் இல்லை",
    "bhai ne bola kal aana",
    "zq#7x",
    "",
]
REASONS = [
    "CUSTOMER_NOT_REACHABLE",
    "ADDRESS_ISSUE",
    "FUTURE_DELIVERY_REQUESTED",
    "COD_NOT_READY",
    "CUSTOMER_REFUSED",
    "SHIPMENT_HELD_AT_HUB",
    "OTP_NOT_SHARED",
]
UPDATES = [
    ("close", 30),
    ("attempt", 20),
    ("tms_rto", 15),
    ("remark", 15),
    ("phone", 5),
    ("bad_record", 5),
    ("listed_twice", 5),
    ("repeat_customer", 5),
]


class Tms:
    def __init__(self, run: Path) -> None:
        self.run = run
        config = json.loads((run / "run.json").read_text())
        self.url, self.app = config["tms_url"].rstrip("/"), config["target"].rstrip("/")
        self.key = (run / "tms" / "key").read_text().strip()

    def stopped(self) -> bool:
        try:
            return json.loads((self.run / "run.json").read_text()).get("status") == "stopped"
        except (OSError, ValueError):
            return False

    def call(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        *,
        base: str | None = None,
        actor: str = "tms-actors",
    ) -> tuple[int, dict]:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request((base or self.url) + path, data=data, method=method)
        request.add_header("Content-Type", "application/json")
        if base is None:
            request.add_header("Authorization", f"Bearer {self.key}")
            request.add_header("X-Sim-Actor", actor)
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return response.status, json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as error:
            try:
                return error.code, json.loads(error.read() or b"{}")
            except ValueError:
                return error.code, {}
        except (urllib.error.URLError, TimeoutError, ConnectionError, ValueError):
            return 0, {}


def create(tms: Tms, rng: random.Random, count: int, drop: float) -> tuple[int, str]:
    status, body = tms.call("POST", "/_sim/ndr/batch", {"count": count, "by": "creator"})
    if status != 201:
        return 0, f"create x{count}: HTTP {status}"
    hinted = 0
    for item in body["items"]:
        if rng.random() >= drop:
            hinted += 1
            tms.call(
                "POST",
                "/api/tms/webhook",
                {"event": "ndr.created", "ndr_id": f"NDR{item['awb']}"},
                base=tms.app,
            )
    from_cases = sum(1 for i in body["items"] if i["case"])
    return body["created"], f"created {body['created']} ({from_cases} from cases), {hinted} hinted"


def update(tms: Tms, rng: random.Random) -> str:
    kind = rng.choices([k for k, _ in UPDATES], [w for _, w in UPDATES])[0]
    _, found = tms.call("GET", "/_sim/open?sample=1")
    awbs = found.get("awbs") or []
    if not awbs:
        return "update: nothing open"
    awb, by = awbs[0], "tms-updater"
    if kind == "close":
        why = rng.choice(["delivered by the courier", "seller cancelled", "customer collected at hub"])
        status, _ = tms.call("POST", f"/_sim/ndr/{awb}/close", {"why": why, "by": by})
    elif kind == "attempt":
        status, _ = tms.call(
            "POST",
            f"/_sim/ndr/{awb}/attempt",
            {"reason_code": rng.choice(REASONS), "courier_remark": rng.choice(REMARKS), "by": by},
        )
    elif kind == "tms_rto":
        status, _ = tms.call(
            "POST", f"/v1/shipments/{awb}/rto", {"reason": "seller asked for return"}, actor=by
        )
    elif kind == "remark":
        status, _ = tms.call(
            "POST", f"/_sim/ndr/{awb}/patch", {"fields": {"courier_remark": rng.choice(REMARKS)}, "by": by}
        )
    elif kind == "phone":
        phone = f"9{rng.randrange(10**8, 10**9)}"
        status, _ = tms.call(
            "POST", f"/_sim/ndr/{awb}/patch", {"fields": {"customer": {"phone": phone}}, "by": by}
        )
    elif kind == "bad_record":
        broken = rng.choice(
            [
                {"customer": {"name": "No Phone"}},
                {"attempted_at": "yesterday"},
                {"items": "SKU1"},
                {"ndr_id": None},
            ]
        )
        record = {
            "ndr_id": f"NDRBAD{rng.getrandbits(24):06X}",
            "awb": f"BAD{rng.getrandbits(24):06X}",
            "brand": "Plum",
            "reason_code": "CUSTOMER_NOT_REACHABLE",
            "attempt_no": 1,
            "attempted_at": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
            "payment_mode": "COD",
            "cod_amount": 399,
            "customer": {"name": "Odd Record", "phone": "9000011111"},
            "address": {"line1": "1, Test Lane", "city": "Pune", "pincode": "411021"},
            "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
        } | broken
        status, _ = tms.call("POST", "/_sim/raw", {"record": record, "by": by})
        awb = record["awb"]
    elif kind == "listed_twice":
        _, truth = tms.call("GET", f"/_sim/ndr/{awb}")
        record = {k: v for k, v in (truth.get("ndrs") or [{}])[-1].items() if k != "status"}
        status, _ = tms.call("POST", "/_sim/raw", {"record": record, "by": by}) if record else (0, {})
    else:  # repeat_customer: a second parcel for someone who already has one open
        status, _ = tms.call("POST", "/_sim/ndr", {"same_phone_as": awb, "by": by})
    return f"{kind} {awb}: HTTP {status}"


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--create-per-min", type=float, default=500.0, help="new NDRs a minute, on average")
    parser.add_argument("--max-new", type=int, default=16_000, help="the creator stops after this many")
    parser.add_argument("--batch", type=int, default=40, help="most NDRs sent in one batch")
    parser.add_argument("--burst-share", type=float, default=0.3, help="share of batches that are full")
    parser.add_argument("--update-per-min", type=float, default=6.0)
    parser.add_argument("--webhook-drop", type=float, default=0.3)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    tms, rng = Tms(args.run.resolve()), random.Random(args.seed)
    owed, last = 0.0, time.time()

    def next_size() -> int:  # bursts of a full batch some of the time, trickles otherwise
        return args.batch if rng.random() < args.burst_share else rng.randint(1, min(5, args.batch))

    size, made = next_size(), 0
    next_update = (
        time.time() + rng.expovariate(args.update_per_min / 60) if args.update_per_min else float("inf")
    )
    while not tms.stopped():
        now = time.time()
        owed += (now - last) * args.create_per_min / 60  # NDRs due since the last look
        last = now
        while args.create_per_min and made < args.max_new and owed >= size:  # all batches now due
            size = min(size, args.max_new - made)
            owed -= size
            count, text = create(tms, rng, size, args.webhook_drop)
            made += count
            print(time.strftime("%H:%M:%S"), text, f"[{made}/{args.max_new}]", flush=True)
            if made >= args.max_new:
                print(
                    time.strftime("%H:%M:%S"), "creator: reached --max-new, only updates from now", flush=True
                )
            size = next_size()
        if now >= next_update:
            print(time.strftime("%H:%M:%S"), update(tms, rng), flush=True)
            next_update = now + rng.expovariate(args.update_per_min / 60)
        time.sleep(1)
    print("run stopped: actors exit", flush=True)


if __name__ == "__main__":
    main()
