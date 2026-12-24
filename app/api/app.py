"""The FastAPI application (LLD 10). app.web builds the services and passes them in."""

from fastapi import FastAPI

from app.api.errors import add_error_handlers
from app.api.eval import EvalService, eval_router
from app.api.health import health_router
from app.db.pool import Database


def create_app(db: Database, *, eval_service: EvalService | None) -> FastAPI:
    """With ``eval_service`` None the eval paths do not exist: they are a plain 404."""
    app = FastAPI(title="NDR Rescue Agent", docs_url=None, redoc_url=None, openapi_url=None)
    add_error_handlers(app)
    app.include_router(health_router(db))
    if eval_service is not None:
        app.include_router(eval_router(eval_service))
    return app
