"""What a call costs in US dollars. Independent: it knows token counts and prices, nothing else."""

from typing import Protocol

from app.llm.types import CostRange, Usage


class Pricing(Protocol):
    source: str  # where the prices are published
    checked: str  # the date they were read

    def cost(self, usage: Usage) -> CostRange: ...
