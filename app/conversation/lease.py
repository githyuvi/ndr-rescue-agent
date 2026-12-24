"""The conversation lease: one turn at a time per conversation (LLD 01 §3.1, LLD 05 §2)."""

import contextlib
import os
import secrets
from collections.abc import AsyncIterator
from typing import ClassVar

from app.core.clock import Clock
from app.core.deadline import Deadline
from app.core.enums import AlertKind
from app.core.errors import AppError
from app.core.records import LeaseGrant
from app.db.errors import FencingLost
from app.db.pool import Database
from app.db.repos.conversations import ConversationRepo
from app.recorder.recorder import Recorder

TTL_S = 60.0
POLL_S = 0.2


class ConversationBusy(AppError):
    code: ClassVar[str] = "CONVERSATION_BUSY"
    http_status: ClassVar[int] = 409


class ConversationNotFound(AppError):
    code: ClassVar[str] = "CONVERSATION_NOT_FOUND"
    http_status: ClassVar[int] = 404


class LeaseManager:
    def __init__(self, db: Database, recorder: Recorder, clock: Clock) -> None:
        self._db = db
        self._recorder = recorder
        self._clock = clock
        self._repo = ConversationRepo()
        self.owner = f"{os.getpid()}-{secrets.token_hex(4)}"

    async def acquire(self, conversation_id: str, *, wait: Deadline | None = None) -> LeaseGrant:
        """``wait`` None: one try. Otherwise polls until the wait deadline. Raises ConversationBusy."""
        while True:
            async with self._db.tx() as tx:
                grant = await self._repo.try_acquire_lease(tx, conversation_id, self.owner, TTL_S)
            if grant is not None:
                return grant
            if wait is None or not wait.fits(POLL_S):
                raise ConversationBusy("the conversation is busy, try again")
            await self._clock.sleep(POLL_S)

    async def release(self, grant: LeaseGrant) -> None:
        async with self._db.tx() as tx:
            await self._repo.release_lease(tx, grant.conversation_id, grant)

    @contextlib.asynccontextmanager
    async def hold(self, conversation_id: str, *, wait: Deadline | None = None) -> AsyncIterator[LeaseGrant]:
        """The lease for one turn. A lease lost on the way is reported and reads as "busy"."""
        grant = await self.acquire(conversation_id, wait=wait)
        try:
            yield grant
        except FencingLost:
            async with self._db.tx() as tx:
                await self._recorder.raise_alert(
                    tx, AlertKind.LEASE_LOST, {"conversation_id": conversation_id}
                )
            raise ConversationBusy("the conversation is busy, try again") from None
        finally:
            await self.release(grant)
