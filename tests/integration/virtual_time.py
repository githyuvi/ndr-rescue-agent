"""Virtual time shared by the code under test, the fake TMS and the database.

A throwaway database gets its own ``now()``, found first on the search path, so real SQL reads the
test's clock. Column defaults were bound when the tables were made, so they still use real time.
"""

import asyncio
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest

from app.db.pool import Database

START = datetime(2026, 12, 24, 6, 0, 10, tzinfo=UTC)  # Thursday, 11:30 IST
TEST_CLOCK_SQL = """
CREATE SCHEMA test_clock;
CREATE TABLE test_clock.t (at timestamptz NOT NULL);
CREATE FUNCTION test_clock.now() RETURNS timestamptz LANGUAGE sql STABLE AS 'SELECT at FROM test_clock.t';
"""


class VirtualClock:
    def __init__(self, connection: asyncpg.Connection) -> None:
        self._connection = connection
        self._now = START
        self._lock = asyncio.Lock()

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return (self._now - START).total_seconds()

    async def sleep(self, seconds: float) -> None:
        async with self._lock:
            self._now += timedelta(seconds=seconds)
            await self._connection.execute("UPDATE test_clock.t SET at = $1", self._now)


@pytest.fixture
async def clock(migrated_url):
    connection = await asyncpg.connect(migrated_url)
    await connection.execute(TEST_CLOCK_SQL)
    await connection.execute("INSERT INTO test_clock.t VALUES ($1)", START)
    name = await connection.fetchval("SELECT current_database()")
    await connection.execute(
        f'ALTER DATABASE "{name}" SET search_path = test_clock, public, pg_catalog'
    )  # new connections only
    try:
        yield VirtualClock(connection)
    finally:
        await connection.close()


@pytest.fixture
async def db(clock, migrated_url):
    database = await Database.connect(migrated_url)
    try:
        yield database
    finally:
        await database.close()
