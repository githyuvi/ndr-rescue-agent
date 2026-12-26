"""Classifies one customer message. It spells out the JSON keys, for models with no schema mode."""

from app.llm.prompts.base import prompt_text


class UnderstandV2:
    version = "understand_v2"

    def __init__(self) -> None:
        self.system = prompt_text(__file__)
