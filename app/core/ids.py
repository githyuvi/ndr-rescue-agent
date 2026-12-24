"""Identifiers."""

import hashlib

from pydantic import SecretStr
from ulid import ULID


def new_ulid() -> str:
    """A 26-character id, ordered by creation time to the millisecond."""
    return str(ULID())


def tenant_ref_for(api_key: SecretStr) -> str:
    """An 8-hex label for a TMS key. A label only: it is never the key."""
    return hashlib.sha256(api_key.get_secret_value().encode()).hexdigest()[:8]
