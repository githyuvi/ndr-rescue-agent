"""Integration suite fixtures: a throwaway PostgreSQL database per test session.

The server is TEST_DATABASE_ADMIN_URL (scripts/test-integration.sh sets it to the project
cluster). DATABASE_URL and .env are never used.
"""

import asyncio
import os
import secrets
from collections.abc import AsyncIterator, Callable, Iterator
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import pytest

from app.db.migrate import migrate
from app.db.pool import Database, connect_dedicated

ADMIN_URL = os.environ.get("TEST_DATABASE_ADMIN_URL", "postgresql://ndr@localhost:5433/postgres")


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--full-simulation", action="store_true", help="ingestion simulation at full size (LLD 03 §3.12)"
    )


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line("markers", "full: runs only with --full-simulation")


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    full = config.getoption("--full-simulation")
    for item in items:
        if full:
            item.add_marker(pytest.mark.timeout(0))  # a day at 20,000 open takes many minutes
        elif item.get_closest_marker("full"):
            item.add_marker(pytest.mark.skip(reason="needs --full-simulation"))


def _execute(sql: str) -> None:
    async def run() -> None:
        connection = await asyncpg.connect(ADMIN_URL, timeout=5)
        try:
            await connection.execute(sql)
        finally:
            await connection.close()

    asyncio.run(run())


@pytest.fixture(scope="session")
def make_database() -> Iterator[Callable[[], str]]:
    """Returns a factory: each call creates an empty database and gives its URL."""
    names: list[str] = []

    def make() -> str:
        name = f"ndr_test_{secrets.token_hex(6)}"
        _execute(f'CREATE DATABASE "{name}"')
        names.append(name)
        return urlunsplit(urlsplit(ADMIN_URL)._replace(path=f"/{name}"))

    yield make
    for name in names:
        _execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture(scope="session")
def database_url(make_database: Callable[[], str]) -> str:
    """One empty database shared by the session."""
    return make_database()


@pytest.fixture
def migrated_url(make_database: Callable[[], str]) -> str:
    """A fresh database with every migration applied, one per test."""
    url = make_database()

    async def run() -> None:
        connection = await connect_dedicated(url)
        try:
            await migrate(connection)
        finally:
            await connection.close()

    asyncio.run(run())
    return url


@pytest.fixture
async def db(migrated_url: str) -> AsyncIterator[Database]:
    database = await Database.connect(migrated_url)
    try:
        yield database
    finally:
        await database.close()
