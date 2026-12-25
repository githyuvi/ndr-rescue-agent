"""setup.sh and server.sh against a temporary env file, cluster and port.

The developer's .env, cluster and database are never touched.
"""

import asyncio
import os
import shutil
import socket
import subprocess
import tempfile
import time
from pathlib import Path

import asyncpg
import httpx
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
        NDR_RUN_DIR=str(base / "run"),  # never the developer's own pid files
        NDR_LOG_DIR=str(base / "logs"),
    )
    yield base, env
    subprocess.run([PG_BIN / "pg_ctl", "-D", base / "pgdata", "-m", "immediate", "stop"], capture_output=True)
    shutil.rmtree(base, ignore_errors=True)


def run(env: dict, *command: str) -> str:
    result = subprocess.run(
        command, cwd=ROOT, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=90
    )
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


def test_fresh_flags_delete_only_after_a_yes(sandbox):
    base, env = sandbox
    env_file = base / ".env"
    run(env, "scripts/setup.sh")
    values = env_values(env_file)
    url = values["DATABASE_URL"]
    asyncio.run(check_database(url, "create table keep_me (x int)"))
    env_file.write_text(env_file.read_text() + "TMS_API_KEY=fake-demo-key\n")

    refused = subprocess.run(
        ["scripts/setup.sh", "--fresh-db"], cwd=ROOT, env=env, input="n\n", capture_output=True, text=True
    )
    assert refused.returncode != 0 and "nothing deleted" in refused.stderr

    def setup(*flags: str) -> None:
        result = subprocess.run(
            ["scripts/setup.sh", *flags], cwd=ROOT, env=env, input="y\n", capture_output=True, text=True
        )
        assert result.returncode == 0, result.stdout + result.stderr

    setup("--fresh-env")  # the database stays, so its key stays
    renewed = env_values(env_file)
    assert renewed["PII_ENCRYPTION_KEY"] == values["PII_ENCRYPTION_KEY"]
    assert renewed["TMS_API_KEY"] == "your-tms-api-key-here"
    assert not Path(f"{env_file}.old").exists()
    assert asyncio.run(check_database(url, "select to_regclass('keep_me')::text")) == "keep_me"

    setup("--fresh-db", "--fresh-env")
    assert env_values(env_file)["PII_ENCRYPTION_KEY"] != values["PII_ENCRYPTION_KEY"]
    assert asyncio.run(check_database(url, "select to_regclass('keep_me')::text")) is None


def test_server_script_starts_the_web_process_and_skips_what_is_not_built(sandbox):
    base, env = sandbox
    run(env, "scripts/setup.sh")
    port = free_port()
    env |= {
        "WEB_PORT": str(port),
        "TMS_BASE_URL": "http://127.0.0.1:9",  # nothing is called at start-up
        "LLM_API_KEY": "fake-llm-key-for-tests",
        "EVAL_HOOKS_ENABLED": "false",
    }
    try:
        started = run(env, "scripts/server.sh", "start")
        assert "web: started" in started
        if not (ROOT / "app" / "worker.py").exists():
            assert "worker: not built yet" in started
        assert get(f"http://127.0.0.1:{port}/healthz")[0] == 200
        status, body = get(f"http://127.0.0.1:{port}/readyz")
        assert (status, body["database"], body["migrations"]) == (200, True, True)
        assert get(f"http://127.0.0.1:{port}/api/eval/conversations")[0] == 404  # the flag is off
        assert "web: running" in run(env, "scripts/server.sh", "status")
    finally:
        run(env, "scripts/server.sh", "stop")
    assert "postgres: stopped" in run(env, "scripts/server.sh", "stop", "--db")
    assert "postgres: stopped" in run(env, "scripts/server.sh", "status")


def get(url: str) -> tuple[int, dict]:
    """The server needs a moment after the script returns."""
    for _ in range(50):
        try:
            response = httpx.get(url, timeout=2, trust_env=False)
            return response.status_code, response.json()
        except httpx.ConnectError:
            time.sleep(0.1)
    raise AssertionError("the server did not answer")
