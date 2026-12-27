"""Command line tasks: ``python -m app.cli migrate``, ``seed-brands``, ``seed-demo-users`` or
``purge-raw-pii --before YYYY-MM-DD [--apply]``."""

import argparse
import asyncio
import sys
from datetime import date, datetime, time

from app.api.auth import hash_password
from app.config import load_settings
from app.core.clock import IST, SystemClock, today_ist
from app.core.crypto import Crypto
from app.core.errors import AppError, ConfigError
from app.db.migrate import migrate
from app.db.pool import Database, connect_dedicated
from app.db.repos.access import UserRepo
from app.domain.brands import seed_brands
from app.jobs.purge import Purger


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


# Demo-only logins, published in the README. The hackathon needs them in production too (SD-50).
DESK_USERNAMES = ("demo_desk", *(f"demo_desk{n}" for n in range(2, 41)))  # forty desk users (SD-50)
DEMO_USERS = (
    *((username, "demo-desk-only-not-secret", "desk") for username in DESK_USERNAMES),
    ("demo_lead", "demo-lead-only-not-secret", "ops_lead"),
)


async def _seed_demo_users() -> None:
    settings = load_settings()
    db = await Database.connect(settings.require("database_url"))
    try:
        async with db.tx() as tx:
            for username, password, role in DEMO_USERS:
                await UserRepo().upsert(tx, username, hash_password(password), role)
    finally:
        await db.close()
    print(f"demo users: {len(DEMO_USERS)} ({len(DESK_USERNAMES)} desk, 1 ops lead) (demo only)")


async def _purge_raw_pii(before: date, apply: bool) -> None:
    """SD-26. The date is the pilot end plus 30 days (open item R-01), so there is no default."""
    if before > today_ist(SystemClock()):
        raise ConfigError("--before must not be in the future")
    settings = load_settings()
    crypto = Crypto(settings.require("pii_encryption_key"))
    db = await Database.connect(settings.require("database_url"))
    try:
        report = await Purger(db, crypto).run(datetime.combine(before, time(), IST), apply=apply)
    finally:
        await db.close()
    changed = "purged" if apply else "would purge (dry run, nothing was changed; add --apply)"
    print(
        f"{changed}: messages {report.messages}, drafts {report.drafts}, write payloads {report.writes}, "
        f"NDR addresses {report.ndrs}, contacts {report.contacts}, "
        f"unusable feed records {report.parked}; "
        f"stale conversations {report.conversations}, skipped as still in use {report.skipped_busy}"
    )


COMMANDS = {
    "migrate": _migrate,
    "seed-brands": _seed_brands,
    "seed-demo-users": _seed_demo_users,
}


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    for name in sorted(COMMANDS):
        commands.add_parser(name)
    purge = commands.add_parser("purge-raw-pii", help="mask or delete old raw customer data (SD-26)")
    purge.add_argument("--before", type=date.fromisoformat, required=True, help="YYYY-MM-DD, IST")
    purge.add_argument("--apply", action="store_true", help="change the data; without it only count")
    args = parser.parse_args(argv)
    try:
        if args.command == "purge-raw-pii":
            asyncio.run(_purge_raw_pii(args.before, args.apply))
        else:
            asyncio.run(COMMANDS[args.command]())
    except AppError as exc:
        sys.exit(f"error: {exc.message}")


if __name__ == "__main__":
    main()
