"""An open transaction. Repositories take one explicitly, so the caller decides what is atomic.

Get one from Database.tx(). Leaving the block commits; an exception rolls back.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any


class Tx:
    def __init__(self, connection: Any) -> None:
        self._connection = connection

    @asynccontextmanager
    async def savepoint(self) -> AsyncIterator[None]:
        """An exception undoes only what the block did. The caller's transaction stays usable."""
        async with self._connection.transaction():
            yield

    async def execute(self, sql: str, *args: Any) -> str:
        return await self._connection.execute(sql, *args)

    async def fetch(self, sql: str, *args: Any) -> list[Any]:
        return await self._connection.fetch(sql, *args)

    async def fetchrow(self, sql: str, *args: Any) -> Any:
        return await self._connection.fetchrow(sql, *args)

    async def fetchval(self, sql: str, *args: Any) -> Any:
        return await self._connection.fetchval(sql, *args)


def affected(command_tag: str) -> int:
    """The row count in a command tag such as 'UPDATE 3'."""
    return int(command_tag.rsplit(" ", 1)[-1])
