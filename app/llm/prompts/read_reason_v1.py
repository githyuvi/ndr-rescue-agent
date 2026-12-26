"""Reads an unfamiliar reason code together with the courier remark (SD-58)."""

from app.llm.prompts.base import prompt_text


class ReadReasonV1:
    version = "read_reason_v1"

    def __init__(self) -> None:
        self.system = prompt_text(__file__)
