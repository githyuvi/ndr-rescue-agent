"""The TMS webhook receiver (LLD 03 §3.9). It only asks the poller to look sooner.

It never creates an NDR. Any caller is accepted, because the TMS authentication is unknown (Q10);
the poller's 5 s gap limits what a flood can do.
"""

import json
import logging
import re

from fastapi import APIRouter, Request, Response

from app.db.pool import Database
from app.recorder.events import PollHint
from app.recorder.recorder import Recorder

log = logging.getLogger(__name__)

MAX_BODY = 64 * 1024
_CODE = re.compile(r"[A-Za-z0-9_\-:.]{1,64}")


async def _codes(request: Request) -> dict[str, str]:
    """``event`` and ``ndr_id`` when the body is small JSON and they look like codes."""
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY:
            return {}
    try:
        data = json.loads(bytes(body))
    except (ValueError, RecursionError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        name: value
        for name, value in (("event", data.get("type")), ("ndr_id", data.get("ndr_id")))
        if isinstance(value, str) and _CODE.fullmatch(value)
    }


def tms_webhook_router(db: Database, recorder: Recorder) -> APIRouter:
    router = APIRouter(tags=["TMS webhook"])

    @router.post("/api/tms/webhook", status_code=202)
    async def tms_webhook(request: Request) -> Response:
        log.info("tms.webhook", extra=await _codes(request))
        async with db.tx() as tx:
            await recorder.notify(tx, PollHint())
        return Response(status_code=202)

    return router
