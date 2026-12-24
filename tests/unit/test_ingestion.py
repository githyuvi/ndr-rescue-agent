"""Id pattern, feed checks, sweep pace and the webhook body, with nothing running."""

from contextlib import asynccontextmanager
from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI

from app.api.tms_webhook import MAX_BODY, tms_webhook_router
from app.ingestion.checks import FeedChecks, IdPattern, sweep_interval


def test_the_prefix_is_learned_from_a_page():
    ids = [f"NDRSAMPLE{n:05d}" for n in range(1, 51)]
    assert FeedChecks.learn_prefix(ids) == "NDRSAMPLE"
    assert IdPattern("NDRSAMPLE").seq("NDRSAMPLE00050") == 50


def test_order_holds_across_a_width_change_with_digits_in_the_tenant_part():
    pattern = IdPattern(FeedChecks.learn_prefix(["NDRA43100001", "NDRA43100002"]))
    assert pattern.prefix == "NDRA"
    assert pattern.seq("NDRA43199999") < pattern.seq("NDRA431100000")


@pytest.mark.parametrize("ndr_id", ["XYZ00001", "NDR", "NDR12a", "NDR" + "9" * 19, "NDR١٢"])
def test_an_id_outside_the_pattern_has_no_number(ndr_id):
    assert IdPattern("NDR").seq(ndr_id) is None


def test_order_violation_is_only_an_unknown_id_below_the_cursor():
    pattern = IdPattern("NDR")
    assert FeedChecks.order_violation(["NDR5"], 10, set(), pattern)
    assert not FeedChecks.order_violation(["NDR5"], 10, {"NDR5"}, pattern)
    assert not FeedChecks.order_violation(["NDR11", "OTHER1"], 10, set(), pattern)


def test_count_mismatch_is_only_a_larger_total():
    assert FeedChecks.count_mismatch(11, 10)
    assert not FeedChecks.count_mismatch(10, 12)


def test_sweep_interval():
    cycle = timedelta(minutes=15)
    assert sweep_interval(2000, False, cycle) == timedelta(seconds=22.5)
    assert sweep_interval(None, False, cycle) == cycle
    assert sweep_interval(2000, True, cycle) == timedelta(0)


class _Tx:
    pass


class _Db:
    @asynccontextmanager
    async def tx(self):
        yield _Tx()


class _Recorder:
    def __init__(self) -> None:
        self.events = []

    async def notify(self, tx, event) -> None:
        self.events.append(event)


@pytest.mark.parametrize(
    "body", [b'{"type": "ndr.created", "ndr_id": "NDR1"}', b"[1]", b"not json", b"", b"x" * (MAX_BODY + 1)]
)
async def test_the_webhook_accepts_anything_and_only_hints(body):
    recorder = _Recorder()
    app = FastAPI()
    app.include_router(tms_webhook_router(_Db(), recorder))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        response = await http.post("/api/tms/webhook", content=body)
    assert response.status_code == 202 and response.content == b""
    assert [e.channel for e in recorder.events] == ["poll_hint"]
