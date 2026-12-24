"""The system prompt a model is given for the understanding task."""

from typing import Protocol


class Prompt(Protocol):
    version: str
    system: str  # frozen: no dates, ids or conversation data, so that providers can cache it
