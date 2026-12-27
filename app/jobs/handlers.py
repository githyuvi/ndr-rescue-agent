"""Handler registration. Each phase adds its kinds to one ``dict[JobKind, Handler]`` for the runner.

Here: write_retry, write_settled and send_message, plus the sweep for unsent messages, and the kinds
that run a conversation turn: process_inbound, stop_plan, first_contact, ndr_closed, reminder, handover.
"""

import logging
from typing import Protocol

from app.conversation.lease import ConversationBusy
from app.conversation.turn_service import TurnService
from app.core.clock import Clock
from app.core.deadline import Deadline
from app.core.enums import JobKind, State
from app.core.records import JobRow
from app.db.pool import Database
from app.db.repos.conversations import ConversationRepo
from app.db.repos.jobs import JobRepo
from app.db.repos.messages import MessageRepo
from app.jobs.maintenance import Sweep
from app.jobs.queue import JobQueue, Requeue
from app.jobs.runner import Handler
from app.outbound.gate import Deferred, OutboundGate, send_job
from app.recorder.events import MessageCreated
from app.recorder.recorder import Recorder
from app.writeback.executor import WriteBack

log = logging.getLogger(__name__)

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


MAX_SEND_ROUNDS = 3  # send jobs of SEND_ATTEMPTS each before a message is given up


def stale_send_sweep(
    db: Database, queue: JobQueue, clock: Clock, *, recorder: Recorder | None = None
) -> Sweep:
    """For Maintenance(extra=...): messages queued for over 60 s get a send job (LLD 04 §3.5).

    After MAX_SEND_ROUNDS dead jobs the message is marked failed instead, so it cannot go round
    for ever. With a ``recorder`` the console hears of it.
    """
    messages = MessageRepo()
    jobs = JobRepo()

    async def sweep() -> None:
        async with db.tx() as tx:
            for message in await messages.stale_queued(tx):
                job = send_job(message.id, message.conversation_id, clock.now())
                if await jobs.count_dead(tx, job.dedupe_key) < MAX_SEND_ROUNDS:
                    await queue.enqueue(tx, job)
                elif await messages.mark_failed(tx, message.id, "retries_exhausted"):
                    log.error("job.send_given_up", extra={"message_id": message.id})
                    if recorder is not None:
                        await recorder.notify(
                            tx,
                            MessageCreated(conversation_id=message.conversation_id, message_id=message.id),
                        )

    return sweep


TURN_BUDGET_S = 60.0  # below the runner's handler timeout
BUSY_DELAY_S = 1.0
STOP_DELAY_S = 30.0


def register_conversation_handlers(
    handlers: dict[JobKind, Handler], *, turns: TurnService, clock: Clock
) -> None:
    """Each job runs one TurnService entry point. A busy lease only puts the job back."""

    def on(kind: JobKind, run) -> None:
        async def handle(job: JobRow) -> None:
            try:
                await run(job)
            except ConversationBusy:
                raise Requeue(BUSY_DELAY_S) from None

        handlers[kind] = handle

    def deadline() -> Deadline:
        return Deadline.after(clock, TURN_BUDGET_S)

    async def stop_plan(job: JobRow) -> None:
        result = await turns.advance_stop_plan(job.conversation_id, deadline=deadline())
        if result.state_after is State.STOPPING:  # the opt-out is still in flight
            raise Requeue(STOP_DELAY_S)

    on(
        JobKind.PROCESS_INBOUND,
        lambda job: turns.handle_inbound(job.conversation_id, job.message_id, deadline=deadline()),
    )
    on(JobKind.STOP_PLAN, stop_plan)
    on(JobKind.FIRST_CONTACT, lambda job: turns.start(job.conversation_id, deadline=deadline()))
    on(JobKind.NDR_CLOSED, lambda job: turns.on_ndr_closed(job.conversation_id))
    on(JobKind.REMINDER, lambda job: turns.on_timer(job.conversation_id, "reminder", job.message_id))
    on(JobKind.HANDOVER, lambda job: turns.on_timer(job.conversation_id, "handover", job.message_id))
