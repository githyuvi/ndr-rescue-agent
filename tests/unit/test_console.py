"""Ops login, roles, the origin check and console cursors: repositories are faked, nothing runs."""

import contextlib
from datetime import UTC, datetime

import httpx
import pytest
from fastapi import FastAPI

from app.api.auth import OpsAuth, auth_router, hash_password, password_matches
from app.api.brands import brands_router
from app.api.console import BadCursor, IfMatchRequired, decode_cursor, encode_cursor, parse_if_match
from app.api.errors import BadRequest, add_error_handlers
from app.cli import DEMO_USERS, _seed_demo_users
from app.core.errors import ConfigError
from app.db.repos.access import UserRow

PASSWORD = "demo-only-unit-password"
HASH = hash_password(PASSWORD)
LOGIN = {"username": "desk1", "password": PASSWORD}


class Db:
    @contextlib.asynccontextmanager
    async def tx(self):
        yield None


class Users:
    def __init__(self) -> None:
        self.rows = {
            name: UserRow(
                id=i,
                username=name,
                password_hash=HASH,
                role=role,
                disabled=disabled,
                created_at=datetime(2026, 1, 1, tzinfo=UTC),
            )
            for i, (name, role, disabled) in enumerate(
                (("desk1", "desk", False), ("lead", "ops_lead", False), ("gone", "desk", True)), 1
            )
        }

    async def by_username(self, tx, username):
        return self.rows.get(username.lower())


class Sessions:
    def __init__(self, users: Users) -> None:
        self.users, self.rows = users, {}

    async def create_ops(self, tx, token_hash, user_id, expires_at):
        self.rows[token_hash] = (user_id, expires_at)

    async def ops_user_for(self, tx, token_hash, now):
        user_id, expires = self.rows.get(token_hash, (None, None))
        if user_id is None or expires <= now:
            return None
        return next(u for u in self.users.rows.values() if u.id == user_id)

    async def delete_ops(self, tx, token_hash):
        self.rows.pop(token_hash, None)


@pytest.fixture
async def http(clock):
    auth = OpsAuth(Db(), clock)
    auth._users = Users()
    auth._sessions = Sessions(auth._users)
    app = FastAPI()
    add_error_handlers(app)
    app.include_router(auth_router(auth))
    app.include_router(brands_router(db=Db(), brands=None, auth=auth))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="https://test",
        headers={"origin": "https://test"},
    ) as client:
        yield client


def code(response) -> str:
    return response.json()["error"]["code"]


async def test_login_sets_a_strict_cookie_and_logout_ends_it(http) -> None:
    response = await http.post("/api/auth/login", json=LOGIN)
    assert response.status_code == 204
    cookie = response.headers["set-cookie"].lower()
    for flag in ("ndr_session=", "httponly", "secure", "samesite=strict", "path=/", "max-age=43200"):
        assert flag in cookie
    assert (await http.get("/api/auth/me")).json() == {"id": 1, "username": "desk1", "role": "desk"}
    token = http.cookies["ndr_session"]
    assert (await http.post("/api/auth/logout")).status_code == 204
    http.cookies.set("ndr_session", token)
    assert code(await http.get("/api/auth/me")) == "UNAUTHENTICATED"


@pytest.mark.parametrize("username", ["desk1", "nobody", "gone"])
async def test_wrong_unknown_and_disabled_all_look_the_same(http, username) -> None:
    password = "wrong" if username == "desk1" else PASSWORD
    response = await http.post("/api/auth/login", json={"username": username, "password": password})
    assert (response.status_code, code(response)) == (401, "BAD_CREDENTIALS")


async def test_the_sixth_failure_locks_out_for_15_minutes(http, clock) -> None:
    for _ in range(5):
        bad = await http.post("/api/auth/login", json={"username": "DESK1", "password": "wrong"})
        assert bad.status_code == 401
    locked = await http.post("/api/auth/login", json=LOGIN)  # even the right password
    assert (locked.status_code, code(locked)) == (429, "TOO_MANY_ATTEMPTS")
    other = await http.post("/api/auth/login", json={"username": "lead", "password": PASSWORD})
    assert other.status_code == 204
    clock.advance(15 * 60)
    assert (await http.post("/api/auth/login", json=LOGIN)).status_code == 204


@pytest.mark.parametrize("origin", ["https://evil.example", "", "null"])
async def test_a_write_from_another_origin_is_refused(http, origin) -> None:
    response = await http.post("/api/auth/login", json=LOGIN, headers={"origin": origin})
    assert (response.status_code, code(response)) == (403, "BAD_ORIGIN")


async def test_a_forwarded_host_counts_as_ours(http) -> None:
    response = await http.post(
        "/api/auth/login",
        json=LOGIN,
        headers={"origin": "https://demo.example", "x-forwarded-host": "demo.example"},
    )
    assert response.status_code == 204


async def test_a_desk_user_cannot_change_a_brand(http) -> None:
    await http.post("/api/auth/login", json=LOGIN)
    response = await http.put("/api/brands/Plum", json={"tone": "warm"})
    assert (response.status_code, code(response)) == (403, "FORBIDDEN")
    http.cookies.clear()
    assert (await http.put("/api/brands/Plum", json={"tone": "warm"})).status_code == 401


def test_cursor_round_trip_and_bad_cursors() -> None:
    at = datetime(2026, 12, 24, 6, 0, 1, 123456, tzinfo=UTC)
    assert decode_cursor(encode_cursor(at, "01ABC")) == (at, "01ABC")
    for bad in ("", "!!!", "bm9waXBl", encode_cursor(at.replace(tzinfo=None), "x")):
        with pytest.raises(BadCursor):
            decode_cursor(bad)


def test_if_match() -> None:
    assert parse_if_match("3") == parse_if_match('"3"') == parse_if_match('W/"3"') == 3
    with pytest.raises(IfMatchRequired):
        parse_if_match(None)
    for bad in ("x", "-1", "9999999999999"):
        with pytest.raises(BadRequest):
            parse_if_match(bad)


def test_demo_passwords_hash_with_argon2id() -> None:
    assert HASH.startswith("$argon2id$") and password_matches(HASH, PASSWORD)
    assert not password_matches("not-a-hash", PASSWORD)
    assert [(u[0], u[2]) for u in DEMO_USERS] == [("demo_desk", "desk"), ("demo_lead", "ops_lead")]


async def test_demo_users_are_refused_in_production(monkeypatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ConfigError):
        await _seed_demo_users()
