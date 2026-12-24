"""Inbound messages and delivery receipts (LLD 09 §3.4, §3.5).

It writes only columns that are not conversation state, so it needs no lease (I4).
"""

from collections.abc import Sequence
from datetime import datetime

from app.core.clock import Clock
from app.core.enums import JobKind, Priority, Source, TimelineType
from app.core.errors import AppError
from app.core.ids import new_ulid
from app.core.records import MessageRow, NewInbound, NewJob
from app.db.errors import NotFound
from app.db.pool import Database
from app.db.repos.contacts import ContactRepo
from app.db.repos.conversations import ConversationRepo
from app.db.repos.messages import MessageRepo
from app.db.repos.outbound import OutboundRepo, SendContext
from app.db.tx import Tx
from app.jobs.queue import JobQueue
from app.recorder.events import MessageCreated
from app.recorder.recorder import Recorder
from app.understanding.rules import Lexicons, Rules

from .eval import EVAL
from .port import InboundMessage


class ClientMessageIdReused(AppError):
    code = "BAD_REQUEST"
    http_status = 400


class InboundRouter:
    def __init__(
        self,
        db: Database,
        recorder: Recorder,
        jobs: JobQueue,
        clock: Clock,
        contacts: ContactRepo,
        rules: Rules | None = None,
    ) -> None:
        self._db = db
        self._recorder = recorder
        self._jobs = jobs
        self._clock = clock
        self._contacts = contacts
        self._rules = rules or Rules(Lexicons.load())
        self._messages = MessageRepo()
        self._conversations = ConversationRepo()
        self._outbound = OutboundRepo()

    async def accept(self, msg: InboundMessage) -> str:
        """Store one customer message and return its id. A double submit returns the first id.

        An exact STOP suppresses the contact in the same transaction (D6). Raises NotFound when the
        conversation does not exist on this channel.
        """
        async with self._db.tx() as tx:
            context = await self._outbound.context(tx, msg.conversation_id)
            if context.channel != msg.channel:
                raise NotFound("conversation not found")
            row = await self._messages.insert_inbound(
                tx,
                NewInbound(
                    id=new_ulid(),
                    conversation_id=msg.conversation_id,
                    channel=msg.channel,
                    external_id=msg.client_message_id,
                    text=msg.text,
                ),
            )
            if row is None:
                first = await self._messages.get_by_external_id(tx, msg.channel, msg.client_message_id)
                if first is None or first.conversation_id != msg.conversation_id:
                    raise ClientMessageIdReused("client message id already used")
                return first.id
            await self._conversations.record_inbound_at(tx, msg.conversation_id, msg.sent_at)
            if self._rules.is_exact_stop(msg.text):
                await self._contacts.set_opted_out(tx, context.contact_id)
            if msg.channel != EVAL:  # an eval turn runs inline (LLD 10 §3.9)
                await self._jobs.enqueue(
                    tx,
                    NewJob(
                        kind=JobKind.PROCESS_INBOUND,
                        priority=Priority.P0,
                        due_at=self._clock.now(),
                        conversation_id=msg.conversation_id,
                        message_id=row.id,
                        dedupe_key=f"inbound:{row.id}",
                    ),
                )
            await self._timeline(tx, context, TimelineType.MESSAGE_IN, {"message_id": row.id})
            await self._recorder.notify(
                tx, MessageCreated(conversation_id=msg.conversation_id, message_id=row.id)
            )
        return row.id

    async def mark_delivered(self, conversation_id: str, message_ids: Sequence[str], at: datetime) -> None:
        """The customer's chat screen fetched these messages."""
        async with self._db.tx() as tx:
            changed = await self._messages.mark_delivered(tx, conversation_id, message_ids, at)
            await self._delivered(tx, conversation_id, changed, "delivered", at)

    async def mark_read(self, conversation_id: str, up_to_message_id: str, at: datetime) -> None:
        """The thread was on screen: everything up to this message is read."""
        async with self._db.tx() as tx:
            changed = await self._messages.mark_read(tx, conversation_id, up_to_message_id, at)
            await self._delivered(tx, conversation_id, changed, "read", at)

    async def take_pickup(self, conversation_id: str) -> list[MessageRow]:
        """Eval only: the replies waiting for the grader, in send order, now delivered."""
        async with self._db.tx() as tx:
            rows = await self._messages.take_awaiting_pickup(tx, conversation_id)
            await self._delivered(tx, conversation_id, rows, "delivered", self._clock.now())
        return rows

    async def _delivered(
        self, tx: Tx, conversation_id: str, rows: list[MessageRow], status: str, at: datetime
    ) -> None:
        if not rows:
            return
        context = await self._outbound.context(tx, conversation_id)
        if any(row.kind == "opener" for row in rows):  # first contact (SD-23); only the first call counts
            await self._conversations.set_first_contact_at(tx, conversation_id, at)
        for row in rows:
            await self._timeline(
                tx, context, TimelineType.MESSAGE_DELIVERY, {"message_id": row.id, "status": status}
            )

    async def _timeline(
        self, tx: Tx, context: SendContext, type: TimelineType, details: dict[str, str]
    ) -> None:
        await self._recorder.timeline(
            tx,
            tenant_ref=context.tenant_ref,
            awb=context.awb,
            ndr_id=context.ndr_id,
            conversation_id=context.conversation_id,
            type=type,
            source=Source.SYSTEM,
            details=details,
        )
