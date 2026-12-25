"""``/healthz``: the process is up. ``/readyz``: it can serve (LLD 10 §3.8)."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core.errors import AppError
from app.db.migrate import applied_versions, latest_version
from app.db.pool import Database
from app.db.repos.ops import HeartbeatRepo


def health_router(db: Database) -> APIRouter:
    router = APIRouter(tags=["Health"])

    @router.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @router.get("/readyz")
    async def readyz() -> JSONResponse:
        checks = {"database": False, "migrations": False}
        age: float | None = None
        try:
            async with db.tx() as tx:
                checks["database"] = await tx.fetchval("SELECT 1") == 1
                checks["migrations"] = latest_version() in await applied_versions(tx)
                if checks["migrations"]:
                    age = await HeartbeatRepo().age_s(tx, "worker")  # information only
        except AppError:
            pass
        ready = all(checks.values())
        body = {"status": "ready" if ready else "not_ready", **checks, "worker_heartbeat_age_s": age}
        return JSONResponse(body, status_code=200 if ready else 503)

    return router
