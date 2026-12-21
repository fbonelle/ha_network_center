"""Which frequencies the card listens on, one after the other.

One card hears one channel at a time. While a declared BSSID has not been found, or has
stopped beaconing where it was, the card sweeps every usable frequency; otherwise it stays
on the frequencies of the declared radios it heard. A full sweep also runs every six hours,
so that a radio which changed channel without going silent is found again.

The plan holds no clock: the caller gives it the time and the radios it knows.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

FULL_SWEEP_EVERY = 6 * 3600.0
# A radio whose last beacon is older than this is looked for again by a sweep.
STALE_AFTER = 600.0
# A BSSID a sweep did not find is looked for again after this long.
RETRY_UNHEARD_AFTER = 1800.0


@dataclass(slots=True)
class HopPlan:
    """Frequencies to cycle through, and when a sweep of every frequency is due."""

    frequencies: tuple[int, ...]
    last_full_sweep: float | None = None
    searched_at: dict[str, float] = field(default_factory=dict)

    def cycle(self, now: float, declared: frozenset[str], heard: Mapping[str, tuple[int, float]]) -> tuple[tuple[int, ...], bool]:
        """The frequencies of the next pass, and whether that pass is a sweep.

        ``heard`` maps a BSSID to the frequency and time of its last beacon.
        """
        if not declared or not self.frequencies:
            return (), False
        focus = sorted({heard[b][0] for b in declared if b in heard and heard[b][0] in self.frequencies})
        if not focus or self._sweep_due(now, declared, heard):
            return self.frequencies, True
        return tuple(focus), False

    def swept(self, now: float, declared: frozenset[str]) -> None:
        """Record a completed sweep of every frequency."""
        self.last_full_sweep = now
        for bssid in declared:
            self.searched_at[bssid] = now
        for bssid in list(self.searched_at):
            if bssid not in declared:
                del self.searched_at[bssid]

    def _sweep_due(self, now: float, declared: frozenset[str], heard: Mapping[str, tuple[int, float]]) -> bool:
        if self.last_full_sweep is None or now - self.last_full_sweep >= FULL_SWEEP_EVERY:
            return True
        for bssid in declared:
            found = heard.get(bssid)
            if found is not None and now - found[1] < STALE_AFTER:
                continue
            searched = self.searched_at.get(bssid)
            if searched is None or now - searched >= RETRY_UNHEARD_AFTER:
                return True
        return False
