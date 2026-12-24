"""Brand config (LLD 07 §3.4; G2, SD-22, SD-25). BrandConfig is pure; BrandService reads the table."""

import logging
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.clock import Clock
from app.core.enums import Language
from app.core.errors import AppError, ConfigError
from app.db.pool import Database
from app.db.repos.access import DEFAULT_BRAND, BrandRepo, BrandRow
from app.db.tx import Tx
from app.recorder.events import BRAND_CONFIG, BrandConfigChanged
from app.recorder.recorder import Recorder

log = logging.getLogger(__name__)

CACHE_S = 30.0
_UNKNOWN_LOG_S = 86400.0

# The brands in the NDR data.
SEEDED_BRANDS = (
    "Bewakoof",
    "Bombay Shaving Co",
    "Lenskart Lite",
    "Mamaearth",
    "Plum",
    "Snitch",
    "Sugar Cosmetics",
    "The Souled Store",
    "Wakefit",
    "boAt",
)
# Clearly fake (SD-22). Real contacts are set per brand by the ops lead.
DEMO_OPS_CONTACT = "+91-00000-00000 (demo)"

Tone = Literal["neutral", "warm", "formal"]
Fix = Literal["reattempt", "address", "prepaid"]


class BrandConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    brand: str
    tone: Tone
    languages: tuple[Language, ...]  # opener only (SD-25)
    allowed_actions: frozenset[Fix]  # RTO after a confirmed cancel and opt-out are always allowed
    ops_contact: str  # shown to customers (SD-22)


class BrandPatch(BaseModel):
    """None means: leave as it is."""

    model_config = ConfigDict(frozen=True, extra="forbid", str_strip_whitespace=True)

    tone: Tone | None = None
    languages: tuple[Language, ...] | None = Field(default=None, min_length=1)
    allowed_actions: tuple[Fix, ...] | None = None
    ops_contact: str | None = Field(default=None, min_length=3, max_length=80)


class InvalidBrandPatch(AppError):
    code = "VALIDATION_FAILED"
    http_status = 422


def _config(row: BrandRow, brand: str) -> BrandConfig:
    return BrandConfig(
        brand=brand,
        tone=row.tone,
        languages=row.languages,
        allowed_actions=row.allowed_actions,
        ops_contact=row.ops_contact,
    )


class BrandService:
    def __init__(self, db: Database, recorder: Recorder, clock: Clock) -> None:
        self._db = db
        self._recorder = recorder
        self._clock = clock
        self._repo = BrandRepo()
        self._cache: dict[str, tuple[float, BrandConfig]] = {}
        self._unknown_logged: dict[str, float] = {}

    async def get(self, brand: str) -> BrandConfig:
        """Cached for 30 s. An unknown brand gets the '_default' settings under its own name."""
        now = self._clock.monotonic()
        cached = self._cache.get(brand)
        if cached and now - cached[0] < CACHE_S:
            return cached[1]
        async with self._db.tx() as tx:
            row = await self._row(tx, brand)
        if row.brand != brand and now - self._unknown_logged.get(brand, -_UNKNOWN_LOG_S) >= _UNKNOWN_LOG_S:
            self._unknown_logged[brand] = now
            log.warning("brand.unknown")
        config = _config(row, brand)
        self._cache[brand] = (now, config)
        return config

    async def update(self, brand: str, patch: BrandPatch | dict, updated_by: str) -> BrandConfig:
        """The caller checks that the user is an ops lead (SD-24)."""
        try:
            patch = BrandPatch.model_validate(patch)
        except ValidationError as exc:
            fields = {str(e["loc"][0] if e["loc"] else "patch"): e["type"] for e in exc.errors()}
            raise InvalidBrandPatch("invalid brand config", **fields) from None
        changes = patch.model_dump(exclude_none=True)
        async with self._db.tx() as tx:
            current = _config(await self._row(tx, brand), brand)
            merged = BrandConfig.model_validate({**current.model_dump(), **changes})
            await self._repo.upsert(
                tx,
                brand=brand,
                tone=merged.tone,
                languages=changes.get("languages", current.languages),
                allowed_actions=sorted(merged.allowed_actions),
                ops_contact=merged.ops_contact,
                updated_by=updated_by,
            )
            await self._recorder.notify(tx, BrandConfigChanged(brand=brand))
        self.invalidate(brand)
        return merged

    def invalidate(self, brand: str) -> None:
        """A change to '_default' also affects every brand without its own row."""
        if brand == DEFAULT_BRAND:
            self._cache.clear()
        else:
            self._cache.pop(brand, None)

    async def listen(self, connection) -> None:
        """Drop the cache when another process changes a brand. ``connection`` is a dedicated one."""
        await connection.add_listener(BRAND_CONFIG, lambda _c, _pid, _ch, brand: self.invalidate(brand))

    async def _row(self, tx: Tx, brand: str) -> BrandRow:
        row = await self._repo.get(tx, brand)
        if row is None:
            raise ConfigError("brand_config is not seeded: run python -m app.cli seed-brands")
        return row


async def seed_brands(db: Database) -> int:
    """Add the '_default' row and the known brands where missing. Existing rows are never changed."""
    repo = BrandRepo()
    added = 0
    async with db.tx() as tx:
        for brand in (DEFAULT_BRAND, *SEEDED_BRANDS):
            added += await repo.insert_if_missing(tx, brand, DEMO_OPS_CONTACT)
    return added
