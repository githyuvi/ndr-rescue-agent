"""Pure rules of ingestion: the id pattern, the feed checks and the sweep pace (LLD 03 §3.2-§3.5)."""

import os
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta

PER_PAGE = 50
_DIGITS = "0123456789"
_SEQ = re.compile(r"[0-9]{1,18}")  # ndr_seq is a bigint


@dataclass(frozen=True)
class IdPattern:
    prefix: str

    def seq(self, ndr_id: str) -> int | None:
        """The number that orders the feed. None: the id does not match the pattern."""
        if not ndr_id.startswith(self.prefix):
            return None
        rest = ndr_id[len(self.prefix) :]
        return int(rest) if _SEQ.fullmatch(rest) else None


class FeedChecks:
    @staticmethod
    def learn_prefix(ids: Sequence[str]) -> str:
        """The longest common prefix without its trailing digits."""
        return os.path.commonprefix(list(ids)).rstrip(_DIGITS)

    @staticmethod
    def order_violation(
        page_ids: Sequence[str], cursor_seq: int, known: set[str], pattern: IdPattern
    ) -> bool:
        """An id we have not stored, below the highest one we have seen."""
        return any(
            (seq := pattern.seq(i)) is not None and seq < cursor_seq and i not in known for i in page_ids
        )

    @staticmethod
    def count_mismatch(total: int, known_open: int) -> bool:
        return total > known_open


def sweep_interval(last_total: int | None, full: bool, target_cycle: timedelta) -> timedelta:
    """The pause between two sweep pages. Zero in a full sweep: the P2 ceiling sets the pace."""
    if full:
        return timedelta(0)
    pages = max(1, -(-(last_total or PER_PAGE) // PER_PAGE))
    return target_cycle / pages
