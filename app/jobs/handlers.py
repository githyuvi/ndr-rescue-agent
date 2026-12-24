"""Handler registration. Each phase adds its kinds to one ``dict[JobKind, Handler]`` for the runner.

Here: write_retry, write_settled and send_message, plus the sweep for unsent messages.
process_inbound, stop_plan, first_contact, ndr_closed, reminder and handover belong to later phases.
"""

from typing import Protocol

from app.core.clock import Clock
from app.core.enums import JobKind, State
from app.core.records import JobRow
from app.db.pool import Database
from app.db.repos.conversations import ConversationRepo
from app.db.repos.messages import MessageRepo
from app.jobs.maintenance import Sweep
from app.jobs.queue import JobQueue
from app.jobs.runner import Handler
from app.outbound.gate import Deferred, OutboundGate, send_job
from app.writeback.executor import WriteBack

_WAITING = (State.WRITING, State.STOPPING)


class WriteSettledListener(Protocol):
    """TurnService (phase 07). It must be safe to call twice and for a result already applied.

    Read the write with app.writeback.reads. Raise app.jobs.queue.Requeue when the lease is busy.
    """

    async def on_write_settled(self, conversation_id: str, write_id: str) -> object: ...


def register_write_handlers(
    handlers: dict[JobKind, Handler],
    *,
    db: Database,
    writeback: WriteBack,
    listener: WriteSettledListener,
) -> None:
    conversations = ConversationRepo()

    async def write_retry(job: JobRow) -> None:
        await writeback.resume(job.write_id)

    async def write_settled(job: JobRow) -> None:
        async with db.tx() as tx:
            conversation = await conversations.get(tx, job.conversation_id)
        if conversation.state in _WAITING:  # guard on fire
            await listener.on_write_settled(job.conversation_id, job.write_id)

    handlers[JobKind.WRITE_RETRY] = write_retry
    handlers[JobKind.WRITE_SETTLED] = write_settled


class SendDeferred(Exception):
    """The provider still cannot take the message: the job backs off and tries again."""


def register_send_handler(handlers: dict[JobKind, Handler], *, gate: OutboundGate) -> None:
    async def send_message(job: JobRow) -> None:
        # the gate returns at once for a message that is no longer queued
        if isinstance(await gate.send(job.message_id), Deferred):
            raise SendDeferred()

    handlers[JobKind.SEND_MESSAGE] = send_message


def stale_send_sweep(db: Database, queue: JobQueue, clock: Clock) -> Sweep:
    """For Maintenance(extra=...): messages queued for over 60 s get a send job (LLD 04 §3.5)."""
    messages = MessageRepo()

    async def sweep() -> None:
        async with db.tx() as tx:
            for message in await messages.stale_queued(tx):
                await queue.enqueue(tx, send_job(message.id, message.conversation_id, clock.now()))

    return sweep
