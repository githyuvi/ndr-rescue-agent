"""The customer web chat (LLD 10 sections 3.2 and 3.5, SD-16).

Sign-in is by phone number only, by the project owner's decision (SD-16). A session covers our own
TMS tenant. Another customer's thread is always a 404, so its existence is not revealed.
"""

import hashlib
import re
import secrets
from datetime import datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.api.errors import BadRequest
from app.api.sse import SseHubs, sse_response
from app.channels.inbound import InboundRouter
from app.channels.port import InboundMessage
from app.channels.webchat import WEBCHAT, contact_key
from app.config import Settings
from app.core.clock import Clock
from app.core.crypto import Crypto, normalise_phone
from app.core.errors import AppError
from app.core.ids import tenant_ref_for
from app.db.pool import Database
from app.db.repos.access import CustomerSessionRow, SessionRepo
from app.db.repos.chat import ChatRepo, ThreadRow
from app.db.repos.messages import MessageRepo

CHAT_COOKIE = "ndr_chat"
SESSION_TTL = timedelta(days=7)
PAGE_SIZE = 100


class Unauthenticated(AppError):
    code = "UNAUTHENTICATED"
    http_status = 401


class BadPhone(AppError):
    code = "BAD_PHONE"
    http_status = 422


class ThreadNotFound(AppError):
    code = "THREAD_NOT_FOUND"
    http_status = 404


class _Body(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)


class ChatLoginRequest(_Body):
    phone: str = Field(max_length=20)


class ChatSend(_Body):
    client_message_id: UUID
    text: str = Field(min_length=1, max_length=2000)


class ChatRead(_Body):
    up_to_message_id: str = Field(max_length=64)


class ChatMessage(BaseModel):
    id: str
    mine: bool  # written by the customer
    from_desk: bool = False  # written by a desk user, not the agent
    text: str
    at: datetime


class MessagePage(BaseModel):
    items: list[ChatMessage]
    next_cursor: str | None


def chat_phone(raw: str) -> str:
    """``91`` and ten digits of an Indian mobile. Raises BadPhone."""
    try:
        phone = normalise_phone(raw)
    except ValueError:
        phone = ""
    if not re.fullmatch(r"91[6-9]\d{9}", phone):
        raise BadPhone("enter a 10-digit mobile number")
    return phone


def token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


class ChatService:
    def __init__(
        self, db: Database, settings: Settings, crypto: Crypto, clock: Clock, inbound: InboundRouter
    ) -> None:
        self._db = db
        self._settings = settings
        self._crypto = crypto
        self._clock = clock
        self._inbound = inbound
        self._sessions = SessionRepo()
        self._chat = ChatRepo()
        self._messages = MessageRepo()

    async def login(self, phone: str) -> str:
        """The new session token. A number with no conversations may sign in."""
        phone_hash = self._crypto.lookup_hash(chat_phone(phone))
        tenant = tenant_ref_for(self._settings.require("tms_api_key"))
        token = secrets.token_urlsafe(32)
        async with self._db.tx() as tx:
            await self._sessions.create_customer(
                tx, token_hash(token), tenant, phone_hash, self._clock.now() + SESSION_TTL
            )
        return token

    async def session(self, token: str | None) -> CustomerSessionRow:
        row = None
        if token:
            async with self._db.tx() as tx:
                row = await self._sessions.customer_for(tx, token_hash(token), self._clock.now())
        if row is None:
            raise Unauthenticated("sign in again")
        return row

    async def logout(self, token: str) -> None:
        async with self._db.tx() as tx:
            await self._sessions.delete_customer(tx, token_hash(token))

    async def threads(self, who: CustomerSessionRow) -> list[ThreadRow]:
        async with self._db.tx() as tx:
            return await self._chat.threads(tx, who.tenant_ref, who.phone_hash)

    async def messages(self, who: CustomerSessionRow, thread: str, after: str | None) -> MessagePage:
        """Fetching delivers them: the opener's first fetch is first contact (SD-23)."""
        await self._own(who, thread)
        async with self._db.tx() as tx:
            rows = await self._messages.list_visible(tx, thread, after=after, limit=PAGE_SIZE)
        outbound = [m.id for m in rows if m.direction == "out" and m.delivery == "sent"]
        if outbound:
            await self._inbound.mark_delivered(thread, outbound, self._clock.now())
        return MessagePage(
            items=[
                ChatMessage(
                    id=m.id,
                    mine=m.direction == "in",
                    from_desk=m.author == "human",
                    text=m.text or "",
                    at=m.created_at,
                )
                for m in rows
            ],
            next_cursor=rows[-1].id if len(rows) == PAGE_SIZE else None,
        )

    async def send(self, who: CustomerSessionRow, thread: str, body: ChatSend) -> str:
        await self._own(who, thread)
        if not body.text.strip() or "\x00" in body.text:
            raise BadRequest("the message is empty or unreadable")
        return await self._inbound.accept(
            InboundMessage(WEBCHAT, thread, str(body.client_message_id), body.text, self._clock.now())
        )

    async def read(self, who: CustomerSessionRow, thread: str, up_to: str) -> None:
        await self._own(who, thread)
        await self._inbound.mark_read(thread, up_to, self._clock.now())

    async def _own(self, who: CustomerSessionRow, thread: str) -> None:
        async with self._db.tx() as tx:
            if "\x00" in thread or not await self._chat.owns(tx, thread, who.tenant_ref, who.phone_hash):
                raise ThreadNotFound("thread not found")


def chat_router(
    db: Database,
    settings: Settings,
    crypto: Crypto,
    clock: Clock,
    inbound: InboundRouter,
    hubs: SseHubs,
) -> APIRouter:
    """Cross-site requests are stopped by the SameSite=Strict cookie: no origin check here (§3.3)."""
    service = ChatService(db, settings, crypto, clock, inbound)
    router = APIRouter(prefix="/api/chat", tags=["Chat"])
    cookie = {"httponly": True, "secure": True, "samesite": "strict", "path": "/"}

    async def customer(request: Request) -> CustomerSessionRow:
        return await service.session(request.cookies.get(CHAT_COOKIE))

    Who = Annotated[CustomerSessionRow, Depends(customer)]

    @router.post("/login", status_code=204)
    async def login(body: ChatLoginRequest) -> Response:
        response = Response(status_code=204)
        token = await service.login(body.phone)
        response.set_cookie(CHAT_COOKIE, token, max_age=int(SESSION_TTL.total_seconds()), **cookie)
        return response

    @router.post("/logout", status_code=204, dependencies=[Depends(customer)])
    async def logout(request: Request) -> Response:
        await service.logout(request.cookies[CHAT_COOKIE])
        response = Response(status_code=204)
        response.delete_cookie(CHAT_COOKIE, **cookie)
        return response

    @router.get("/threads")
    async def threads(who: Who) -> list[ThreadRow]:
        return await service.threads(who)

    @router.get("/threads/{thread}/messages")
    async def messages(
        thread: str, who: Who, after: str | None = None
    ) -> MessagePage:
        return await service.messages(who, thread, after)

    @router.post("/threads/{thread}/messages", status_code=202)
    async def send(
        thread: str, body: ChatSend, who: Who
    ) -> dict[str, str]:
        return {"message_id": await service.send(who, thread, body)}

    @router.post("/threads/{thread}/read", status_code=204)
    async def read(thread: str, body: ChatRead, who: Who) -> Response:
        await service.read(who, thread, body.up_to_message_id)
        return Response(status_code=204)

    @router.get("/stream")
    async def stream(request: Request, who: Who) -> StreamingResponse:
        return sse_response(
            hubs.chat, contact_key(who.phone_hash), request.headers.get("last-event-id")
        )

    return router
