"""Brand config for the console (LLD 10 §2, G2). Anyone in ops reads it; only an ops lead changes it."""

from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Path

from app.api.auth import Forbidden, OpsAuth, OpsUser, check_origin
from app.db.pool import Database
from app.db.repos.access import BrandRepo, BrandRow
from app.domain.brands import BrandConfig, BrandService


class BrandConfigView(BrandConfig):
    updated_at: datetime
    updated_by: str | None


def _view(row: BrandRow) -> BrandConfigView:
    return BrandConfigView.model_validate(row.model_dump())


def brands_router(*, db: Database, brands: BrandService, auth: OpsAuth) -> APIRouter:
    router = APIRouter(prefix="/api/brands", tags=["Brands"], dependencies=[Depends(check_origin)])
    repo = BrandRepo()
    signed_in = Annotated[OpsUser, Depends(auth.require_ops)]

    @router.get("", dependencies=[Depends(auth.require_ops)])
    async def list_brands() -> list[BrandConfigView]:
        async with db.tx() as tx:
            return [_view(row) for row in await repo.list_all(tx)]

    @router.put("/{brand}")
    async def put_brand(
        brand: Annotated[str, Path(min_length=1, max_length=64)],
        patch: Annotated[dict[str, Any], Body()],
        user: signed_in,
    ) -> BrandConfigView:
        if user.role != "ops_lead":
            raise Forbidden("only an ops lead can change brand config")
        await brands.update(brand, patch, user.username)  # validates the patch: 422
        async with db.tx() as tx:
            return _view(await repo.get(tx, brand))

    return router
