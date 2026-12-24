"""Command line tasks: ``python -m app.cli migrate`` or ``seed-brands``."""

import argparse
import asyncio
import sys

from app.config import load_settings
from app.core.errors import AppError
from app.db.migrate import migrate
from app.db.pool import Database, connect_dedicated
from app.domain.brands import seed_brands


async def _migrate() -> None:
    connection = await connect_dedicated(load_settings().require("database_url"))
    try:
        applied = await migrate(connection)
    finally:
        await connection.close()
    print(f"migrations: applied {', '.join(applied)}" if applied else "migrations: up to date")


async def _seed_brands() -> None:
    db = await Database.connect(load_settings().require("database_url"))
    try:
        added = await seed_brands(db)
    finally:
        await db.close()
    print(f"brands: added {added}" if added else "brands: up to date")


COMMANDS = {"migrate": _migrate, "seed-brands": _seed_brands}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    parser.add_argument("command", choices=sorted(COMMANDS))
    args = parser.parse_args(argv)
    try:
        asyncio.run(COMMANDS[args.command]())
    except AppError as exc:
        sys.exit(f"error: {exc.message}")


if __name__ == "__main__":
    main()
