"""Grader keys in web process memory (LLD 02 sections 2 and 3.7). The eval API stores them sealed."""

import random
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import SecretStr

from app.core.clock import Clock
from app.core.crypto import Crypto
from app.core.enums import Priority
from app.core.ids import tenant_ref_for
from app.tms.limiter import MemoryRateLimiter
from app.tms.models import KeyRef


@dataclass
class _Session:
    fingerprint: bytes
    last_used: datetime


class EvalKeyStore:
    """Conversations with the same key share one KeyRef and one rate-limit bucket.

    The store is indexed by a keyed hash of the secret, never by the secret.
    """

    def __init__(
        self,
        crypto: Crypto,
        clock: Clock,
        ceilings: Mapping[Priority, int],
        *,
        rng: random.Random | None = None,
    ) -> None:
        self._crypto = crypto
        self._clock = clock
        self._ceilings = dict(ceilings)
        self._rng = rng
        self._sessions: dict[str, _Session] = {}  # by conversation id
        self._keys: dict[bytes, KeyRef] = {}  # only keys that a conversation still holds
        self._limiters: dict[bytes, MemoryRateLimiter] = {}  # no secrets: may outlive its key

    def register(self, conversation_id: str, secret: SecretStr) -> KeyRef:
        fingerprint = self._crypto.lookup_hash(secret.get_secret_value())
        key = self._keys.get(fingerprint)
        if key is None:
            ref = tenant_ref_for(secret)
            key = self._keys[fingerprint] = KeyRef("eval", f"eval:{ref}", ref, secret)
        if fingerprint not in self._limiters:
            self._limiters[fingerprint] = MemoryRateLimiter(self._clock, self._ceilings, rng=self._rng)
        previous = self._sessions.get(conversation_id)
        self._sessions[conversation_id] = _Session(fingerprint, self._clock.now())
        if previous is not None:
            self._forget_unused(previous.fingerprint)
        return key

    def get(self, conversation_id: str) -> KeyRef | None:
        session = self._sessions.get(conversation_id)
        if session is None:
            return None
        session.last_used = self._clock.now()
        return self._keys[session.fingerprint]

    def limiter_for(self, conversation_id: str) -> MemoryRateLimiter | None:
        session = self._sessions.get(conversation_id)
        return None if session is None else self._limiters[session.fingerprint]

    def release(self, conversation_id: str) -> None:
        session = self._sessions.pop(conversation_id, None)
        if session is not None:
            self._forget_unused(session.fingerprint)

    def sweep_idle(self, now: datetime, idle: timedelta = timedelta(days=7)) -> int:
        """Drops conversations idle for ``idle``, and returns how many."""
        expired = [cid for cid, s in self._sessions.items() if now - s.last_used >= idle]
        for conversation_id in expired:
            self.release(conversation_id)
        for fingerprint in [f for f in self._limiters if f not in self._keys]:
            del self._limiters[fingerprint]
        return len(expired)

    def _forget_unused(self, fingerprint: bytes) -> None:
        if not any(s.fingerprint == fingerprint for s in self._sessions.values()):
            self._keys.pop(fingerprint, None)
