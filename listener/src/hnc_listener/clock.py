"""Two readings of time: one to measure delays, one to date what is published.

A wall clock is set, and steps when it is: a host that takes its time from the network after
the listener started moves it by days at once. Every delay the listener measures (a client
away, a client forgotten, a measure that is no longer current, the channel plan) is therefore
counted on a clock that only moves forward, and the wall clock is read only to date what is
published (`last_seen_ts`, `last_beacon_ts`, `heard_ts`, `follow_since_ts`) and to read back
what the broker retained.
"""

from __future__ import annotations

import time
from collections.abc import Callable


class Clock:
    """``now()`` measures delays; ``wall()`` and ``moment()`` pass between it and the wall clock."""

    def __init__(self, wall: Callable[[], float] = time.time, elapsed: Callable[[], float] = time.monotonic) -> None:
        self._wall = wall
        self._elapsed = elapsed

    def now(self) -> float:
        """The time delays are measured on: it only moves forward, whatever the wall clock does."""
        return self._elapsed()

    def wall(self, moment: float | None = None) -> float:
        """The wall time of ``moment`` (a reading of ``now()``), as the wall clock counts it now; of this instant by default."""
        return self._wall() if moment is None else self._wall() - (self._elapsed() - moment)
