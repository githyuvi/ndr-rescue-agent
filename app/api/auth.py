"""Ops login, sessions, roles and the origin check (LLD 10 §3.1, §3.3).

The cookie holds 32 random bytes; the database holds only their sha256. Failed logins are not
limited: no lockout for the hackathon (SD-56).
"""

import asyncio
import hashlib
import secrets
from datetime import timedelta
from typing import Annotated, ClassVar, Literal
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.core.clock import Clock
from app.core.errors import AppError
from app.db.pool import Database
from app.db.repos.access import SessionRepo, UserRepo

OPS_COOKIE = "ndr_session"
SESSION_TTL = timedelta(hours=12)

_hasher = PasswordHasher()  # argon2id
# verified for unknown users, so that they cost as much time as known ones
_DUMMY_HASH = _hasher.hash("no-such-user")


class BadCredentials(AppError):
    code: ClassVar[str] = "BAD_CREDENTIALS"
    http_status: ClassVar[int] = 401


class Unauthenticated(AppError):
    code: ClassVar[str] = "UNAUTHENTICATED"
    http_status: ClassVar[int] = 401


class BadOrigin(AppError):
    code: ClassVar[str] = "BAD_ORIGIN"
    http_status: ClassVar[int] = 403


class Forbidden(AppError):
    code: ClassVar[str] = "FORBIDDEN"
    http_status: ClassVar[int] = 403


class OpsUser(BaseModel):
    model_config = ConfigDict(frozen=True)
    id: int
    username: str
    role: Literal["desk", "ops_lead"]


class LoginRequest(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    username: str = Field(min_length=1, max_length=64)
    password: SecretStr = Field(max_length=256)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def password_matches(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (Argon2Error, InvalidHashError):
        return False


async def check_origin(request: Request) -> None:
    """A console write must come from our own pages: the Origin header's host must be ours."""
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    origin = urlsplit(request.headers.get("origin") or "").netloc.lower()
    ours = {request.headers.get(name, "").lower() for name in ("host", "x-forwarded-host")}
    if not origin or origin not in ours:
        raise BadOrigin("the request did not come from this site")


def _token_hash(token: str) -> bytes:
    return hashlib.sha256(token.encode()).digest()


class OpsAuth:
    def __init__(self, db: Database, clock: Clock) -> None:
        self._db = db
        self._clock = clock
        self._users = UserRepo()
        self._sessions = SessionRepo()

    async def login(self, username: str, password: str) -> str:
        """The new session token. Failed attempts are not counted (SD-56)."""
        now = self._clock.now()
        async with self._db.tx() as tx:
            user = await self._users.by_username(tx, username)
        stored = user.password_hash if user else _DUMMY_HASH
        ok = await asyncio.to_thread(password_matches, stored, password)
        if not ok or user is None or user.disabled:
            raise BadCredentials("wrong username or password")
        token = secrets.token_urlsafe(32)
        async with self._db.tx() as tx:
            await self._sessions.create_ops(tx, _token_hash(token), user.id, now + SESSION_TTL)
        return token

    async def logout(self, token: str) -> None:
        async with self._db.tx() as tx:
            await self._sessions.delete_ops(tx, _token_hash(token))

    async def require_ops(self, request: Request) -> OpsUser:
        """FastAPI dependency: the signed-in ops user, or 401."""
        token = request.cookies.get(OPS_COOKIE)
        if token:
            async with self._db.tx() as tx:
                user = await self._sessions.ops_user_for(tx, _token_hash(token), self._clock.now())
            if user is not None:
                return OpsUser(id=user.id, username=user.username, role=user.role)
        raise Unauthenticated("sign in first")


def auth_router(auth: OpsAuth) -> APIRouter:
    router = APIRouter(prefix="/api/auth", tags=["Ops auth"], dependencies=[Depends(check_origin)])
    signed_in = Annotated[OpsUser, Depends(auth.require_ops)]

    @router.post("/login", status_code=204)
    async def login(body: LoginRequest) -> Response:
        token = await auth.login(body.username, body.password.get_secret_value())
        response = Response(status_code=204)
        response.set_cookie(
            OPS_COOKIE,
            token,
            max_age=int(SESSION_TTL.total_seconds()),
            httponly=True,
            secure=True,
            samesite="strict",
            path="/",
        )
        return response

    @router.post("/logout", status_code=204, dependencies=[Depends(auth.require_ops)])
    async def logout(request: Request) -> Response:
        await auth.logout(request.cookies[OPS_COOKIE])
        response = Response(status_code=204)
        response.delete_cookie(OPS_COOKIE, path="/", httponly=True, secure=True, samesite="strict")
        return response

    @router.get("/me")
    async def me(user: signed_in) -> OpsUser:
        return user

    return router
