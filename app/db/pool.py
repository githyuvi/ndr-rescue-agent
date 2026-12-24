"""The asyncpg pool and the dedicated connections (LLD README section 7)."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg
from pydantic import SecretStr

from app.db.errors import DatabaseUnavailable
from app.db.tx import Tx

POOL_SIZE = 10
_UNAVAILABLE = (OSError, TimeoutError, asyncpg.PostgresConnectionError, asyncpg.CannotConnectNowError)


async def _init(connection: asyncpg.Connection) -> None:
    await connection.set_type_codec("jsonb", schema="pg_catalog", encoder=json.dumps, decoder=json.loads)


def _dsn(url: SecretStr | str) -> str:
    return url.get_secret_value() if isinstance(url, SecretStr) else url


async def connect_dedicated(url: SecretStr | str) -> asyncpg.Connection:
    """A connection outside the pool, for LISTEN, advisory locks and migrations. The caller closes it."""
    try:
        connection = await asyncpg.connect(_dsn(url), timeout=10, server_settings={"timezone": "UTC"})
    except _UNAVAILABLE:
        raise DatabaseUnavailable("database unavailable") from None
    await _init(connection)
    return connection


class Database:
    def __init__(self, pool: asyncpg.Pool, url: str) -> None:
        self._pool = pool
        self._url = url

    @classmethod
    async def connect(
        cls, url: SecretStr | str, *, min_size: int = 1, max_size: int = POOL_SIZE
    ) -> "Database":
        try:
            pool = await asyncpg.create_pool(
                _dsn(url),
                min_size=min_size,
                max_size=max_size,
                timeout=10,
                command_timeout=30,
                init=_init,
                server_settings={"timezone": "UTC"},
            )
        except _UNAVAILABLE:
            raise DatabaseUnavailable("database unavailable") from None
        return cls(pool, _dsn(url))

    @asynccontextmanager
    async def tx(self) -> AsyncIterator[Tx]:
        try:
            connection = await self._pool.acquire(timeout=10)
        except _UNAVAILABLE:
            raise DatabaseUnavailable("database unavailable") from None
        try:
            async with connection.transaction():
                yield Tx(connection)
        except asyncpg.PostgresConnectionError:
            raise DatabaseUnavailable("database unavailable") from None
        finally:
            await self._pool.release(connection)

    async def connect_dedicated(self) -> asyncpg.Connection:
        return await connect_dedicated(self._url)

    async def close(self) -> None:
        await self._pool.close()
