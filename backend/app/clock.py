"""Server-authoritative clock (injectable for tests).

* ``system`` (default): real UTC time from the server.
* ``fixed:<ISO-8601>``: a frozen demo instant; every call to :meth:`now`
  advances by one second, like the Stage 2 mock ``DemoClock.now + n s``.
  Used by tests so that dates, expiry and ordering are deterministic.

Clients never send timestamps that the server trusts: every stored time
comes from this clock.
"""

from __future__ import annotations

import threading
from datetime import date, datetime, timedelta, timezone

UTC = timezone.utc
IST = timezone(timedelta(hours=5, minutes=30))

# Stage 1/2 demo "now": 28 Nov 2026 10:00 IST = 04:30 UTC (core/demo_clock.dart).
DEMO_NOW = datetime(2026, 11, 28, 4, 30, tzinfo=UTC)


def parse_instant(value: str) -> datetime:
    value = value.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


class Clock:
    def now(self) -> datetime:  # pragma: no cover - interface
        raise NotImplementedError

    def peek(self) -> datetime:
        """Current time without advancing a fixed clock (read-only checks)."""
        return self.now()

    def today(self) -> datetime:
        """UTC midnight of the current (UTC) day."""
        n = self.peek()
        return datetime(n.year, n.month, n.day, tzinfo=UTC)

    @property
    def description(self) -> str:
        return type(self).__name__


class SystemClock(Clock):
    def now(self) -> datetime:
        return datetime.now(UTC)

    @property
    def description(self) -> str:
        return "system"


class FixedClock(Clock):
    """Frozen base instant + one second per :meth:`now` call (thread-safe)."""

    def __init__(self, base: datetime = DEMO_NOW) -> None:
        self.base = base.astimezone(UTC)
        self._ticks = 0
        self._lock = threading.Lock()

    def now(self) -> datetime:
        with self._lock:
            self._ticks += 1
            return self.base + timedelta(seconds=self._ticks)

    def peek(self) -> datetime:
        return self.base

    @property
    def description(self) -> str:
        return f"fixed:{self.base.isoformat()}"


def clock_from_setting(value: str) -> Clock:
    value = (value or "system").strip()
    if value == "system":
        return SystemClock()
    if value == "demo":
        return FixedClock(DEMO_NOW)
    if value.startswith("fixed:"):
        return FixedClock(parse_instant(value[len("fixed:"):]))
    raise ValueError(f"Unknown PHARMA_CLOCK value {value!r} (use system, demo or fixed:<iso>)")


def date_only(d: datetime | date) -> datetime:
    if isinstance(d, datetime):
        d = d.astimezone(UTC)
    return datetime(d.year, d.month, d.day, tzinfo=UTC)
