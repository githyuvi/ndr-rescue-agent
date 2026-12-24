"""JSON logging with an allow-list and redaction (LLD README section 4, DEV-009).

Use a constant message and put values in ``extra``::

    log = logging.getLogger(__name__)
    log.info("tms.request", extra={"awb": awb, "http_status": 200})

Only the keys in ALLOWED_FIELDS are written. ``process`` is set once by configure_logging(),
because the logging module reserves that name in ``extra``. Never log message text.
"""

import json
import logging
import re
import sys
import traceback
import unicodedata
from datetime import UTC, datetime
from enum import Enum
from typing import Any, TextIO

ALLOWED_FIELDS = (
    "conversation_id", "ndr_id", "awb", "write_id", "job_id", "message_id", "kind", "state",
    "status", "code", "http_status", "method", "path_template", "latency_ms", "attempt",
    "priority", "tenant_ref", "process", "event", "request_id",
)  # fmt: skip

# Ids are not rewritten: AWBs and ULIDs contain digit runs that look like pincodes (DEV-009).
_ID_FIELDS = frozenset(
    {"conversation_id", "ndr_id", "awb", "write_id", "job_id", "message_id", "request_id", "tenant_ref"}
)
_NUMERIC_FIELDS = frozenset({"latency_ms", "attempt", "priority", "http_status"})

_REDACTED = "[redacted]"
_PATTERNS = (
    re.compile(r"Bearer\s+[^\s\"',]+", re.IGNORECASE),
    re.compile(r"sk-[A-Za-z0-9_\-]+"),
    # mobile: 10 digits, optionally with +91, 91 or 0 in front and one space or hyphen inside
    re.compile(r"(?<!\d)(?:\+?91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)"),
    # pincode: 6 digits that are not attached to letters or other digits
    re.compile(r"(?<![A-Za-z0-9])[1-9]\d{2}\s?\d{3}(?![A-Za-z0-9])"),
)

_STANDARD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {
    "message", "asctime", "taskName", "color_message",
}  # fmt: skip

_dropped = 0


def log_fields_dropped() -> int:
    """How many ``extra`` keys were dropped since start-up."""
    return _dropped


def redact(text: str) -> str:
    for pattern in _PATTERNS:
        # match on ASCII digits, so that Devanagari or Tamil digits are caught too (same length)
        ascii_text = "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text)
        for match in reversed(list(pattern.finditer(ascii_text))):
            text = text[: match.start()] + _REDACTED + text[match.end() :]
    return text


def _clean(key: str, value: Any) -> Any:
    if isinstance(value, Enum):
        value = value.value
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if key in _NUMERIC_FIELDS or key in _ID_FIELDS:
            return value
        return value if redact(str(value)) == str(value) else _REDACTED
    text = str(value)
    return text if key in _ID_FIELDS else redact(text)


class JsonFormatter(logging.Formatter):
    def __init__(self, process: str | None = None) -> None:
        super().__init__()
        self._process = process

    def format(self, record: logging.LogRecord) -> str:
        global _dropped
        line: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": redact(record.getMessage()),
        }
        if self._process:
            line["process"] = self._process
        for key, value in record.__dict__.items():
            if key in _STANDARD_ATTRS:
                continue
            if key in ALLOWED_FIELDS:
                line[key] = _clean(key, value)
            else:
                _dropped += 1
        if record.exc_info and record.exc_info[0]:
            # The type and the code locations only: exception messages can carry customer data.
            line["exc_type"] = record.exc_info[0].__name__
            line["stack"] = [
                f"{f.filename}:{f.lineno} {f.name}" for f in traceback.extract_tb(record.exc_info[2])
            ]
        return json.dumps(line, ensure_ascii=False, default=str)


def configure_logging(process: str, level: int = logging.INFO, stream: TextIO | None = None) -> None:
    """Send all logging through the JSON formatter. Call once at start-up (``web`` or ``worker``).

    Run uvicorn with ``log_config=None`` and ``access_log=False`` so that it uses this handler.
    """
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter(process))
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # These log URLs or payloads at INFO.
    for noisy in ("httpx", "httpcore", "openai", "google_genai"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
