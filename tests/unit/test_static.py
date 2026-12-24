"""Which requests the built React app answers, over a tiny stand-in build: no Node, no server."""

from pathlib import Path

import httpx
import pytest

from app.api.app import create_app
from app.api.static import IMMUTABLE, REVALIDATE, resolve
from app.config import ROOT, Settings

PAGE = "<!doctype html><title>fixture app</title>"
OUTSIDE = "outside-the-build"


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    (tmp_path / "secret.txt").write_text(OUTSIDE)
    build = tmp_path / "dist"
    (build / "assets").mkdir(parents=True)
    (build / "index.html").write_text(PAGE)
    (build / "favicon.svg").write_text("<svg/>")
    (build / "assets" / "app-abc123.js").write_text("console.log(1)")
    (build / ".hidden").write_text(OUTSIDE)
    (build / "link.txt").symlink_to(tmp_path / "secret.txt")
    return build


def client(dist: Path | None) -> httpx.AsyncClient:
    app = create_app(None, eval_service=None, frontend_dist=dist)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/chat",
        "/chat/",
        "/chat/threads",
        "/chat/threads/01J0000000000000000000000A",
        "/console",
        "/console/login",
        "/console/conversations/01J0000000000000000000000A",
        "/console/metrics?brand=Plum",
        "/console/brands",
        "/index.html",
    ],
)
async def test_deep_links_load_the_page_and_are_revalidated(dist, path) -> None:
    async with client(dist) as http:
        response = await http.get(path)
    assert (response.status_code, response.text) == (200, PAGE)
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["cache-control"] == REVALIDATE


async def test_files_have_their_type_and_only_hashed_assets_are_immutable(dist) -> None:
    async with client(dist) as http:
        script = await http.get("/assets/app-abc123.js")
        icon = await http.get("/favicon.svg")
        head = await http.head("/console")
        again = await http.get("/assets/app-abc123.js", headers={"If-None-Match": script.headers["etag"]})
    assert "javascript" in script.headers["content-type"]
    assert script.headers["cache-control"] == IMMUTABLE
    assert script.headers["x-content-type-options"] == "nosniff"
    assert icon.headers["cache-control"] == REVALIDATE
    assert (head.status_code, head.content) == (200, b"")
    assert (again.status_code, again.headers["cache-control"]) == (304, IMMUTABLE)


@pytest.mark.parametrize(
    "path",
    [
        "/api",
        "/api/",
        "/api/unknown",
        "/api/chat/unknown",
        "/api/eval/conversations",
        "/api/eval/conversations/C1/messages",
        "//api/unknown",
        "/healthz/unknown",
        "/readyz/unknown",
        "/docs",
        "/openapi.json",
        "/chatter",
        "/assets",
        "/assets/gone-000.js",
        "/chat/missing.png",
        "/favicon.ico",
    ],
)
@pytest.mark.parametrize("method", ["GET", "POST"])
async def test_everything_else_stays_the_plain_404(dist, path, method) -> None:
    async with client(dist) as http:
        response = await http.request(method, path)
    assert response.status_code == 404
    assert response.json() == {"detail": "Not Found"}


async def test_api_routes_and_other_methods_are_as_without_a_build(dist) -> None:
    async with client(dist) as http:
        assert (await http.get("/healthz")).json() == {"status": "ok"}
        assert (await http.get("/healthz/")).status_code == 307
        assert (await http.post("/healthz")).status_code == 405
        assert (await http.post("/console")).status_code == 404


@pytest.mark.parametrize(
    "path",
    [
        "/../secret.txt",
        "/assets/../../secret.txt",
        "/console/../../secret.txt",
        "/..\\secret.txt",
        "/link.txt",
        "/.hidden",
        "/\0",
        "/chat/a\0b",
    ],
)
def test_nothing_outside_the_build_is_resolved(dist, path) -> None:
    assert resolve(dist, path) is None


def test_a_very_long_name_is_not_an_error(dist) -> None:
    assert resolve(dist, "/" + "a" * 5000) is None


@pytest.mark.parametrize("path", ["/%2e%2e/secret.txt", "/assets/..%2f..%2fsecret.txt", "/..%5csecret.txt"])
async def test_encoded_traversal_leaks_nothing(dist, path) -> None:
    async with client(dist) as http:
        response = await http.get(path)
    assert response.status_code == 404
    assert OUTSIDE not in response.text


@pytest.mark.parametrize("folder", [None, "absent"])
async def test_without_a_build_the_app_is_as_before(tmp_path, folder) -> None:
    async with client(tmp_path / folder if folder else None) as http:
        for path in ("/", "/console", "/assets/x.js"):
            response = await http.get(path)
            assert (response.status_code, response.json()) == (404, {"detail": "Not Found"})
        assert (await http.get("/healthz")).status_code == 200


async def test_a_build_made_after_start_is_served(tmp_path) -> None:
    async with client(tmp_path) as http:
        assert (await http.get("/")).status_code == 404
        (tmp_path / "index.html").write_text(PAGE)
        assert (await http.get("/")).text == PAGE


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, ROOT / "frontend" / "dist"),
        ("", ROOT / "frontend" / "dist"),
        ("build/web", ROOT / "build" / "web"),
        ("/srv/web", Path("/srv/web")),
    ],
)
def test_frontend_dist_setting(monkeypatch, value, expected) -> None:
    if value is not None:
        monkeypatch.setenv("FRONTEND_DIST", value)
    assert Settings(_env_file=None).frontend_dist == expected
