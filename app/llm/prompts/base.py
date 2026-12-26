"""The system prompt a model is given for one task."""

from pathlib import Path
from typing import Protocol

from app.core.errors import ConfigError


class Prompt(Protocol):
    version: str
    system: str  # frozen: no dates, ids or conversation data, so that providers can cache it


def prompt_text(module_file: str) -> str:
    """The ``.md`` file next to a prompt module."""
    path = Path(module_file).with_suffix(".md")
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        raise ConfigError(f"prompt file {path.name} is missing") from None
