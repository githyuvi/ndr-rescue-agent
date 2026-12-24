"""Unit suite fixtures. Nothing here needs a database, a server, or the local .env."""

from datetime import UTC, datetime, timedelta

import pytest

from app.config import Settings, get_settings


class FrozenClock:
    """A Clock that moves only when told to. ``sleep`` advances it at once."""

    def __init__(self, start: datetime = datetime(2026, 12, 24, 6, 0, tzinfo=UTC)) -> None:
        self._now = start
        self._monotonic = 1000.0
        self.sleeps: list[float] = []

    def now(self) -> datetime:
        return self._now

    def monotonic(self) -> float:
        return self._monotonic

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)
        self._monotonic += seconds

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.advance(seconds)


@pytest.fixture
def clock() -> FrozenClock:
    return FrozenClock()


@pytest.fixture(autouse=True)
def isolated_settings(monkeypatch: pytest.MonkeyPatch, tmp_path):
    """No test reads the developer's environment or .env."""
    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    monkeypatch.setenv("NDR_ENV_FILE", str(tmp_path / "absent.env"))
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()
