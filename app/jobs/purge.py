"""The raw-PII purge (LLD 01 section 3.6, SD-26): run by hand, ``cli purge-raw-pii``.

Raw data older than the given date is irreversibly masked or replaced. The timeline, outcomes, cost
records, phone hashes and opt-outs are kept. Without ``apply`` every transaction is rolled back,
so a dry run reports exactly what would change and changes nothing.
"""

import contextlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime

from app.core.crypto import Crypto
from app.db.pool import Database
from app.db.repos.purge import PurgeRepo
from app.db.tx import Tx
from app.domain.address import address_hint
from app.domain.reasons import known_reason
from app.understanding.masker import PLACEHOLDERS, KnownPII, Masker

BATCH = 1000
PURGED = "[purged]"
_ADDRESS_KEYS = {"line1": "[address]", "landmark": "[landmark]", "city": "[city]", "pincode": "[pincode]"}


@dataclass
class PurgeReport:
    applied: bool
    conversations: int = 0  # stale ones examined
    drafts: int = 0
    messages: int = 0
    writes: int = 0
    ndrs: int = 0
    contacts: int = 0
    parked: int = 0  # feed records that could not be used: deleted
    skipped_busy: int = 0  # old enough, but a turn or an unsent write still needs the data


class _DryRun(Exception):
    pass


@asynccontextmanager
async def _transaction(db: Database, apply: bool) -> AsyncIterator[Tx]:
    with contextlib.suppress(_DryRun):
        async with db.tx() as tx:
            yield tx
            if not apply:
                raise _DryRun  # rolls back


def _value(text: str | None) -> str:
    """A stored value for the masker. A placeholder from an earlier run is not a value to look for."""
    return "" if not text or text == PURGED or text in PLACEHOLDERS else text


def _masked_address(stored: dict) -> dict:
    return {key: _ADDRESS_KEYS.get(key, PURGED) if value else value for key, value in stored.items()}


class Purger:
    def __init__(self, db: Database, crypto: Crypto, *, batch: int = BATCH) -> None:
        self._db = db
        self._crypto = crypto
        self._batch = batch
        self._repo = PurgeRepo()
        self._masker = Masker()

    async def run(self, before: datetime, *, apply: bool = False) -> PurgeReport:
        """An unreadable ciphertext (CryptoError, for example a wrong key) stops the run: the batch
        in hand is rolled back."""
        report = PurgeReport(applied=apply)
        async with self._db.tx() as tx:
            report.skipped_busy = await self._repo.count_busy(tx, before)
        await self._conversations(before, apply, report)
        await self._ndrs(before, apply, report)
        await self._contacts(before, apply, report)
        async with _transaction(self._db, apply) as tx:
            report.parked = await self._repo.drop_parked(tx, before)
        return report

    async def _conversations(self, before: datetime, apply: bool, report: PurgeReport) -> None:
        after = ""
        while True:
            async with _transaction(self._db, apply) as tx:
                rows = await self._repo.stale_conversations(tx, before, after, self._batch)
                for row in rows:
                    await self._conversation(tx, row, report)
            if not rows:
                break
            after = rows[-1]["id"]
        async with _transaction(self._db, apply) as tx:
            for message in await self._repo.unlinked_messages(tx, before):
                if message["text"] != PURGED:
                    await self._repo.set_message_text(tx, message["id"], PURGED)
                    report.messages += 1

    async def _conversation(self, tx: Tx, row, report: PurgeReport) -> None:
        report.conversations += 1
        address = json.loads(self._crypto.open(row["address_enc"]))
        draft = json.loads(self._crypto.open(row["draft_enc"])) if row["draft_enc"] else {}
        given = draft.get("address") or {}
        writes = await self._repo.address_writes(tx, row["id"])
        # Free address text cannot be masked reliably (LLD 01 §3.6), so such a chat loses all its text.
        about_address = row["flow"] == "address" or bool(writes) or any(given.values())
        known = KnownPII(
            name_tokens=tuple(_value(self._crypto.open(row["name_enc"])).split()),
            phone=_value(self._crypto.open(row["phone_enc"])),
            line1=_value(address.get("line1")),
            city=_value(address.get("city")),
            pincode=_value(address.get("pincode")),
            draft_landmark=_value(given.get("landmark")) or None,
            draft_line1=_value(given.get("line1")) or None,
            shown_address=address_hint(*(_value(address.get(k)) for k in ("line1", "city", "pincode"))),
        )
        for message in await self._repo.messages(tx, row["id"]):
            text = message["text"]
            masked = PURGED if about_address else str(self._masker.mask(text, known)[0])
            if text and masked != text:
                await self._repo.set_message_text(tx, message["id"], masked)
                report.messages += 1
        await self._repo.drop_message_values(tx, row["id"])
        for write in writes:
            stored = json.loads(self._crypto.open(write["payload_enc"]))
            masked_body = _masked_address(stored)
            if masked_body != stored:
                sealed = self._crypto.seal(json.dumps(masked_body))
                await self._repo.set_write_payload(tx, write["id"], sealed)
                report.writes += 1
        if row["draft_enc"] is not None:
            await self._repo.clear_draft(tx, row["id"])
            report.drafts += 1

    async def _ndrs(self, before: datetime, apply: bool, report: PurgeReport) -> None:
        after = ("", "")
        while True:
            async with _transaction(self._db, apply) as tx:
                rows = await self._repo.stale_ndrs(tx, before, after, self._batch)
                for row in rows:
                    await self._ndr(tx, row, report)
            if not rows:
                return
            after = (rows[-1]["tenant_ref"], rows[-1]["ndr_id"])

    async def _ndr(self, tx: Tx, row, report: PurgeReport) -> None:
        stored = json.loads(self._crypto.open(row["address_enc"]))
        masked = _masked_address(stored)
        if masked == stored:
            return  # purged by an earlier run
        known = KnownPII(
            name_tokens=tuple(_value(self._crypto.open(row["name_enc"])).split()),
            phone=_value(self._crypto.open(row["phone_enc"])),
            line1=_value(stored.get("line1")),
            city=_value(stored.get("city")),
            pincode=_value(stored.get("pincode")),
        )
        code, remark = row["reason_code"], row["courier_remark"]
        if known_reason(code) is None:  # any text the TMS sent (SD-58)
            code = str(self._masker.mask(code, known)[0])
        if remark:
            remark = str(self._masker.mask(remark, known)[0])
        await self._repo.set_ndr(
            tx, row["tenant_ref"], row["ndr_id"], self._crypto.seal(json.dumps(masked)), code, remark
        )
        report.ndrs += 1

    async def _contacts(self, before: datetime, apply: bool, report: PurgeReport) -> None:
        after = ""
        while True:
            async with _transaction(self._db, apply) as tx:
                rows = await self._repo.stale_contacts(tx, before, after, self._batch)
                for row in rows:
                    name, phone = self._crypto.open(row["name_enc"]), self._crypto.open(row["phone_enc"])
                    if (name, phone) != (PURGED, PURGED):
                        await self._repo.set_contact(
                            tx, row["id"], self._crypto.seal(PURGED), self._crypto.seal(PURGED)
                        )
                        report.contacts += 1
            if not rows:
                return
            after = rows[-1]["id"]
