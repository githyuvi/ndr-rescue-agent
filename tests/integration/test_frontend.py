"""The web process serves a production-style build and its deep links, over a real uvicorn server.

A tiny stand-in build is always used, so Node is not needed. The real frontend/dist is checked too
when it has been built.
"""

import asyncio
import re
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import uvicorn
from pydantic import SecretStr

from app.config import Settings
from app.core.clock import SystemClock
from app.llm.registry import DEEPSEEK_FLASH
from app.tms.client import make_http_client
from app.web import build

REAL_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"
DEEP_LINKS = (
    "/",
    "/chat",
    "/chat/threads",
    "/chat/threads/01J0000000000000000000000A",
    "/console",
    "/console/login",
    "/console/conversations/01J0000000000000000000000A",
    "/console/metrics",
    "/console/brands",
)


class NoModel:
    """Serving pages never calls the model."""

    spec = DEEPSEEK_FLASH


@asynccontextmanager
async def web_server(db, dist: Path):
    settings = Settings(
        frontend_dist=dist,
        tms_api_key=SecretStr("fake-own-key-for-tests"),
        tms_base_url="http://127.0.0.1:9",  # nothing is called
        pii_encryption_key=SecretStr("A" * 43 + "="),
        eval_hooks_enabled=False,
        _env_file=None,
    )
    async with make_http_client(settings.tms_base_url) as tms_http:
        web = build(settings, db, tms_http, SystemClock(), NoModel())
        server = uvicorn.Server(uvicorn.Config(web.app, port=0, log_config=None, lifespan="off"))
        task = asyncio.create_task(server.serve())
        try:
            while not server.started:
                assert not task.done(), "the server did not start"
                await asyncio.sleep(0.01)
            port = server.servers[0].sockets[0].getsockname()[1]
            async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", trust_env=False) as http:
                yield http, port
        finally:
            server.should_exit = True
            await task


async def check_build(http: httpx.AsyncClient, dist: Path) -> None:
    page = (dist / "index.html").read_bytes()
    for path in DEEP_LINKS:
        response = await http.get(path, headers={"Accept": "text/html"})
        assert (response.status_code, response.content) == (200, page), path
        assert response.headers["cache-control"] == "no-cache"
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.decode())
    assert assets, "index.html names no assets"
    for path in assets:
        response = await http.get(path)
        assert response.status_code == 200, path
        assert "text/html" not in response.headers["content-type"]
        assert "immutable" in response.headers["cache-control"]
    for path in ("/api/unknown", "/api/eval/conversations"):
        response = await http.get(path, headers={"Accept": "text/html"})
        assert (response.status_code, response.json()) == (404, {"detail": "Not Found"}), path
    assert (await http.get("/healthz")).json() == {"status": "ok"}
    assert (await http.get("/readyz")).json()["database"] is True
    assert (await http.get("/api/conversations")).status_code == 401
    assert (await http.post("/api/tms/webhook", content=b"not json")).status_code != 404


async def raw_get(port: int, target: str) -> bytes:
    """Sends the target as written: httpx would tidy the dots away."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"GET {target} HTTP/1.1\r\nHost: test\r\nConnection: close\r\n\r\n".encode())
    await writer.drain()
    answer = await reader.read()
    writer.close()
    await writer.wait_closed()
    return answer


async def test_the_build_is_served_and_deep_links_load(db, tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "assets" / "index-abc123.js").write_text("console.log(1)")
    (dist / "index.html").write_text(
        '<!doctype html><script type="module" src="/assets/index-abc123.js"></script>'
    )
    (tmp_path / "secret.txt").write_text("outside-the-build")
    async with web_server(db, dist) as (http, port):
        await check_build(http, dist)
        for target in ("/../secret.txt", "/assets/../../secret.txt", "/%2e%2e%2fsecret.txt"):
            answer = await raw_get(port, target)
            assert answer.startswith(b"HTTP/1.1 404"), target
            assert b"outside-the-build" not in answer


@pytest.mark.skipif(not (REAL_DIST / "index.html").is_file(), reason="frontend/dist is not built")
async def test_the_real_build_is_served(db):
    async with web_server(db, REAL_DIST) as (http, _):
        await check_build(http, REAL_DIST)
