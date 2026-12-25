"""The FastAPI application (LLD 10). app.web builds the services and passes them in."""

from pathlib import Path

from fastapi import FastAPI

from app.api.errors import add_error_handlers
from app.api.eval import EvalService, eval_router
from app.api.health import health_router
from app.api.static import serve_frontend
from app.db.pool import Database


def create_app(
    db: Database,
    *,
    eval_service: EvalService | None,
    frontend_dist: Path | None = None,
    api_docs: bool = False,
) -> FastAPI:
    """With ``eval_service`` None the eval paths do not exist: they are a plain 404.

    ``frontend_dist`` is the built React app. None, or a folder without a build, serves no pages.
    ``api_docs`` serves Swagger UI at /docs and the schema at /openapi.json, for development only.
    """
    app = FastAPI(
        title="NDR Rescue Agent",
        docs_url="/docs" if api_docs else None,
        redoc_url=None,
        openapi_url="/openapi.json" if api_docs else None,
    )
    add_error_handlers(app)
    app.include_router(health_router(db))
    if eval_service is not None:
        app.include_router(eval_router(eval_service))
    if frontend_dist is not None:
        serve_frontend(app, frontend_dist)
    return app
