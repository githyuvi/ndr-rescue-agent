"""Apply the numbered SQL files in app/db/migrations (LLD README section 7, L2)."""

import re
from pathlib import Path
from typing import Any

MIGRATIONS = Path(__file__).parent / "migrations"
_NAME = re.compile(r"(\d{4})_[a-z0-9_]+\.sql")


def migration_files(directory: Path = MIGRATIONS) -> list[tuple[str, Path]]:
    """``(version, path)`` in order. A badly named or repeated number is an error."""
    found: dict[str, Path] = {}
    for path in sorted(directory.glob("*.sql")):
        match = _NAME.fullmatch(path.name)
        if not match or match[1] in found:
            raise ValueError(f"bad or repeated migration file name: {path.name}")
        found[match[1]] = path
    return list(found.items())


def latest_version(directory: Path = MIGRATIONS) -> str | None:
    """The newest version shipped, for /readyz."""
    files = migration_files(directory)
    return files[-1][0] if files else None


async def applied_versions(db: Any) -> set[str]:
    """``db`` is a connection or a Tx."""
    if not await db.fetchval("SELECT to_regclass('schema_migrations') IS NOT NULL"):
        return set()
    return {row["version"] for row in await db.fetch("SELECT version FROM schema_migrations")}


async def migrate(connection: Any, directory: Path = MIGRATIONS) -> list[str]:
    """Apply what is missing, each file in its own transaction. Returns the versions applied now.

    An advisory lock makes concurrent runs wait for each other.
    """
    await connection.execute("SELECT pg_advisory_lock(hashtext('ndr-migrate'))")
    try:
        done = await applied_versions(connection)
        applied = []
        for version, path in migration_files(directory):
            if version in done:
                continue
            async with connection.transaction():
                await connection.execute(path.read_text(encoding="utf-8"))
                await connection.execute("INSERT INTO schema_migrations (version) VALUES ($1)", version)
            applied.append(version)
        return applied
    finally:
        await connection.execute("SELECT pg_advisory_unlock(hashtext('ndr-migrate'))")
