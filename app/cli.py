"""Command line tasks: ``python -m app.cli migrate``, ``seed-brands`` or ``seed-demo-users``."""

import argparse
import asyncio
import sys

from app.api.auth import hash_password
from app.config import load_settings
from app.core.errors import AppError, ConfigError
from app.db.migrate import migrate
from app.db.pool import Database, connect_dedicated
from app.db.repos.access import UserRepo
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


# Demo-only logins, published in the README. They are never created in production.
DEMO_USERS = (
    ("demo_desk", "demo-desk-only-not-secret", "desk"),
    ("demo_lead", "demo-lead-only-not-secret", "ops_lead"),
)


async def _seed_demo_users() -> None:
    settings = load_settings()
    if settings.app_env == "production":
        raise ConfigError("seed-demo-users does not run when APP_ENV is production")
    db = await Database.connect(settings.require("database_url"))
    try:
        async with db.tx() as tx:
            for username, password, role in DEMO_USERS:
                await UserRepo().upsert(tx, username, hash_password(password), role)
    finally:
        await db.close()
    print(f"demo users: {', '.join(u[0] for u in DEMO_USERS)} (demo only)")


COMMANDS = {
    "migrate": _migrate,
    "seed-brands": _seed_brands,
    "seed-demo-users": _seed_demo_users,
}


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
