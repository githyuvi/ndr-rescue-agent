"""A point on the monotonic clock that an I/O call must not run past."""

from dataclasses import dataclass

from app.core.clock import Clock


@dataclass(frozen=True)
class Deadline:
    at: float  # clock.monotonic() value
    clock: Clock

    @classmethod
    def after(cls, clock: Clock, seconds: float) -> "Deadline":
        return cls(at=clock.monotonic() + seconds, clock=clock)

    def remaining(self) -> float:
        return max(0.0, self.at - self.clock.monotonic())

    def expired(self) -> bool:
        return self.remaining() <= 0.0

    def fits(self, seconds: float) -> bool:
        return self.remaining() > seconds

    def cap(self, seconds: float) -> float:
        return min(seconds, self.remaining())
