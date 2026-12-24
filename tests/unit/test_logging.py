import io
import json
import logging

import pytest

from app.core.enums import State
from app.core.logging import configure_logging, log_fields_dropped, redact


@pytest.fixture
def capture():
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    stream = io.StringIO()
    configure_logging("worker", stream=stream)

    def lines() -> list[dict]:
        return [json.loads(line) for line in stream.getvalue().splitlines()]

    yield lines
    root.handlers, root.level = handlers, level


log = logging.getLogger("app.test")


def test_allow_list(capture):
    before = log_fields_dropped()
    log.info("tms.request", extra={"awb": "A1", "customer_name": "Demo Person", "state": State.OPENED})
    [line] = capture()
    assert line["message"] == "tms.request" and line["process"] == "worker"
    assert line["awb"] == "A1" and line["state"] == "OPENED"
    assert "customer_name" not in line and "Demo Person" not in json.dumps(line)
    assert log_fields_dropped() == before + 1


@pytest.mark.parametrize(
    "secret",
    ["9876543210", "+919876543210", "+91 98765 43210", "098765-43210", "411021", "411 021",
     "४११०२१", "Bearer abc.def-123", "sk-demo-ABC123"],
)  # fmt: skip
def test_redaction(capture, secret):
    log.warning("value " + secret, extra={"code": secret})
    [line] = capture()
    assert secret not in json.dumps(line, ensure_ascii=False)
    assert line["code"].startswith("[redacted]") or line["code"].endswith("[redacted]")


def test_int_pincode_is_redacted_but_measurements_are_kept(capture):
    log.info("x", extra={"code": 411021, "latency_ms": 411021, "job_id": 411021})
    [line] = capture()
    assert line["code"] == "[redacted]"
    assert line["latency_ms"] == 411021 and line["job_id"] == 411021


@pytest.mark.parametrize("awb", ["DLVA43B100000", "XB9876543210", "411021000123"])
def test_ids_are_kept(capture, awb):  # DEV-009
    log.info("x", extra={"awb": awb, "conversation_id": "01JG411021ABCDEFGHJKMNPQRS"})
    [line] = capture()
    assert line["awb"] == awb and line["conversation_id"] == "01JG411021ABCDEFGHJKMNPQRS"


def test_awb_inside_text_survives_redaction():
    assert redact("shipment DLVA43B100000 failed") == "shipment DLVA43B100000 failed"


def test_exception_message_is_never_written(capture):
    try:
        raise ValueError("customer Demo Person at 12 Demo Street")
    except ValueError:
        log.exception("job.failed")
    [line] = capture()
    assert line["exc_type"] == "ValueError" and line["stack"]
    assert "Demo Street" not in json.dumps(line)
