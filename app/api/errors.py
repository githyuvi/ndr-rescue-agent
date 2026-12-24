"""Every error leaves as ``{"error": {"code", "message", "fields"?}}`` (LLD 10 §4, T12).

Nothing from a request is echoed: a body can hold a TMS key or customer text.
"""

import logging

import asyncpg
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.core.errors import AppError

log = logging.getLogger(__name__)


class BadRequest(AppError):
    code = "BAD_REQUEST"
    http_status = 400


def _response(error: AppError) -> JSONResponse:
    return JSONResponse(error.to_envelope(), status_code=error.http_status)


async def _app_error(request: Request, error: AppError) -> JSONResponse:
    if error.http_status >= 500:
        log.error("api.error", extra={"code": error.code, "http_status": error.http_status})
    return _response(error)


async def _invalid(request: Request, error: RequestValidationError) -> JSONResponse:
    names = {".".join(str(p) for p in e["loc"][1:]) or "body": str(e["type"]) for e in error.errors()}
    return _response(BadRequest("the request body is not valid", **names))


async def _unstorable(request: Request, error: Exception) -> JSONResponse:
    """A NUL character in a path, query or field: PostgreSQL cannot hold it, so it is a bad request."""
    return _response(BadRequest("the request holds a character that cannot be used"))


async def _unexpected(request: Request, error: Exception) -> JSONResponse:
    log.error("api.unexpected", extra={"code": type(error).__name__, "method": request.method})
    return _response(AppError("something went wrong"))


def add_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, _app_error)
    app.add_exception_handler(RequestValidationError, _invalid)
    app.add_exception_handler(asyncpg.CharacterNotInRepertoireError, _unstorable)
    app.add_exception_handler(Exception, _unexpected)
