"""Read access to writes for other modules: only app.writeback may use repos/write.py (I5)."""

from app.core.crypto import Crypto
from app.core.records import WriteRow
from app.db.repos.write import WriteRepo
from app.db.tx import Tx
from app.writeback.keys import BODY_MODELS, WriteBody


async def get_write(tx: Tx, write_id: str) -> WriteRow:
    """Raises app.db.errors.NotFound."""
    return await WriteRepo().get(tx, write_id)


async def list_writes(tx: Tx, conversation_id: str) -> list[WriteRow]:
    """The conversation's writes, oldest first."""
    return await WriteRepo().list_for_conversation(tx, conversation_id)


def write_body(w: WriteRow, crypto: Crypto) -> WriteBody:
    """The stored body. It can hold an address: never log it."""
    return BODY_MODELS[w.action].model_validate_json(w.payload.reveal(crypto))
