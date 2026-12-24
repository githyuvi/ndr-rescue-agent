"""Settings, parsed once at start-up (LLD README section 6, HLD section 4.13).

Every variable is listed in .env.example. Unknown variables in .env are ignored.
An empty value or a ``your-...-here`` placeholder counts as not set.
"""

import os
import re
from datetime import timedelta
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    BeforeValidator,
    Field,
    SecretStr,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.enums import ChannelName, Priority
from app.core.errors import ConfigError

ROOT = Path(__file__).resolve().parents[1]

_DURATION = re.compile(r"(\d+)(ms|s|m|h|d)")
_UNITS = {"ms": "milliseconds", "s": "seconds", "m": "minutes", "h": "hours", "d": "days"}
_PLACEHOLDER = re.compile(r"your-[a-z0-9\-]*here|https://your-[a-z0-9\-]*here")


def parse_duration(value: str | timedelta) -> timedelta:
    """``"35s"``, ``"5m"``, ``"12h"``, ``"1d"``, ``"250ms"``. A bare number is refused."""
    if isinstance(value, timedelta):
        return value
    match = _DURATION.fullmatch(value.strip()) if isinstance(value, str) else None
    if not match:
        raise ValueError("expected a duration such as 35s, 5m or 12h")
    return timedelta(**{_UNITS[match[2]]: int(match[1])})


def _positive(value: timedelta) -> timedelta:
    if value <= timedelta(0):
        raise ValueError("duration must be positive")
    return value


Duration = Annotated[timedelta, BeforeValidator(lambda v: _positive(parse_duration(v)))]
Ceiling = Annotated[int, Field(ge=0, le=30)]
Price = Annotated[Decimal, Field(ge=0)]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        extra="ignore",
        env_ignore_empty=True,
        hide_input_in_errors=True,  # a bad value must never be echoed
        frozen=True,
        env_file_encoding="utf-8",
    )

    app_env: Literal["development", "production"] = "development"
    web_host: str = "127.0.0.1"
    web_port: Annotated[int, Field(ge=1, le=65535)] = 8000
    frontend_dist: Path = ROOT / "frontend" / "dist"
    database_url: SecretStr | None = None
    pii_encryption_key: SecretStr | None = None

    tms_base_url: str | None = None
    tms_api_key: SecretStr | None = None
    rate_ceiling_p0: Ceiling = 27
    rate_ceiling_p1: Ceiling = 20
    rate_ceiling_p2: Ceiling = 12
    rate_ceiling_p3: Ceiling = 8

    llm_provider: Literal["deepseek", "gemini"] = "deepseek"
    llm_api_key: SecretStr | None = None
    llm_model: str = "deepseek-flash"
    price_llm_input_per_mtok: Price | None = None
    price_llm_cached_input_per_mtok: Price | None = None
    price_llm_output_per_mtok: Price | None = None

    eval_hooks_enabled: bool = False
    eval_turn_time_limit: Duration = timedelta(seconds=35)
    eval_no_reply_delay: Duration = timedelta(minutes=5)
    no_reply_reminder_delay: Duration = timedelta(hours=12)
    no_reply_handover_delay: Duration = timedelta(hours=12)
    poll_interval: Duration = timedelta(seconds=60)
    sweep_target_cycle: Duration = timedelta(minutes=15)

    @model_validator(mode="before")
    @classmethod
    def _drop_placeholders(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        return {k: v for k, v in data.items() if not (isinstance(v, str) and _PLACEHOLDER.fullmatch(v))}

    @field_validator("frontend_dist")
    @classmethod
    def _from_the_repo(cls, value: Path) -> Path:
        return ROOT / value  # an absolute value stays as it is

    @property
    def live_channel(self) -> ChannelName:
        return ChannelName("webchat")

    @property
    def rate_ceilings(self) -> dict[Priority, int]:
        return {
            Priority.P0: self.rate_ceiling_p0,
            Priority.P1: self.rate_ceiling_p1,
            Priority.P2: self.rate_ceiling_p2,
            Priority.P3: self.rate_ceiling_p3,
        }

    def require(self, name: str) -> Any:
        """The value of a setting that this code path cannot run without."""
        value = getattr(self, name)
        if value is None:
            raise ConfigError(f"{name.upper()} is not set")
        return value


def load_settings(env_file: Path | str | None = None) -> Settings:
    """Read the environment, then the env file: ``env_file``, else NDR_ENV_FILE, else ``<repo>/.env``."""
    path = env_file or os.environ.get("NDR_ENV_FILE") or ROOT / ".env"
    try:
        return Settings(_env_file=path)
    except ValidationError as exc:
        names = sorted({str(error["loc"][0]).upper() for error in exc.errors() if error["loc"]})
        raise ConfigError(f"invalid configuration: {', '.join(names)}") from None


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return load_settings()
