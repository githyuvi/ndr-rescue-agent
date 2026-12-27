"""Virtual time shared by the application, the fake TMS and the database of a run.

The throwaway database gets its own ``now()``, found first on the search path, so job due times
follow the harness. A fixed Monday keeps "day after tomorrow" off a Sunday whenever it is run.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import asyncpg

START = datetime(2026, 12, 28, 3, 30, tzinfo=UTC)  # Monday, 09:00 IST
_SQL = """
CREATE SCHEMA g1_clock;
CREATE TABLE g1_clock.t (at timestamptz NOT NULL);
CREATE FUNCTION g1_clock.now() RETURNS timestamptz LANGUAGE sql STABLE AS 'SELECT at FROM g1_clock.t';
"""


class VirtualClock:
    def __init__(self, connection: asyncpg.Connection, start: datetime) -> None:
        self._connection = connection
        self._start = self._now = start

    @classmethod
    async def install(cls, url: str, start: datetime = START) -> "VirtualClock":
        """Call before the pool is opened: only new connections see the search path."""
        connection = await asyncpg.connect(url)
        await connection.execute(_SQL)
        await connection.execute("INSERT INTO g1_clock.t VALUES ($1)", start)
        name = await connection.fetchval("SELECT current_database()")
        await connection.execute(f'ALTER DATABASE "{name}" SET search_path = g1_clock, public, pg_catalog')
        return cls(connection, start)

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return (self._now - self._start).total_seconds()

    async def set(self, at: datetime) -> None:
        self._now = at
        await self._connection.execute("UPDATE g1_clock.t SET at = $1", at)

    async def sleep(self, seconds: float) -> None:
        await self.set(self._now + timedelta(seconds=seconds))
        await asyncio.sleep(0)

    async def close(self) -> None:
        await self._connection.close()
