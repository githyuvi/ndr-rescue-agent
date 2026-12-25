"""Write-back without I/O: canonical payload, hash and key, ledger rules, retry schedule, job backoff."""

import hashlib
import random
import unicodedata
from datetime import UTC, date, datetime, timedelta

import pytest

from app.core.enums import Action, Slot, WriteStatus
from app.core.records import Sealed, WriteRow
from app.core.writes import Refused
from app.domain.dates import REATTEMPT_NOTE, RTO_REASON
from app.jobs.queue import error_label, job_backoff
from app.tms.errors import TmsRejected
from app.tms.models import AddressBody, ReattemptBody, canonical_json
from app.writeback import ledger
from app.writeback.executor import RETRY_SCHEDULE, next_retry
from app.writeback.keys import canonicalise, idempotency_key, payload_hash

NOW = datetime(2026, 12, 24, 6, 0, tzinfo=UTC)
CONVERSATION = "01JF0000000000000000000000"


def reattempt(slot: str = "morning", **extra):
    return canonicalise(Action.REATTEMPT, {"date": "2026-12-26", "slot": slot, **extra})


def address(line1: str, **extra):
    values = {"line1": line1, "landmark": "Near park", "city": "Pune", "pincode": "411021"} | extra
    return canonicalise(Action.ADDRESS, values)


def test_key_order_whitespace_and_unicode_form_do_not_change_the_hash():
    text = "\u0929 flat 2, गली 5"  # one code point composed, two decomposed
    assert unicodedata.normalize("NFC", text) != unicodedata.normalize("NFD", text)
    first = address(unicodedata.normalize("NFC", text))
    second = canonicalise(
        Action.ADDRESS,
        {
            "pincode": "411 021",
            "city": " Pune ",
            "landmark": "Near   park",
            "line1": "  " + unicodedata.normalize("NFD", text) + "\n",
        },
    )
    assert canonical_json(first) == canonical_json(second)
    assert payload_hash(first) == payload_hash(second)


def test_the_bytes_and_hash_are_stable():
    body = reattempt()
    assert canonical_json(body) == (
        b'{"date":"2026-12-26","note":"Customer confirmed via NDR Rescue chat","slot":"morning"}'
    )
    assert payload_hash(body) == hashlib.sha256(canonical_json(body)).hexdigest()[:16]
    assert canonicalise(Action.REATTEMPT, body) == body


def test_the_note_is_always_the_fixed_text():
    typed = ReattemptBody(date=date(2026, 12, 26), slot=Slot.MORNING, note="call at 10:42")
    assert canonicalise(Action.REATTEMPT, typed).note == REATTEMPT_NOTE
    assert payload_hash(canonicalise(Action.REATTEMPT, typed)) == payload_hash(reattempt())


def test_key_same_input_same_key_and_a_new_slot_gives_a_new_key():
    key = idempotency_key(CONVERSATION, Action.REATTEMPT, reattempt())
    assert key == idempotency_key(CONVERSATION, Action.REATTEMPT, reattempt())
    assert key == f"ndr1:{CONVERSATION}:reattempt:{payload_hash(reattempt())}"
    assert key != idempotency_key(CONVERSATION, Action.REATTEMPT, reattempt("evening"))
    assert key != idempotency_key("01JF0000000000000000000001", Action.REATTEMPT, reattempt())
    for action in Action:  # the longest is payment_mode
        assert len(f"ndr1:{CONVERSATION}:{action.value}:{'0' * 16}") < 80


def test_bodies_that_do_not_fit_are_refused():
    with pytest.raises(ValueError):
        canonicalise(Action.RTO, {"reason": "free text"})
    with pytest.raises(ValueError):
        canonicalise(Action.RTO, AddressBody(line1="a", landmark="b", city="c", pincode="411021"))
    assert canonicalise(Action.RTO, {"reason": RTO_REASON["not_ordered"]}).reason
    assert canonical_json(canonicalise(Action.OPT_OUT)) == b"{}"
    assert canonical_json(canonicalise(Action.PAYMENT_MODE)) == b'{"mode":"prepaid"}'


def row(action: Action, status: WriteStatus, digest: str = "aaaa", ndr_id: str = "NDR1") -> WriteRow:
    return WriteRow(
        id=f"{action.value}-{status.value}-{digest}",
        conversation_id=CONVERSATION,
        tenant_ref="t",
        ndr_id=ndr_id,
        awb="AWB1",
        action=action,
        payload=Sealed(blob=b"x"),
        payload_hash=digest,
        idempotency_key="k",
        key_ref="own",
        source="agent",
        status=status,
        reject_code=None,
        replayed=False,
        attempts=0,
        first_attempt_at=None,
        last_attempt_at=None,
        next_retry_at=None,
        retry_round=0,
        settled_at=None,
        created_at=NOW,
    )


def verdict(
    rows,
    action: Action,
    digest: str = "aaaa",
    status: str | None = "NDR",
    ndr_id: str = "NDR1",
    source: str = "agent",
):
    return ledger.evaluate(
        rows, ndr_id=ndr_id, action=action, payload_hash=digest, shipment_status=status, source=source
    )


UNSETTLED = [WriteStatus.PENDING, WriteStatus.SENT]
APPLIED = [WriteStatus.CONFIRMED, WriteStatus.RECONCILED]
DEAD = [WriteStatus.REJECTED, WriteStatus.FAILED]


def test_no_rows_means_a_new_row():
    for action in Action:
        assert verdict([], action) is None


@pytest.mark.parametrize("status", UNSETTLED + APPLIED)
@pytest.mark.parametrize("action", [Action.ADDRESS, Action.PAYMENT_MODE, Action.OPT_OUT])
def test_l1_one_active_write_per_ndr_and_action_and_l5_repeats_it(action, status):
    rows = [row(action, status)]
    assert verdict(rows, action, "bbbb") == Refused("DUPLICATE")
    assert verdict(rows, action, "aaaa") is rows[0]
    assert verdict(rows, action, "bbbb", ndr_id="NDR2") is None  # another NDR of the shipment


@pytest.mark.parametrize("status", APPLIED)
def test_l2_a_booked_reattempt_is_final(status):
    rows = [row(Action.REATTEMPT, status)]
    assert verdict(rows, Action.REATTEMPT, "bbbb") == Refused("ALREADY_BOOKED")
    assert verdict(rows, Action.REATTEMPT, "aaaa") is rows[0]


@pytest.mark.parametrize("status", UNSETTLED)
def test_an_unsettled_reattempt_refuses_another_as_a_duplicate(status):
    assert verdict([row(Action.REATTEMPT, status)], Action.REATTEMPT, "bbbb") == Refused("DUPLICATE")


@pytest.mark.parametrize("status", APPLIED)
def test_l3_after_rto_only_opt_out(status):
    rows = [row(Action.RTO, status)]
    for action in Action:
        expected = None if action == Action.OPT_OUT else Refused("AFTER_RTO")
        assert verdict(rows, action, "bbbb") == expected
    assert verdict(rows, Action.REATTEMPT, ndr_id="NDR2") == Refused("AFTER_RTO")  # the whole shipment
    assert verdict([], Action.REATTEMPT, status="RTO_CONFIRMED") == Refused("AFTER_RTO")
    assert verdict([], Action.OPT_OUT, status="RTO_CONFIRMED") is None  # SD-20


@pytest.mark.parametrize("status", UNSETTLED)
def test_l6_no_desk_rto_while_a_reattempt_is_pending(status):  # SD-53
    rows = [row(Action.REATTEMPT, status, ndr_id="NDR2")]  # any NDR of the shipment
    assert verdict(rows, Action.RTO, source="human") == Refused("REATTEMPT_PENDING")
    assert verdict(rows, Action.RTO, source="agent") is None


@pytest.mark.parametrize("status", APPLIED + DEAD)
def test_l6_desk_rto_is_allowed_once_the_reattempt_is_settled(status):  # SD-53: booked, then RTO is allowed
    assert verdict([row(Action.REATTEMPT, status)], Action.RTO, source="human") is None


@pytest.mark.parametrize("status", DEAD)
def test_rejected_and_failed_rows_do_not_count(status):
    for action in Action:
        assert verdict([row(action, status)], action, "aaaa") is None
        assert verdict([row(action, status)], action, "bbbb") is None


def test_retry_schedule_counts_from_the_first_attempt():
    assert [next_retry(NOW, i, NOW) - NOW for i in range(4)] == list(RETRY_SCHEDULE)
    assert [d.total_seconds() / 60 for d in RETRY_SCHEDULE] == [1, 5, 15, 60]
    assert next_retry(NOW, 4, NOW) is None
    late = NOW + timedelta(hours=2)
    assert next_retry(NOW, 1, late) == late  # never in the past


def test_job_backoff_grows_has_jitter_and_caps():
    rng = random.Random(1)
    for attempts, ceiling in [(1, 2), (3, 8), (6, 64), (9, 300), (500, 300)]:
        delays = {job_backoff(attempts, rng) for _ in range(50)}
        assert len(delays) > 1
        assert all(ceiling / 2 <= d <= ceiling for d in delays)


def test_a_job_error_label_holds_no_message():
    assert error_label(ValueError("9876543210")) == "ValueError"
    assert error_label(TmsRejected(422, "BAD_DATE")) == "TmsRejected:TMS_REJECTED"
