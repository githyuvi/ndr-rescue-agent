"""The scripted customer crowd of a stress run: every customer the TMS has, over the chat APIs only.

    .venv/bin/python <this file> --run <run dir> [--answer-share 0.6] [--late-share 0.2] [--sonnet-share 0.02]

Customers come from the TMS truth: the 2,000 existing NDRs (``local/ndr_events.jsonl``) at the start,
then every ``create`` (and phone ``patch``) in ``<run>/tms/actions.jsonl`` as it happens. Each phone gets
a class from its hash, so a run can be repeated:

- answers (``--answer-share``, 60%): replies to the agent or to ops, after a human think time;
- late (``--late-share``, 20%): stays quiet past the reminder, then replies (some only once ops has it);
- never (the rest, 20%): never signs in.

What a customer says: the lines of the eval case for its NDR when there is one, else short lines that
fit its reason in its language (en, hinglish, hi, ta). One line per message from the other side;
when the lines run out the customer goes quiet. ``--sonnet-share`` of the answering customers are
put in ``registry/sonnet-queue.jsonl`` for the Sonnet crowd agent and skipped here, but only once the
crowd has seen their chat open with a message from the other side, so the agent never waits on a
customer the app has not reached. One the agent has not claimed (``registry/sonnet-claimed.txt``)
within ``--sonnet-grace`` minutes of being queued is played here after all.
Any phone in the claimed file, queued or not, is left to the agent that claimed it.

Writes ``crowd/stats.json`` every 30 s (classes, sign-ins, ingest lag, messages, statuses, latency).
``ingest_lag_s`` counts only customers who got a chat; ``waiting_for_chat`` counts the signed-in ones
still without one, and ``waiting_for_chat_s`` how long they have waited so far.
and compact traffic to ``traffic/crowd.jsonl``. Stops when ``run.json`` says ``"status": "stopped"``.
"""

import argparse
import asyncio
import hashlib
import heapq
import json
import random
import re
import sys
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from http.cookiejar import CookieJar, DefaultCookiePolicy
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from app.core.crypto import normalise_phone  # noqa: E402
from eval_harness.simulated.cases import load_cases  # noqa: E402

COOKIE = "ndr_chat"
LANGS = ("en", "hinglish", "hi", "ta")
LINES = {  # reason reading -> language -> what a plain customer says, one line per turn
    "CUSTOMER_NOT_REACHABLE": {
        "en": ["sorry I missed the call, please come tomorrow evening", "yes", "thanks"],
        "hinglish": ["sorry call miss ho gaya, kal shaam ko bhej do", "haan", "thanks"],
        "hi": ["माफ़ कीजिए, कल शाम को भेज दीजिए", "हाँ", "धन्यवाद"],
        "ta": ["மன்னிக்கவும், நாளை மாலை அனுப்புங்கள்", "ஆம்", "நன்றி"],
    },
    "FUTURE_DELIVERY_REQUESTED": {
        "en": ["day after tomorrow morning please", "yes that is fine"],
        "hinglish": ["parso subah bhej dena", "haan theek hai"],
        "hi": ["परसों सुबह भेज दीजिए", "हाँ ठीक है"],
        "ta": ["நாளை மறுநாள் காலை அனுப்புங்கள்", "ஆம் சரி"],
    },
    "ADDRESS_ISSUE": {
        "en": ["Flat 12, Shanti Apartments, MG Road", "near City Mall, pincode 411001", "yes correct"],
        "hinglish": [
            "Flat 12, Shanti Apartments, MG Road",
            "City Mall ke paas, pincode 411001",
            "haan sahi hai",
        ],
        "hi": ["फ्लैट 12, शांति अपार्टमेंट, एमजी रोड", "सिटी मॉल के पास, पिनकोड 411001", "हाँ सही है"],
        "ta": ["Flat 12, Shanti Apartments, MG Road", "City Mall அருகில், pincode 411001", "ஆம் சரி"],
    },
    "COD_NOT_READY": {
        "en": ["I don't have cash right now, can I pay online?", "yes"],
        "hinglish": ["abhi cash nahi hai, online pay kar sakte hai?", "haan"],
        "hi": ["अभी नकद नहीं है, ऑनलाइन भुगतान कर सकते हैं?", "हाँ"],
        "ta": ["இப்போது பணம் இல்லை, ஆன்லைனில் செலுத்தலாமா?", "ஆம்"],
    },
    "CUSTOMER_REFUSED": {
        "en": ["I don't want this order anymore", "yes cancel it"],
        "hinglish": ["mujhe ye order nahi chahiye", "haan cancel kar do"],
        "hi": ["मुझे यह ऑर्डर नहीं चाहिए", "हाँ रद्द कर दीजिए"],
        "ta": ["எனக்கு இந்த ஆர்டர் வேண்டாம்", "ஆம் ரத்து செய்யுங்கள்"],
    },
    "OTHER": {
        "en": ["yes this is my order, what happened?", "please send it tomorrow evening", "yes"],
        "hinglish": ["haan mera order hai, kya hua?", "kal shaam ko bhej do", "haan"],
        "hi": ["हाँ मेरा ऑर्डर है, क्या हुआ?", "कल शाम को भेज दीजिए", "हाँ"],
        "ta": ["ஆம் என் ஆர்டர் தான், என்ன ஆனது?", "நாளை மாலை அனுப்புங்கள்", "ஆம்"],
    },
}


def now() -> float:
    return time.time()


def bucket(phone: str, salt: str) -> float:
    return int(hashlib.sha256(f"{salt}:{phone}".encode()).hexdigest()[:8], 16) / 0xFFFFFFFF


@dataclass
class Customer:
    phone: str  # 91 and ten digits
    cls: str  # answers | late | never
    lang: str
    lines: list[str]
    seen_at: float  # when its first NDR appeared in the TMS
    awbs: set[str] = field(default_factory=set)
    case: str | None = None
    reading: str = ""
    sonnet: bool = False
    token: str | None = None
    said: int = 0
    first_thread_at: float | None = None
    last_seen: dict[str, str] = field(default_factory=dict)  # thread -> newest message id seen
    answered: dict[str, str] = field(default_factory=dict)  # thread -> message id we last answered
    other_at: dict[str, float] = field(default_factory=dict)  # thread -> when we sent and wait for them
    pending: str | None = None  # thread with a reply to send at the next wake
    idle: int = 0
    done: bool = False
    busy: bool = False


class Crowd:
    def __init__(self, args: argparse.Namespace) -> None:
        self.args, self.run = args, args.run.resolve()
        config = json.loads((self.run / "run.json").read_text())
        self.target = config["target"].rstrip("/")
        self.reminder_s = float(config.get("reminder_s", 120))
        self.handover_s = float(config.get("handover_s", 180))
        self.started = now()
        self.rng = random.Random(args.seed)
        self.people: dict[str, Customer] = {}
        self.heap: list[tuple[float, int, str]] = []
        self.tick = 0
        self.offset = 0  # read position in actions.jsonl
        self.claimed: set[str] = set()
        self.queued_at: dict[str, float] = {}
        self.stats = Counter()
        self.statuses = Counter()
        self.lags: list[float] = []
        self.reply_waits: list[float] = []
        self.send_ms: list[float] = []
        (self.run / "crowd").mkdir(exist_ok=True)
        self.traffic = (self.run / "traffic" / "crowd.jsonl").open("a", encoding="utf-8")
        self.queue = (self.run / "registry" / "sonnet-queue.jsonl").open("a", encoding="utf-8")
        cases = load_cases()
        self.by_new = {c.id: c for c in cases if c.ndr is None}
        self.by_existing = {f"NDRSAMPLE{c.ndr:05d}": c for c in cases if c.ndr is not None}
        jar = CookieJar(policy=DefaultCookiePolicy(allowed_domains=[]))  # cookies go by hand, per customer
        self.http = httpx.AsyncClient(
            base_url=self.target,
            cookies=jar,
            timeout=httpx.Timeout(60.0),
            limits=httpx.Limits(max_connections=args.concurrency),
            headers={"Origin": self.target},
            trust_env=False,
        )
        self.gate = asyncio.Semaphore(args.concurrency)

    # Who the customers are.

    def stopped(self) -> bool:
        try:
            return json.loads((self.run / "run.json").read_text()).get("status") == "stopped"
        except (OSError, ValueError):
            return False

    def add(self, raw_phone, awb, *, reading, lang, case, seen_at) -> None:
        try:
            phone = normalise_phone(str(raw_phone))
        except ValueError:
            self.stats["unusable_phone"] += 1
            return
        if phone in self.people:
            self.people[phone].awbs.add(awb)
            self.stats["repeat_customer"] += 1
            return
        share = bucket(phone, "class")
        a = self.args
        cls = (
            "answers"
            if share < a.answer_share
            else "late"
            if share < a.answer_share + a.late_share
            else "never"
        )
        if lang not in LANGS:
            lang = self.rng.choice(LANGS) if lang is None else "en"
        if case is not None and case.chat:
            lines, lang = [s.say for s in case.chat if s.say], case.lang if case.lang in LANGS else "en"
        else:
            table = LINES.get(reading) or LINES["OTHER"]
            lines = list(table.get(lang) or table["en"])
        person = Customer(phone, cls, lang, lines, seen_at, {awb}, case.id if case else None, reading)
        person.sonnet = cls == "answers" and bucket(phone, "sonnet") < a.sonnet_share
        self.people[phone] = person
        self.stats[f"class_{cls}"] += 1
        if cls == "never":
            return
        if cls == "answers":
            first = seen_at + self.rng.uniform(20, 240)
        else:  # past the reminder; some past the handover too
            first = seen_at + self.reminder_s + self.rng.uniform(15, self.handover_s + 60)
        self.schedule(phone, first)

    def load_existing(self) -> None:
        for line in self.args.events.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            customer = row.get("customer") or {}
            self.add(
                customer.get("phone"),
                row.get("awb"),
                reading=row.get("reason_code"),
                lang=customer.get("preferred_language"),
                case=self.by_existing.get(row.get("ndr_id")),
                seen_at=self.started,
            )

    def read_actions(self) -> None:
        path = self.run / "tms" / "actions.jsonl"
        if not path.exists():
            return
        with path.open(encoding="utf-8") as f:
            f.seek(self.offset)
            for line in f:
                if not line.endswith("\n"):
                    break
                self.offset += len(line.encode("utf-8"))
                row = json.loads(line)
                if row["action"] == "create" and row.get("phone"):
                    readings = row.get("readings") or ["OTHER"]
                    self.add(
                        row["phone"],
                        row["awb"],
                        reading=readings[0],
                        lang=row.get("language"),
                        case=self.by_new.get(row.get("case") or ""),
                        seen_at=now(),
                    )
                elif row["action"] == "patch" and isinstance((row.get("fields") or {}).get("customer"), dict):
                    phone = row["fields"]["customer"].get("phone")
                    if phone:
                        self.add(phone, row["awb"], reading="OTHER", lang=None, case=None, seen_at=now())
        claimed = self.run / "registry" / "sonnet-claimed.txt"
        if claimed.exists():
            self.claimed = {p.strip() for p in claimed.read_text().split() if p.strip()}

    def schedule(self, phone: str, at: float) -> None:
        self.tick += 1
        heapq.heappush(self.heap, (at, self.tick, phone))

    # One customer's turn.

    async def call(
        self, person: Customer, method: str, path: str, body: dict | None = None
    ) -> httpx.Response | None:
        headers = {"Cookie": f"{COOKIE}={person.token}"} if person.token else {}
        start = now()
        try:
            async with self.gate:
                response = await self.http.request(method, path, json=body, headers=headers)
            status = response.status_code
        except httpx.HTTPError:
            response, status = None, 0
        ms = round((now() - start) * 1000)
        label = re.sub(r"/threads/[^/?]+", "/threads/{id}", path.split("?")[0])
        self.statuses[f"{method} {label} {status}"] += 1
        self.traffic.write(
            json.dumps(
                {
                    "at": round(start, 3),
                    "who": person.phone[-4:],
                    "method": method,
                    "path": path,
                    "status": status,
                    "ms": ms,
                }
            )
            + "\n"
        )
        if method == "POST" and path.endswith("/messages"):
            self.send_ms.append(ms)
        return response

    async def turn(self, person: Customer) -> float | None:
        """Returns when to look again, or None when this customer is done."""
        if person.phone in self.claimed:  # an agent plays this one (the Sonnet agent or a hand-driven one)
            self.stats["played_by_agent"] += 1
            return None
        queued = self.queued_at.get(person.phone)
        if queued is not None and now() - queued < self.args.sonnet_grace * 60:
            return now() + 60
        if person.token is None:
            r = await self.call(person, "POST", "/api/chat/login", {"phone": person.phone[2:]})
            if r is None or r.status_code >= 500 or r.status_code == 429:
                return now() + 30
            token = r.cookies.get(COOKIE) or _cookie(r)
            if r.status_code != 204 or not token:
                self.stats["login_refused"] += 1
                return None
            person.token = token
            self.stats["signed_in"] += 1
        r = await self.call(person, "GET", "/api/chat/threads")
        if r is None or r.status_code != 200:
            if r is not None and r.status_code == 401:
                person.token = None
            return now() + 30
        threads = r.json()
        if not threads:
            person.idle += 1
            return None if person.idle > 120 else now() + 30  # not ingested yet: keep looking for an hour
        if person.first_thread_at is None:
            person.first_thread_at, person.idle = now(), 0
            self.lags.append(person.first_thread_at - person.seen_at)
        if person.sonnet and queued is None:
            opened = [t["id"] for t in threads if t.get("last_text")]
            if not opened:
                return now() + 30  # the chat is there but nothing has been said yet: wait for the opener
            self.hand_to_sonnet(person, opened)
            return now() + 60
        if person.pending:
            thread, person.pending = person.pending, None
            if person.said < len(person.lines):
                text = person.lines[person.said]
                r = await self.call(
                    person,
                    "POST",
                    f"/api/chat/threads/{thread}/messages",
                    {"client_message_id": str(uuid.uuid4()), "text": text},
                )
                if r is not None and r.status_code == 202:
                    person.said += 1
                    person.other_at[thread] = now()
                    self.stats["messages_sent"] += 1
                    if person.said == 1:
                        self.stats["customers_answered"] += 1
                    person.answered[thread] = person.last_seen.get(thread, "")
                return now() + self.rng.uniform(15, 45)
        open_threads = [t for t in threads if t.get("open")]
        if not open_threads:
            self.stats["all_threads_closed"] += 1
            return None
        for thread in open_threads:
            tid = thread["id"]
            items = await self._messages(person, tid)
            if items is None:
                continue
            if items:
                person.last_seen[tid] = items[-1]["id"]
            if tid in person.other_at and items and not items[-1]["mine"]:  # they answered us
                self.reply_waits.append(now() - person.other_at.pop(tid))
            needs = items and not items[-1]["mine"] and person.answered.get(tid) != items[-1]["id"]
            if needs and person.said < len(person.lines):
                person.pending, person.idle = tid, 0
                return now() + self.rng.uniform(5, 60)  # think, then type
        person.idle += 1
        if person.said >= len(person.lines) or person.idle > 40:
            return None  # said everything, or nothing new for a long while
        return now() + min(300, 20 * person.idle) + self.rng.uniform(0, 15)

    async def _messages(self, person: Customer, thread: str) -> list[dict] | None:
        items, after = [], None
        for _ in range(20):
            path = f"/api/chat/threads/{thread}/messages" + (f"?after={after}" if after else "")
            r = await self.call(person, "GET", path)
            if r is None or r.status_code != 200:
                return None
            page = r.json()
            items += page.get("items") or []
            after = page.get("next_cursor")
            if not after:
                return items
        return items

    async def work(self, phone: str) -> None:
        person = self.people[phone]
        try:
            again = await self.turn(person)
        except (ValueError, KeyError, TypeError):
            self.stats["crowd_errors"] += 1
            again = now() + 60
        person.busy = False
        if again is None:
            person.done = True
        else:
            self.schedule(phone, again)

    def hand_to_sonnet(self, person: Customer, threads: list[str]) -> None:
        """Queue a customer whose chat has opened, for the Sonnet agent."""
        self.queue.write(
            json.dumps(
                {
                    "phone": person.phone,
                    "login": person.phone[2:],  # the chat sign-in takes the ten digits, without 91
                    "awbs": sorted(person.awbs),
                    "threads": threads,
                    "case": person.case,
                    "lang": person.lang,
                    "lines": person.lines,
                    "reading": person.reading,
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        self.queue.flush()
        self.queued_at[person.phone] = now()
        self.stats["to_sonnet"] += 1

    def write_stats(self) -> None:
        def spread(values: list[float]) -> dict:
            v = sorted(values)
            if not v:
                return {}
            return {
                "n": len(v),
                "p50": round(v[len(v) // 2], 1),
                "p95": round(v[int(len(v) * 0.95)], 1),
                "max": round(v[-1], 1),
            }

        waiting = [
            now() - p.seen_at
            for p in self.people.values()
            if p.token is not None and p.first_thread_at is None and not p.done
        ]
        out = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "customers": len(self.people),
            "active": sum(1 for p in self.people.values() if not p.done and p.cls != "never"),
            "counts": dict(self.stats),
            "ingest_lag_s": spread(self.lags),
            "waiting_for_chat": len(waiting),
            "waiting_for_chat_s": spread(waiting),
            "agent_reply_seen_after_s": spread(self.reply_waits),
            "send_ms": spread(self.send_ms[-5000:]),
            "requests": dict(self.statuses.most_common(40)),
        }
        tmp = self.run / "crowd" / "stats.json.tmp"
        tmp.write_text(json.dumps(out, indent=1))
        tmp.replace(self.run / "crowd" / "stats.json")

    async def main(self) -> None:
        self.load_existing()
        last_read = last_stats = 0.0
        tasks: set[asyncio.Task] = set()
        while not self.stopped():
            t = now()
            if t - last_read > 5:
                self.read_actions()
                last_read = t
            while self.heap and self.heap[0][0] <= t and len(tasks) < self.args.concurrency * 4:
                _, _, phone = heapq.heappop(self.heap)
                person = self.people[phone]
                if person.busy or person.done:
                    continue
                person.busy = True
                task = asyncio.create_task(self.work(phone))
                tasks.add(task)
                task.add_done_callback(tasks.discard)
            if t - last_stats > 30:
                self.write_stats()
                self.traffic.flush()
                last_stats = t
            await asyncio.sleep(0.2)
        for task in tasks:
            task.cancel()
        self.write_stats()
        await self.http.aclose()
        print("run stopped: crowd exits", flush=True)


def _cookie(response: httpx.Response) -> str | None:
    for header in response.headers.get_list("set-cookie"):
        name, _, rest = header.partition("=")
        if name.strip() == COOKIE:
            return rest.split(";")[0]
    return None


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--answer-share", type=float, default=0.6)
    parser.add_argument("--late-share", type=float, default=0.2, help="quiet past the reminder, then reply")
    parser.add_argument(
        "--sonnet-share", type=float, default=0.02, help="answering customers for the Sonnet agent"
    )
    parser.add_argument(
        "--sonnet-grace", type=float, default=15, help="minutes before an unclaimed one is played here"
    )
    parser.add_argument("--concurrency", type=int, default=40, help="requests in flight at once")
    parser.add_argument("--events", type=Path, default=ROOT / "local" / "ndr_events.jsonl")
    parser.add_argument("--seed", type=int, default=0)
    asyncio.run(Crowd(parser.parse_args()).main())


if __name__ == "__main__":
    main()
