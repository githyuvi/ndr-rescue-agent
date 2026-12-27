"""Drives demo usage on a deployed platform, over its public HTTP APIs only.

    uv run python scripts/demo_usage.py <platform-url> <reminder-wait> <ops-wait>

    e.g.  ... http://127.0.0.1:8000 2m 3m        a local run with short waits
          ... https://<your-site> 12h 12h        the defaults of a deployment

The platform must hold its 2,000 NDRs, loaded from the TMS, and have its demo users
(``python -m app.cli seed-demo-users``). Run it once on a fresh deployment. The split of the NDRs is fixed, so
every run does the same thing:

* 40%  converse: the customer chats with the agent, with a scripted chat of the eval harness cases.
* 30%  never reply to the agent: reminder, silence, handover to ops. Half of them then write to ops once.
* 30%  reply once after the reminder, then go silent: handover to ops. 40% of them are then taken over by a
       desk user and chats with the customer: a new delivery (40%), a switch to online payment (20%), a new
       address (20%), the customer writes STOP (10%), or the customer ignores the desk user and the chat stays
       open with the desk (10%). The desk user resolves all but the last.

``reminder-wait`` and ``ops-wait`` must be the platform's ``NO_REPLY_REMINDER_DELAY`` (the wait before the
reminder) and ``NO_REPLY_HANDOVER_DELAY`` (the wait after it, before the handover to ops), as written in
``.env`` (35s, 5m, 12h, 1d). The script only uses them to know how long to wait; it cannot set them.
It gives up after the reminder wait, two ops waits and 30 minutes for the chats.
"""

import argparse
import asyncio
import json
import random
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.config import parse_duration  # noqa: E402
from eval_harness.simulated.cases import Case, load_cases  # noqa: E402
from eval_harness.simulated.times import fill  # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
SEED = "demo-usage-v1"
SHARE_CONVERSE, SHARE_SILENT = 0.40, 0.30  # the rest reply once after the reminder
SHARE_SILENT_WRITES = 0.50  # of the silent: write to ops after the handover
SHARE_DESK = 0.40  # of those who replied once: worked by a desk user
DESK_KINDS = (
    ("reattempt", 0.40),
    ("prepaid", 0.20),
    ("address", 0.20),
    ("stop", 0.10),
    ("ignored", 0.10),
)  # of those
DESK_PASSWORD = "demo-desk-only-not-secret"  # the published demo-only password (README, SD-50)
DESK_USERS = ["demo_desk", *(f"demo_desk{n}" for n in range(2, 41))]
LEAD = ("demo_lead", "demo-lead-only-not-secret")
SKIP_ENDS = {"closed on abuse", "closed off-topic", "stopped"}  # a demo is not a place to close chats early
TURN_TIMEOUT_S = 90

DESK_HELLO = {
    "en": "Hello, this is delivery support. Your delivery did not go through. Which day and time suits you?",
    "hi": "नमस्ते, यह डिलीवरी सपोर्ट टीम है। आपकी डिलीवरी नहीं हो पाई। आपको किस दिन और समय डिलीवरी चाहिए?",
    "ta": "வணக்கம், இது டெலிவரி சப்போர்ட் குழு. உங்கள் டெலிவரி நடக்கவில்லை. எந்த நாள், எந்த நேரம் வசதி?",
}
CUSTOMER_SLOT = {
    "en": "Tomorrow evening is fine, please deliver then.",
    "hi": "कल शाम को भेज दीजिए, धन्यवाद।",
    "ta": "நாளை மாலை அனுப்புங்கள், நன்றி.",
}
DESK_DONE = {
    "en": "Done. A new delivery is booked for {day}, evening. Thank you.",
    "hi": "हो गया। नई डिलीवरी {day} शाम के लिए बुक हो गई है। धन्यवाद।",
    "ta": "முடிந்தது. புதிய டெலிவரி {day} மாலைக்கு பதிவு செய்யப்பட்டது. நன்றி.",
}


DESK_ASK = {
    "prepaid": "Hello, this is delivery support. Would you like to pay online instead of cash?",
    "address": "Hello, this is delivery support. Please send the right address, a landmark and the pincode.",
}
CUSTOMER_PREPAID = {
    "en": "Yes, I will pay online.",
    "hi": "हाँ, मैं ऑनलाइन पेमेंट कर दूंगा।",
    "ta": "ஆம், நான் ஆன்லைனில் பணம் செலுத்துகிறேன்.",
}
DESK_DONE_OTHER = {
    "prepaid": "Done. Your order is now set to online payment. Thank you.",
    "address": "Done. Your delivery address is updated. Thank you.",
}
RESOLVED_NOTE = {
    "reattempt": "Demo run: the customer chose a slot on chat and the desk booked it.",
    "prepaid": "Demo run: the customer agreed to pay online and the desk switched the order.",
    "address": "Demo run: the customer sent a new address on chat and the desk updated it.",
    "stop": "Demo run: the customer asked to stop messages on chat.",
    "ignored": "",
}


def log(text: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)


# ----------------------------------------------------------------------------------------- HTTP


class Site:
    """One platform. Cookies are sent by hand: they are marked Secure, so a client would not send them
    over plain http (a local run)."""

    def __init__(self, base: str) -> None:
        self.base = base.rstrip("/")
        self.http = httpx.AsyncClient(base_url=self.base, timeout=60, limits=httpx.Limits(max_connections=64))

    async def call(
        self,
        method: str,
        path: str,
        *,
        cookie: str | None = None,
        ok: tuple[int, ...] = (200, 201, 202, 204),
        **kw: Any,
    ) -> httpx.Response:
        headers = {"Origin": self.base} | kw.pop("headers", {})
        if cookie:
            headers["Cookie"] = cookie
        last: Exception | None = None
        for attempt in range(5):
            try:
                answer = await self.http.request(method, path, headers=headers, **kw)
            except httpx.TransportError as exc:
                last = exc
            else:
                if answer.status_code in ok:
                    return answer
                if answer.status_code not in (429, 500, 502, 503, 504):
                    return answer  # the caller decides
                last = RuntimeError(f"HTTP {answer.status_code}")
            await asyncio.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"{method} {path}: {last}")

    async def sign_in(self, path: str, body: dict[str, str], cookie_name: str) -> str:
        answer = await self.call("POST", path, json=body)
        self.http.cookies.clear()
        token = answer.cookies.get(cookie_name) if answer.status_code == 204 else None
        if token is None:  # a Secure cookie that the jar of the answer dropped: read the header
            for value in answer.headers.get_list("set-cookie"):
                if value.startswith(f"{cookie_name}="):
                    token = value.split(";", 1)[0].split("=", 1)[1]
        if answer.status_code != 204 or not token:
            raise RuntimeError(f"sign-in {path}: HTTP {answer.status_code}")
        return f"{cookie_name}={token}"


# ----------------------------------------------------------------------------------------- plan


def load_events(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        sys.exit(f"error: {path} is missing (the 2,000 NDRs of the client sample)")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def chat_pool() -> dict[str, list[Case]]:
    """Scripted chats by the reason code they were written for: cases of existing events, typed text only."""
    events = {int(e["ndr_id"][-5:]): e for e in load_events(ROOT / "local" / "ndr_events.jsonl")}
    pool: dict[str, list[Case]] = {}
    for case in load_cases():
        ok = case.ndr and case.expect and all(step.say is not None for step in case.chat) and case.level <= 3
        if ok and case.expect.end[0].kind not in SKIP_ENDS and case.ndr in events:
            pool.setdefault(events[case.ndr]["reason_code"], []).append(case)
    return pool


def pick(pool: dict[str, list[Case]], event: dict[str, Any], *, longer: bool) -> Case:
    """The chat of this customer. ``longer``: two messages or more, so the first does not end it."""
    language = event["customer"].get("preferred_language")
    wanted = {"hi": {"hi", "hinglish"}, "ta": {"ta"}}.get(language, {"en", "hinglish"})
    cases = pool[event["reason_code"]]
    for filters in (
        lambda c: c.lang in wanted and (len(c.messages) > 1 or not longer),
        lambda c: len(c.messages) > 1 or not longer,
        lambda c: True,
    ):
        found = [c for c in cases if filters(c)]
        if found:
            break
    return random.Random(f"{SEED}:chat:{event['ndr_id']}").choice(found)


def assign(ndr_ids: list[str]) -> dict[str, str]:
    """ndr_id -> group: converse, silent-quiet, silent-writes, once-quiet, once-desk-<kind>."""
    ids = sorted(ndr_ids)
    random.Random(SEED).shuffle(ids)
    n = len(ids)
    converse, silent = round(n * SHARE_CONVERSE), round(n * SHARE_SILENT)
    writes = round(silent * SHARE_SILENT_WRITES)
    once = n - converse - silent
    desk = round(once * SHARE_DESK)
    groups: dict[str, str] = {}
    for i, ndr in enumerate(ids):
        if i < converse:
            groups[ndr] = "converse"
        elif i < converse + silent:
            groups[ndr] = "silent-writes" if i - converse < writes else "silent-quiet"
        else:
            groups[ndr] = "once-quiet"
            if (place := i - converse - silent) < desk:
                edge, kind = 0, DESK_KINDS[-1][0]
                for name, share in DESK_KINDS:
                    edge += round(desk * share)
                    if place < edge:
                        kind = name
                        break
                groups[ndr] = f"once-desk-{kind}"
    return groups


# ----------------------------------------------------------------------------------------- run


class Run:
    def __init__(self, site: Site, args: argparse.Namespace) -> None:
        self.site, self.args = site, args
        self.events: dict[str, dict[str, Any]] = {}  # ndr_id -> what the console knows of the NDR
        self.groups: dict[str, str] = {}
        self.pool = chat_pool()
        self.snap: dict[str, dict[str, Any]] = {}  # ndr_id -> conversation summary of the console
        self.lead = ""
        self.desks: dict[str, str] = {}
        self.slots = asyncio.Semaphore(args.concurrency)  # exchanges with the agent in flight
        self.desk_slots = asyncio.Semaphore(8)
        self.notes: Counter[str] = Counter()
        self.deadline = time.monotonic() + 30 * 60  # for the load; set again once it is done
        self.today = datetime.now(IST).date()

    # --- console snapshot

    async def refresh(self) -> None:
        cursor, found = None, {}
        while True:
            params: dict[str, Any] = {"limit": 100} | ({"cursor": cursor} if cursor else {})
            answer = await self.site.call("GET", "/api/conversations", cookie=self.lead, params=params)
            if answer.status_code != 200:
                raise RuntimeError(f"conversations: HTTP {answer.status_code}")
            page = answer.json()
            found |= {c["ndr_id"]: c for c in page["items"]}
            cursor = page["next_cursor"]
            if not cursor:
                break
        self.snap = found

    async def watch(self) -> None:
        while True:
            await asyncio.sleep(15)
            try:
                await self.refresh()
            except Exception as exc:  # a failed look is tried again
                log(f"watch: {exc}")

    async def until(self, ndr: str, states: set[str], what: str) -> dict[str, Any] | None:
        """The conversation once it is in one of ``states``, or None at the deadline."""
        while time.monotonic() < self.deadline:
            row = self.snap.get(ndr)
            if row and row["state"] in states:
                return row
            await asyncio.sleep(3)
        self.notes[f"timeout: {what}"] += 1
        return None

    # --- customer

    async def exchange(self, ndr: str, conv: str, texts: list[str], *, wait_reply: bool = True) -> None:
        phone = self.events[ndr]["customer"]["phone"]
        cookie = await self.site.sign_in("/api/chat/login", {"phone": phone}, "ndr_chat")
        base = f"/api/chat/threads/{conv}/messages"
        last = await self._latest(base, cookie, None)  # opening the chat also delivers the opener
        for text in texts:
            body = {"client_message_id": str(uuid.uuid4()), "text": text}
            sent = await self.site.call("POST", base, cookie=cookie, json=body)
            if sent.status_code != 202:
                self.notes[f"chat send HTTP {sent.status_code}"] += 1
                return
            if not wait_reply:
                continue
            end, seen = time.monotonic() + TURN_TIMEOUT_S, False
            while time.monotonic() < end and not seen:
                await asyncio.sleep(2)
                page = await self.site.call(
                    "GET", base, cookie=cookie, params={"after": last} if last else {}
                )
                items = page.json()["items"] if page.status_code == 200 else []
                if items:
                    last = items[-1]["id"]
                seen = any(not m["mine"] for m in items)
            if not seen:
                self.notes["no answer within the turn limit"] += 1
            row = self.snap.get(ndr)
            if row and row["state"] in {"CLOSED", "HANDED_OVER"}:
                return

    async def _latest(self, base: str, cookie: str, after: str | None) -> str | None:
        last = None
        while True:
            page = await self.site.call("GET", base, cookie=cookie, params={"after": after} if after else {})
            if page.status_code != 200:
                return last
            body = page.json()
            if body["items"]:
                last = body["items"][-1]["id"]
            if not body["next_cursor"]:
                return last
            after = body["next_cursor"]

    def lines(self, ndr: str, *, first_only: bool) -> list[str]:
        if self.events[ndr]["reason_code"] not in self.pool:
            return []
        case = pick(self.pool, self.events[ndr], longer=first_only)
        today = datetime.now(IST).date()
        texts = [fill(t, today) for t in case.messages]
        return texts[:1] if first_only else texts

    # --- desk

    async def desk(self, name: str) -> str:
        if name not in self.desks:
            self.desks[name] = await self.site.sign_in(
                "/api/auth/login", {"username": name, "password": DESK_PASSWORD}, "ndr_session"
            )
        return self.desks[name]

    async def act(
        self, conv: str, cookie: str, payload: dict[str, Any], *, retry: bool = True
    ) -> httpx.Response:
        """A desk action. The TMS limits its requests, and a busy minute refuses the check of a pincode or a
        write: it is tried again a few times."""
        for attempt in range(4 if retry else 1):
            made = await self.site.call(
                "POST", f"/api/conversations/{conv}/actions", cookie=cookie, json=payload
            )
            if made.status_code == 202 or made.status_code in (403, 404, 409):
                break
            await asyncio.sleep(15 * (attempt + 1))
        return made

    async def work_with_desk(self, ndr: str, number: int, kind: str) -> None:
        row, event = self.snap[ndr], self.events[ndr]
        conv, language = row["id"], (row.get("language") or "en")
        language = language if language in DESK_HELLO else "en"
        pincode, city = event["address"]["pincode"], event["address"]["city"]
        hello = DESK_ASK.get(kind) or DESK_HELLO[language]
        customer = {
            "reattempt": CUSTOMER_SLOT[language],
            "prepaid": CUSTOMER_PREPAID[language],
            "address": f"My address is 21 Lake Road, near City Mall, pincode {pincode}",
            "stop": "STOP",
            "ignored": "",  # the customer does not answer the desk
        }[kind]
        async with self.desk_slots:
            cookie = await self.desk(DESK_USERS[number % len(DESK_USERS)])
            for _ in range(3):  # the conversation changes under us while it is handed over
                detail = (await self.site.call("GET", f"/api/conversations/{conv}", cookie=cookie)).json()
                took = await self.site.call(
                    "POST", f"/api/conversations/{conv}/takeover", cookie=cookie,
                    headers={"If-Match": f'"{detail["version"]}"'},
                )  # fmt: skip
                if took.status_code == 200:
                    break
            else:
                self.notes["desk takeover failed"] += 1
                return
            for text in (hello, DESK_HELLO["en"]):  # English if the guardrail refuses
                sent = await self.site.call(
                    "POST", f"/api/conversations/{conv}/messages", cookie=cookie, json={"text": text}
                )
                if sent.status_code == 201:
                    break
            else:
                self.notes["desk message refused"] += 1
        if kind == "ignored":
            return  # the desk user wrote, the customer is silent: the chat stays open, with the desk
        await self.exchange(ndr, conv, [customer], wait_reply=False)
        async with self.desk_slots:
            done = None
            if kind == "reattempt":
                for plus in (2, 3, 4, 5):
                    day = self.today + timedelta(days=plus)
                    payload = {"action": "reattempt", "payload": {"date": day.isoformat(), "slot": "evening"}}
                    made = await self.act(conv, cookie, payload, retry=False)  # a refused date: the next one
                    if made.status_code == 202:
                        done = DESK_DONE[language].format(day=f"{day:%d %B}")
                        break
            elif kind != "stop":
                payload = {"action": kind, "payload": {}}
                if kind == "address":
                    payload["payload"] = {
                        "line1": "21 Lake Road", "landmark": "Near City Mall", "pincode": pincode,
                        "city": city,
                    }  # fmt: skip
                made = await self.act(conv, cookie, payload)
                done = DESK_DONE_OTHER[kind] if made.status_code == 202 else None
            if kind != "stop":
                self.notes[f"desk {kind} {'done' if done else 'refused'}"] += 1
                text = done or "Thank you. We are working on this and will write again."
                await self.site.call(
                    "POST", f"/api/conversations/{conv}/messages", cookie=cookie, json={"text": text}
                )
            await self.site.call(
                "POST", f"/api/conversations/{conv}/ops-resolved", cookie=cookie,
                json={"note": RESOLVED_NOTE[kind]},
            )  # fmt: skip

    # --- one customer

    async def customer(self, ndr: str, number: int) -> None:
        group = self.groups[ndr]
        try:
            if group == "converse":
                row = await self.until(ndr, {"OPENED", "REMINDED"}, "opener")
                if row:
                    async with self.slots:
                        await self.exchange(ndr, row["id"], self.lines(ndr, first_only=False))
            elif group.startswith("silent"):
                if group == "silent-writes" and (row := await self.until(ndr, {"HANDED_OVER"}, "handover")):
                    async with self.slots:
                        await self.exchange(
                            ndr, row["id"], self.lines(ndr, first_only=True), wait_reply=False
                        )
            else:  # replies once, after the reminder
                row = await self.until(ndr, {"REMINDED"}, "reminder")
                if row:
                    async with self.slots:
                        await self.exchange(
                            ndr, row["id"], self.lines(ndr, first_only=True), wait_reply=False
                        )
                    if group.startswith("once-desk") and await self.until(
                        ndr, {"HANDED_OVER"}, "second handover"
                    ):
                        await self.work_with_desk(ndr, number, group.removeprefix("once-desk-"))
        except Exception as exc:
            self.notes[f"error: {type(exc).__name__}: {exc}"[:120]] += 1

    # --- the whole run

    async def start(self) -> None:
        self.lead = await self.site.sign_in(
            "/api/auth/login", {"username": LEAD[0], "password": LEAD[1]}, "ndr_session"
        )
        log(f"waiting for {self.args.expected} NDRs to be loaded")
        while True:
            await self.refresh()
            if len(self.snap) >= self.args.expected:
                break
            if time.monotonic() > self.deadline:
                sys.exit(f"error: only {len(self.snap)} of {self.args.expected} NDRs loaded in time")
            log(f"  {len(self.snap)} conversations so far")
            await asyncio.sleep(20)
        ids = sorted(self.snap)[: self.args.limit or None]
        log(f"reading the customers of {len(ids)} conversations")
        gate = asyncio.Semaphore(16)

        async def read(ndr: str) -> None:
            async with gate:
                row = self.snap[ndr]
                answer = await self.site.call("GET", f"/api/conversations/{row['id']}", cookie=self.lead)
                detail = answer.json()
                self.events[ndr] = {
                    "ndr_id": ndr,
                    "reason_code": row["reason_code"],
                    "customer": detail["customer"],
                    "address": detail["ndr"]["address"],
                    "used": any(m["direction"] == "in" for m in detail["messages"]),
                }

        await asyncio.gather(*(read(n) for n in ids))
        used = sum(e["used"] for e in self.events.values())
        if used and not self.args.force:
            sys.exit(
                f"error: the platform was used already ({used} customers wrote). Use a fresh one or --force"
            )
        unknown = {e["reason_code"] for e in self.events.values()} - set(self.pool)
        if unknown:
            log(f"no scripted chat for the reasons {sorted(unknown)}: their customers stay silent")
        self.groups = assign(ids)
        self.deadline = time.monotonic() + (self.args.reminder + 2 * self.args.ops).total_seconds() + 30 * 60
        log("groups: " + ", ".join(f"{g} {c}" for g, c in sorted(Counter(self.groups.values()).items())))

    async def finish(self) -> dict[str, Any]:
        await self.refresh()
        table: Counter[str] = Counter()
        for ndr, group in self.groups.items():
            row = self.snap.get(ndr, {})
            table[f"{group} | {row.get('state')} | {row.get('outcome')} | {row.get('needs_ops_reason')}"] += 1
        return {
            "groups": Counter(self.groups.values()),
            "final": dict(sorted(table.items())),
            "notes": dict(self.notes),
        }


async def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("url", help="the platform, e.g. http://127.0.0.1:8000")
    parser.add_argument(
        "reminder", type=parse_duration, help="NO_REPLY_REMINDER_DELAY of the platform, e.g. 12h"
    )
    parser.add_argument("ops", type=parse_duration, help="NO_REPLY_HANDOVER_DELAY of the platform, e.g. 12h")
    parser.add_argument(
        "--expected", type=int, default=2000, help="NDRs the platform must hold before the run"
    )
    parser.add_argument("--concurrency", type=int, default=16, help="chats with the agent at once")
    parser.add_argument(
        "--limit", type=int, default=0, help="only the first N NDRs, in the same shares (a trial)"
    )
    parser.add_argument("--force", action="store_true", help="run although conversations were used already")
    args = parser.parse_args()

    site = Site(args.url)
    run = Run(site, args)
    await run.start()
    watcher = asyncio.create_task(run.watch())
    tasks = [asyncio.create_task(run.customer(ndr, i)) for i, ndr in enumerate(sorted(run.groups))]

    async def progress() -> None:
        while True:
            await asyncio.sleep(60)
            done = sum(t.done() for t in tasks)
            states = Counter(run.snap[n]["state"] for n in run.groups if n in run.snap)
            log(f"{done}/{len(tasks)} customers done; states {dict(states)}")

    ticker = asyncio.create_task(progress())
    await asyncio.gather(*tasks)
    watcher.cancel()
    ticker.cancel()
    report = await run.finish()
    out = ROOT / "local" / "demo_runs"
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{datetime.now():%Y%m%d-%H%M%S}.json"  # nothing in the file names the platform
    path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    log("done")
    for line, count in report["final"].items():
        print(f"{count:5d}  {line}")
    for note, count in report["notes"].items():
        print(f"{count:5d}  note: {note}")
    print(f"report: {path.relative_to(ROOT)}")
    await site.http.aclose()


if __name__ == "__main__":
    asyncio.run(main())
