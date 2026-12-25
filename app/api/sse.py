"""Server-Sent Events (LLD 10 section 3.7, HLD section 4.5).

One dedicated LISTEN connection feeds two streams: every ops client gets ``rescue_events``; a chat
client gets the ``chat_events`` of its own contact. Payloads carry ids and status only. The hubs live
in the one web process (T18).
"""

import asyncio
import contextlib
import json
import logging
import secrets
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.db.pool import Database
from app.recorder.events import CHAT_EVENTS, RESCUE_EVENTS

log = logging.getLogger(__name__)

RING_SIZE = 1000
CLIENT_QUEUE = 100
HEARTBEAT_S = 20.0
RECONNECT_S = 1.0
READY_TIMEOUT_S = 10.0


class _Client:
    def __init__(self, key: str | None, size: int) -> None:
        self.key = key
        self.queue: asyncio.Queue[str | None] = asyncio.Queue(size)  # None ends the stream

    def end(self, last_frame: str | None = None) -> None:
        """Drop what is waiting, send ``last_frame`` and stop."""
        while not self.queue.empty():
            self.queue.get_nowait()
        if last_frame:
            self.queue.put_nowait(last_frame)
        self.queue.put_nowait(None)


class EventStream:
    """The ring and the clients of one stream. ``key`` limits an event to the clients of that key."""

    def __init__(
        self, *, ring_size: int = RING_SIZE, queue_size: int = CLIENT_QUEUE, heartbeat_s: float = HEARTBEAT_S
    ) -> None:
        self._ring: deque[tuple[int, str | None, str]] = deque(maxlen=ring_size)
        self._queue_size = max(queue_size, 2)  # room for a last frame and the end marker
        self._heartbeat_s = heartbeat_s
        self._clients: set[_Client] = set()
        self._boot_id = secrets.token_hex(4)
        self._n = 0
        self._closed = False

    @property
    def client_count(self) -> int:
        return len(self._clients)

    @property
    def last_id(self) -> str:
        return f"{self._boot_id}-{self._n}"

    def publish(self, data: str, key: str | None = None) -> None:
        self._n += 1
        frame = f"id: {self.last_id}\ndata: {data}\n\n"
        self._ring.append((self._n, key, frame))
        for client in list(self._clients):
            if client.key != key:
                continue
            if client.queue.full():  # too slow: tell it to reload, and drop it
                self._clients.discard(client)
                client.end(self._resync())
            else:
                client.queue.put_nowait(frame)

    def subscribe(self, key: str | None, last_event_id: str | None) -> tuple[list[str], _Client]:
        """The frames to send first, and the client that receives what follows."""
        client = _Client(key, self._queue_size)
        if last_event_id is None:
            first = [f"id: {self.last_id}\n\n"]  # sets the browser's Last-Event-ID, dispatches nothing
        else:
            missed = self._since(last_event_id, key)
            first = [self._resync()] if missed is None else missed
        if self._closed:
            client.end()
        else:
            self._clients.add(client)
        return first, client

    async def frames(self, first: list[str], client: _Client) -> AsyncIterator[str]:
        try:
            yield ":ok\n\n"
            for frame in first:
                yield frame
            while True:
                try:
                    frame = await asyncio.wait_for(client.queue.get(), self._heartbeat_s)
                except TimeoutError:
                    yield ":hb\n\n"
                    continue
                if frame is None:
                    return
                yield frame
        finally:
            self._clients.discard(client)

    def reset(self) -> None:
        """Events may have been lost: a new boot id, and every client reloads."""
        self._boot_id = secrets.token_hex(4)
        self._ring.clear()
        self._n = 0
        for client in list(self._clients):
            client.end(self._resync())
        self._clients.clear()

    def close(self) -> None:
        self._closed = True
        for client in list(self._clients):
            client.end()
        self._clients.clear()

    def _resync(self) -> str:
        return f"id: {self.last_id}\nevent: resync\ndata: {{}}\n\n"

    def _since(self, last_event_id: str, key: str | None) -> list[str] | None:
        """The frames after that id, or None when the gap cannot be replayed."""
        boot, _, number = last_event_id.rpartition("-")
        if boot != self._boot_id or not (number.isascii() and number.isdigit()):
            return None
        seen = int(number)
        oldest = self._ring[0][0] if self._ring else self._n + 1
        if seen > self._n or seen < oldest - 1:
            return None
        return [frame for n, k, frame in self._ring if n > seen and k == key]


class SseHubs:
    """``async with hubs:`` listens; leaving the block ends every stream."""

    def __init__(
        self,
        db: Database,
        *,
        ring_size: int = RING_SIZE,
        queue_size: int = CLIENT_QUEUE,
        heartbeat_s: float = HEARTBEAT_S,
    ) -> None:
        self._db = db
        self.ops = EventStream(ring_size=ring_size, queue_size=queue_size, heartbeat_s=heartbeat_s)
        self.chat = EventStream(ring_size=ring_size, queue_size=queue_size, heartbeat_s=heartbeat_s)
        self._task: asyncio.Task | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self.connection: Any = None  # the LISTEN connection, for tests

    async def __aenter__(self) -> "SseHubs":
        self._loop = asyncio.get_running_loop()
        ready = asyncio.Event()
        self._task = asyncio.create_task(self._listen(ready))
        with contextlib.suppress(TimeoutError):  # the database may be away: streams start later
            await asyncio.wait_for(ready.wait(), READY_TIMEOUT_S)
        return self

    async def __aexit__(self, *exc: object) -> None:
        self.close()
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    def close(self) -> None:
        self.ops.close()
        self.chat.close()

    def close_soon(self) -> None:
        """Safe to call from a signal handler."""
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self.close)

    async def _listen(self, ready: asyncio.Event) -> None:
        connected_before = False
        while True:
            try:
                connection = await self._db.connect_dedicated()
                try:
                    lost = asyncio.Event()
                    connection.add_termination_listener(lambda *_, e=lost: e.set())
                    await connection.add_listener(RESCUE_EVENTS, self._on_rescue)
                    await connection.add_listener(CHAT_EVENTS, self._on_chat)
                    if connected_before:  # anything sent while we were away is gone
                        self.ops.reset()
                        self.chat.reset()
                    connected_before = True
                    self.connection = connection
                    ready.set()
                    await lost.wait()
                    log.warning("sse.listener_lost")
                finally:
                    self.connection = None
                    with contextlib.suppress(Exception):
                        await connection.close(timeout=2)
            except Exception as error:
                log.error("sse.listen_failed", extra={"code": type(error).__name__})
            await asyncio.sleep(RECONNECT_S)

    def _on_rescue(self, connection: Any, pid: int, channel: str, payload: str) -> None:
        self.ops.publish(payload)

    def _on_chat(self, connection: Any, pid: int, channel: str, payload: str) -> None:
        try:
            event = json.loads(payload)
            key = event["contact_key"]
            data = {"conversation_id": event["conversation_id"], "message_id": event["message_id"]}
        except (ValueError, KeyError, TypeError):
            log.error("sse.bad_payload")
            return
        self.chat.publish(json.dumps(data, separators=(",", ":")), key)


def close_on_exit(server: Any, hubs: SseHubs) -> None:
    """Call before ``uvicorn.Server.serve()``: open streams would otherwise hold up its shutdown."""
    original = server.handle_exit

    def handle_exit(sig: int, frame: Any) -> None:
        hubs.close_soon()
        original(sig, frame)

    server.handle_exit = handle_exit


def sse_response(stream: EventStream, key: str | None, last_event_id: str | None) -> StreamingResponse:
    first, client = stream.subscribe(key, last_event_id)
    return StreamingResponse(
        stream.frames(first, client),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


def stream_router(hubs: SseHubs, require_ops: Callable[[Request], Awaitable[Any]]) -> APIRouter:
    router = APIRouter(tags=["Ops stream"])

    @router.get("/api/stream", dependencies=[Depends(require_ops)])
    async def stream(request: Request) -> StreamingResponse:
        return sse_response(hubs.ops, None, request.headers.get("last-event-id"))

    return router
