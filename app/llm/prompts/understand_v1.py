"""The first understanding prompt. It spells out the JSON keys, for models with no schema mode."""

from pathlib import Path

from app.core.errors import ConfigError


class UnderstandV1:
    version = "understand_v1"

    def __init__(self) -> None:
        path = Path(__file__).with_suffix(".md")
        try:
            self.system = path.read_text(encoding="utf-8")
        except OSError:
            raise ConfigError(f"prompt file {path.name} is missing") from None
