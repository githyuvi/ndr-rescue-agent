"""A fake TMS served over real HTTP on 127.0.0.1, with the sandbox's behaviour and faults.

Used by the integration suite and the eval harness, never by ``app``. Behaviour seen in the real
sandbox is followed: opt-out blocks every later write but keeps the booking; only a re-attempt
closes an NDR; write responses carry a snapshot without brand or timeline; a lookup by awb ignores
the status filter. Not observed, and assumed here: RTO leaves the NDR's feed status unchanged.

Faults:
- rate limit: ``limit`` requests per key and clock minute, then 429 with ``Retry-After``;
- ``error_rate``: a random 500 before anything is applied (it counts against the window);
- ``lost_rate``: a write is applied and the connection is dropped without a response;
- ``script``: faults for the next requests, in order: "500", "429", "429:30" (with
  ``Retry-After: 30``), "422", "lost", "ok";
- ``fail``: a 500 for every request it returns True for, given the path and the query;
- ``empty``: 200 answers whose open list is empty.
"""

import asyncio
import json
import random
import re
from collections import Counter, deque
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

from app.core.clock import IST

_REASONS = {200: "OK", 201: "Created", 401: "Unauthorized", 404: "Not Found", 409: "Conflict",
            422: "Unprocessable Entity", 429: "Too Many Requests", 500: "Internal Server Error"}  # fmt: skip


def _error(status: int, code: str) -> tuple[int, dict]:
    return status, {"error": {"code": code, "message": code.replace("_", " ").lower()}}


class Tenant:
    def __init__(self, shipments: int, attempted_at: str) -> None:
        self.ndrs: dict[str, dict] = {}
        self.shipments: dict[str, dict] = {}
        for i in range(shipments):
            self.add(f"FAKE{i:06d}", attempted_at)
        self.replays: dict[str, tuple[int, dict]] = {}

    def insert(self, awb: str, attempted_at: str, position: int) -> None:
        """A new NDR in the middle of the feed, which is in the order of ``ndrs``."""
        self.add(awb, attempted_at)
        self.move(awb, position)

    def move(self, awb: str, position: int) -> None:
        order = [a for a in self.ndrs if a != awb]
        order.insert(position, awb)
        self.ndrs = {a: self.ndrs[a] for a in order}

    def add(self, awb: str, attempted_at: str, reason: str = "CUSTOMER_NOT_REACHABLE", **customer) -> dict:
        address = {"line1": "1, Test Lane", "city": "Pune", "pincode": "411021"}
        ndr = {
            "ndr_id": f"NDR{awb}",
            "awb": awb,
            "brand": "Plum",
            "reason_code": reason,
            "courier_remark": "No answer",
            "attempt_no": 1,
            "attempted_at": attempted_at,
            "payment_mode": "COD",
            "cod_amount": 399,
            "customer": {"name": "Demo Customer", "phone": "9000000000", "preferred_language": None}
            | customer,
            "address": dict(address),
            "items": [{"sku": "SKU1", "name": "Kurta", "qty": 1}],
        }
        self.ndrs[awb] = ndr | {"status": "open"}
        self.shipments[awb] = {
            "awb": awb,
            "brand": "Plum",
            "status": "NDR",
            "payment_mode": "COD",
            "cod_amount": 399,
            "address": dict(address),
            "next_attempt": None,
            "opted_out": False,
            "timeline": [{"at": attempted_at, "event": "DELIVERY_FAILED", "detail": reason}],
        }
        return ndr

    def load(self, record: dict) -> None:
        """Any feed record as it is, odd or incomplete ones too. The same NDR can be listed twice."""
        awb = record.get("awb")
        entry = awb if awb not in self.ndrs else f"{awb}#{len(self.ndrs)}"
        self.ndrs[entry] = {"status": "open"} | record
        self.shipments.setdefault(
            awb,
            {
                "awb": awb,
                "brand": record.get("brand"),
                "status": "NDR",
                "payment_mode": record.get("payment_mode"),
                "cod_amount": record.get("cod_amount"),
                "address": record.get("address"),
                "next_attempt": None,
                "opted_out": False,
                "timeline": [],
            },
        )


class FakeTms:
    def __init__(self, clock, *, limit: int = 30, seed: int = 0) -> None:
        self.clock = clock
        self.limit = limit
        self.error_rate = 0.0
        self.lost_rate = 0.0
        self.script: deque[str] = deque()
        self.fail = lambda path, query: False
        self.empty = False
        self.on_new_key = None  # called with an unknown key, returns its Tenant (the standalone server)
        self.before = None  # awaited with the path before a request is answered
        self.tenants: dict[str, Tenant] = {}
        self.unserviceable = {"999999"}
        self.unknown_pincodes = {"888888"}
        self.webhooks: list[str] = []
        self.requests: list[tuple[str, str]] = []  # (method, path)
        self.per_minute: Counter = Counter()  # (key, minute) -> requests
        self.statuses: Counter = Counter()  # status code, or "lost"
        self.applied: Counter = Counter()  # (awb, operation) -> effects
        self._rng = random.Random(seed)
        self._server: asyncio.Server | None = None
        self._connections: set[asyncio.StreamWriter] = set()
        self.url = ""

    def add_tenant(self, key: str, shipments: int = 3) -> Tenant:
        self.tenants[key] = Tenant(shipments, self._now())
        return self.tenants[key]

    async def start(self, port: int = 0) -> None:
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", port)
        self.url = f"http://127.0.0.1:{self._server.sockets[0].getsockname()[1]}"

    async def stop(self) -> None:
        self._server.close()
        for writer in list(self._connections):
            writer.close()
        await self._server.wait_closed()

    # HTTP

    async def _serve(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self._connections.add(writer)
        try:
            while request_line := await reader.readline():
                method, target, _ = request_line.decode().split()
                headers = {}
                while (line := await reader.readline()) not in (b"\r\n", b""):
                    name, _, value = line.decode().partition(":")
                    headers[name.strip().lower()] = value.strip()
                raw = await reader.readexactly(int(headers.get("content-length", 0)))
                if self.before is not None:
                    await self.before(urlsplit(target).path)
                answer = self._handle(method, target, headers, raw)
                if answer is None:  # the response is lost: cut the connection
                    self.statuses["lost"] += 1
                    writer.transport.abort()
                    return
                status, body, extra = answer
                self.statuses[status] += 1
                payload = json.dumps(body).encode()
                head = [
                    f"HTTP/1.1 {status} {_REASONS[status]}",
                    "Content-Type: application/json",
                    f"Content-Length: {len(payload)}",
                    *[f"{name}: {value}" for name, value in extra.items()],
                ]
                writer.write(("\r\n".join(head) + "\r\n\r\n").encode() + payload)
                await writer.drain()
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            self._connections.discard(writer)
            writer.close()

    def _handle(self, method: str, target: str, headers: dict, raw: bytes):
        url = urlsplit(target)
        self.requests.append((method, url.path))
        key = headers.get("authorization", "").removeprefix("Bearer ")
        if key and key not in self.tenants and self.on_new_key is not None:
            self.tenants[key] = self.on_new_key(key)
        tenant = self.tenants.get(key)
        if tenant is None:
            return (*_error(401, "UNAUTHORIZED"), {})
        now = self.clock.now()
        window = (key, now.replace(second=0, microsecond=0))
        self.per_minute[window] += 1
        fault = self.script.popleft() if self.script else None
        if (fault or "").startswith("429") or (fault is None and self.per_minute[window] > self.limit):
            wait = (fault or "").partition(":")[2] or str(max(1, 60 - now.second))
            return (*_error(429, "RATE_LIMITED"), {"Retry-After": wait})
        if fault == "422":  # refused, nothing applied
            return (*_error(422, "BAD_DATE"), {})
        roll = self._rng.random()
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        if fault == "500" or (fault is None and roll < self.error_rate) or self.fail(url.path, query):
            return (*_error(500, "INTERNAL"), {})
        lost = fault == "lost" or (
            fault is None and method == "POST" and self.error_rate <= roll < self.error_rate + self.lost_rate
        )
        body = json.loads(raw) if raw else {}
        idempotency_key = headers.get("idempotency-key")
        extra = {}
        if idempotency_key in tenant.replays:  # the stored answer, even if the payload differs
            status, response = tenant.replays[idempotency_key]
            extra = {"idempotent-replay": "true"}
        else:
            status, response = self._route(tenant, method, url.path, parse_qs(url.query), body)
            if method == "POST" and idempotency_key and status < 300:
                tenant.replays[idempotency_key] = (status, response)
        return None if lost else (status, response, extra)

    # Behaviour

    def _now(self) -> str:
        return self.clock.now().isoformat(timespec="milliseconds").replace("+00:00", "Z")

    def _route(self, tenant: Tenant, method: str, path: str, query: dict, body: dict):
        if method == "GET" and path == "/v1/ndr":
            return self._list(tenant, {k: v[0] for k, v in query.items()})
        if method == "GET" and (m := re.fullmatch(r"/v1/shipments/([^/]+)", path)):
            shipment = tenant.shipments.get(m[1])
            return (200, shipment) if shipment else _error(404, "NOT_FOUND")
        if method == "GET" and (m := re.fullmatch(r"/v1/pincodes/([0-9]+)", path)):
            pin = m[1]
            valid = len(pin) == 6 and pin not in self.unknown_pincodes
            serviceable = valid and pin not in self.unserviceable
            return 200, {"pincode": pin, "valid": valid, "serviceable": serviceable}
        if method == "POST" and path == "/v1/webhooks":
            self.webhooks.append(body["url"])
            return 201, {"url": body["url"]}
        if method == "POST" and path == "/v1/sandbox/ndr":
            awb = f"FAKENEW{len(tenant.ndrs):04d}"  # an awb in the request is ignored
            return 201, tenant.add(
                awb,
                self._now(),
                body["reason_code"],
                name=body["customer_name"],
                preferred_language=body["language"],
            )
        if method == "POST" and (m := re.fullmatch(r"/v1/shipments/([^/]+)/([a-z\-]+)", path)):
            shipment = tenant.shipments.get(m[1])
            if shipment is None:
                return _error(404, "NOT_FOUND")
            return self._apply(tenant, shipment, m[2], body)
        return _error(404, "NOT_FOUND")

    def _list(self, tenant: Tenant, query: dict):
        if awb := query.get("awb"):  # the status filter does not apply
            items = [n for n in tenant.ndrs.values() if n.get("awb") == awb]
        else:
            status = query.get("status", "open")
            shown = [] if self.empty and status == "open" else tenant.ndrs.values()
            items = [{k: v for k, v in n.items() if k != "status"} for n in shown if n["status"] == status]
        page, per_page = int(query.get("page", 1)), int(query.get("per_page", 50))
        data = items[(page - 1) * per_page : page * per_page]
        return 200, {
            "data": data,
            "page": page,
            "per_page": per_page,
            "total": len(items),
            "next_page": page + 1 if page * per_page < len(items) else None,
        }

    def _apply(self, tenant: Tenant, shipment: dict, operation: str, body: dict):
        event = detail = None
        if operation in ("reattempt", "rto") and shipment["opted_out"]:
            return _error(409, "OPTED_OUT")
        if operation == "reattempt":
            today = self.clock.now().astimezone(IST).date()
            day = date.fromisoformat(body["date"])
            if not today <= day <= today + timedelta(days=3) or day.weekday() == 6:
                return _error(422, "BAD_DATE")
            if body["slot"] not in ("morning", "afternoon", "evening"):
                return _error(422, "BAD_SLOT")
            shipment["status"] = "REATTEMPT_SCHEDULED"
            shipment["next_attempt"] = {"date": body["date"], "slot": body["slot"]}
            for ndr in tenant.ndrs.values():
                if ndr.get("awb") == shipment["awb"]:
                    ndr["status"] = "closed"
            event, detail = "REATTEMPT_SCHEDULED", f"{body['date']} {body['slot']}: {body['note']}"
        elif operation == "address":
            if not re.fullmatch(r"[1-9][0-9]{5}", body.get("pincode", "")):
                return _error(422, "BAD_PINCODE")
            if body["pincode"] in self.unserviceable | self.unknown_pincodes:
                return _error(422, "NOT_SERVICEABLE")
            shipment["address"] = dict(body)
            event, detail = "ADDRESS_UPDATED", body["pincode"]
        elif operation == "payment-mode":
            shipment["payment_mode"] = "PREPAID_PENDING"
            shipment["payment_link"] = f"https://pay.example.invalid/{shipment['awb']}"
            event = "PAYMENT_LINK_SENT"
        elif operation == "rto":
            shipment["status"] = "RTO_CONFIRMED"  # next_attempt stays, as in the sandbox
            event, detail = "RTO_CONFIRMED", body["reason"]
        elif operation == "opt-out":
            shipment["opted_out"] = True
            event, detail = "CUSTOMER_OPTED_OUT", ""
        else:
            return _error(404, "NOT_FOUND")
        shipment["timeline"].append({"at": self._now(), "event": event, "detail": detail})
        self.applied[shipment["awb"], operation] += 1
        fields = ("awb", "status", "next_attempt", "address", "payment_mode", "payment_link", "opted_out")
        return 200, {name: shipment.get(name) for name in fields}
