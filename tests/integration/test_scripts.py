"""setup.sh and server.sh against a temporary env file, cluster and port.

The developer's .env, cluster and database are never touched.
"""

import asyncio
import os
import shutil
import socket
import subprocess
import tempfile
from pathlib import Path

import asyncpg
import pytest

ROOT = Path(__file__).resolve().parents[2]
PG_BIN = Path(os.environ.get("PG_BIN", "/opt/homebrew/opt/postgresql@18/bin"))

pytestmark = pytest.mark.skipif(not (PG_BIN / "initdb").exists(), reason="PostgreSQL 18 binaries not found")


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("localhost", 0))
        return sock.getsockname()[1]


@pytest.fixture
def sandbox():
    base = Path(tempfile.mkdtemp(prefix="ndr-setup-"))
    env = dict(
        os.environ,
        NDR_ENV_FILE=str(base / ".env"),
        NDR_PGDATA=str(base / "pgdata"),
        NDR_PGPORT=str(free_port()),
        NDR_SKIP_SYNC="1",
    )
    yield base, env
    subprocess.run([PG_BIN / "pg_ctl", "-D", base / "pgdata", "-m", "immediate", "stop"], capture_output=True)
    shutil.rmtree(base, ignore_errors=True)


def run(env: dict, *command: str) -> str:
    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
    assert result.returncode == 0, result.stdout + result.stderr
    return result.stdout


def env_values(path: Path) -> dict[str, str]:
    lines = path.read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


async def check_database(url: str, sql: str):
    connection = await asyncpg.connect(url, timeout=5)
    try:
        return await connection.fetchval(sql)
    finally:
        await connection.close()


def test_setup_twice_changes_nothing_the_second_time(sandbox):
    base, env = sandbox
    env_file = base / ".env"

    first = run(env, "scripts/setup.sh")
    values = env_values(env_file)
    assert values["DATABASE_URL"] == f"postgresql://ndr@localhost:{env['NDR_PGPORT']}/ndr_rescue"
    assert values["PII_ENCRYPTION_KEY"] not in first
    assert env_file.stat().st_mode & 0o777 == 0o600
    url = values["DATABASE_URL"]
    assert asyncio.run(check_database(url, "show server_version")).startswith("18.")
    asyncio.run(check_database(url, "create table keep_me (x int)"))
    content = env_file.read_bytes()

    second = run(env, "scripts/setup.sh")
    assert env_file.read_bytes() == content
    assert "env: nothing to fill" in second
    assert "new cluster" not in second and "created" not in second
    assert asyncio.run(check_database(url, "select to_regclass('keep_me')::text")) == "keep_me"


def test_server_script_handles_missing_entry_points(sandbox):
    _, env = sandbox
    run(env, "scripts/setup.sh")
    for action in ("status", "start", "stop"):
        output = run(env, "scripts/server.sh", action)
        for name in ("web", "worker"):
            if not (ROOT / "app" / f"{name}.py").exists():
                assert f"{name}: " in output
    assert "postgres: stopped" in run(env, "scripts/server.sh", "stop", "--db")
    assert "postgres: stopped" in run(env, "scripts/server.sh", "status")
