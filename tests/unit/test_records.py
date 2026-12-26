import itertools

import pytest
from pydantic import SecretStr, ValidationError

from app.core.crypto import Crypto
from app.core.records import ConversationChanges, Sealed, can_advance
from app.db.migrate import latest_version, migration_files

RANK = {"queued": 0, "sent": 1, "delivered": 2, "read": 3}


@pytest.mark.parametrize(("current", "new"), list(itertools.product(RANK, ["sent", "delivered", "read"])))
def test_delivery_status_only_moves_forward(current, new):
    assert can_advance(current, new) == (RANK[new] > RANK[current])


@pytest.mark.parametrize("current", ["queued", "sent"])
def test_failed_applies_only_before_delivery(current):
    assert can_advance(current, "failed")


@pytest.mark.parametrize("current", ["delivered", "read", "failed", "blocked", "received"])
def test_final_statuses_do_not_change_to_failed(current):
    assert not can_advance(current, "failed")


@pytest.mark.parametrize(
    ("current", "new"),
    list(itertools.product(["failed", "blocked", "received"], ["sent", "delivered", "read"])),
)
def test_dead_messages_stay_dead(current, new):
    assert not can_advance(current, new)


def test_sealed_reveals_only_on_request():
    crypto = Crypto(SecretStr("A" * 43 + "="))
    sealed = Sealed.model_validate(crypto.seal("Asha"))
    assert sealed.reveal(crypto) == "Asha"
    assert "blob" not in repr(sealed)


@pytest.mark.parametrize("name", ["mode", "assigned_to", "first_contact_at", "last_inbound_at"])
def test_fenced_changes_cannot_touch_takeover_columns(name):
    with pytest.raises(ValidationError):
        ConversationChanges(**{name: None})


def test_migrations_are_numbered(tmp_path):
    assert latest_version() == "0005"
    (tmp_path / "0001_a.sql").write_text("")
    (tmp_path / "0001_b.sql").write_text("")
    with pytest.raises(ValueError):
        migration_files(tmp_path)
