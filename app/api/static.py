"""The built React app, served from ``/`` (LLD 10 §3.11).

It takes over the router's "nothing matched" handler, so every API route wins whatever the order in
which routers are added, and 404, 405 and slash redirects stay as they are. Without a build nothing
changes. The files are read per request, so a rebuild needs no restart.
"""

import os
import stat
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.routing import get_route_path
from starlette.types import Receive, Scope, Send

INDEX = "index.html"
SPA_AREAS = frozenset({"", "chat", "console"})  # first segment of every client-side route
ASSETS = "assets"  # Vite puts a content hash in these names
IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"


def resolve(dist: Path, path: str) -> tuple[Path, os.stat_result] | None:
    """The file that answers ``path`` (already percent-decoded), or None for "not ours"."""
    if "\\" in path or "\0" in path:
        return None
    parts = [part for part in path.split("/") if part]
    if any(part.startswith(".") for part in parts):  # "..", "." and hidden files
        return None
    try:
        root = dist.resolve()
        if parts and (found := _file(root, root.joinpath(*parts))):
            return found
        area = parts[0] if parts else ""
        # A missing asset or file must be a 404, not a page with the wrong content type.
        if area not in SPA_AREAS or (parts and "." in parts[-1]):
            return None
        return _file(root, root / INDEX)
    except (OSError, ValueError):  # for example a name too long for the file system
        return None


def _file(root: Path, candidate: Path) -> tuple[Path, os.stat_result] | None:
    real = candidate.resolve()
    if not real.is_relative_to(root):  # a symlink that leads outside
        return None
    try:
        info = real.stat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    return (real, info) if stat.S_ISREG(info.st_mode) else None


def serve_frontend(app: FastAPI, dist: Path) -> None:
    not_found = app.router.default
    files = StaticFiles(directory=dist, check_dir=False)

    async def frontend(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in ("GET", "HEAD"):
            path = get_route_path(scope)
            if found := resolve(dist, path):
                file, info = found
                response = files.file_response(file, info, scope)  # handles If-None-Match
                hashed = path.lstrip("/").startswith(f"{ASSETS}/")
                response.headers["Cache-Control"] = IMMUTABLE if hashed else REVALIDATE
                response.headers["X-Content-Type-Options"] = "nosniff"
                await response(scope, receive, send)
                return
        await not_found(scope, receive, send)

    app.router.default = frontend
