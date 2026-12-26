"""Which frequencies the card listens on, one after the other.

One card hears one channel at a time. While a declared BSSID has not been found, or has
stopped beaconing where it was, the card sweeps every usable frequency; otherwise it stays
on the frequencies of the declared radios it heard. A full sweep also runs every six hours,
so that a radio which changed channel without going silent is found again.

A listener may be told one radio to follow (the BSSIDs that radio broadcasts). It then stays
on the frequency of that radio, where it hears every client of the radio all the time, and
leaves the other radios aside. A followed radio that falls silent (it changed channel, or
stopped) is searched on every frequency, pass after pass, until it is heard again.

The plan holds no clock: the caller gives it the time and the radios it knows.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

FULL_SWEEP_EVERY = 6 * 3600.0
# A radio whose last beacon is older than this is looked for again by a sweep.
STALE_AFTER = 600.0
# A BSSID a sweep did not find is looked for again soon, then less and less often: after this
# long the first time, twice as long after each sweep that misses it again, up to the longest
# wait. A radio that was only missed (a beacon lost, an access point that was starting) is then
# back within minutes, and one that is out of reach costs a sweep every half hour.
RETRY_UNHEARD_FIRST = 60.0
RETRY_UNHEARD_AFTER = 1800.0
# The sweeps a radio is counted as missed: beyond these doublings the wait is the longest one.
_MISSED_MOST = 16
# A followed radio whose last beacon is older than this is searched on every frequency.
# A radio beacons about ten times a second: thirty seconds of silence is no missed beacon.
FOLLOW_LOST_AFTER = 30.0


@dataclass(slots=True)
class HopPlan:
    """Frequencies to cycle through, and when a sweep of every frequency is due."""

    frequencies: tuple[int, ...]
    last_full_sweep: float | None = None
    searched_at: dict[str, float] = field(default_factory=dict)
    # How many sweeps in a row did not find each BSSID.
    missed: dict[str, int] = field(default_factory=dict)
    # Why the pass last asked for is a sweep of every frequency, for the log; None when it is none.
    reason: str | None = None

    def cycle(
        self,
        now: float,
        declared: frozenset[str],
        heard: Mapping[str, tuple[int, float]],
        follow: frozenset[str] = frozenset(),
        announced: Mapping[str, int] | None = None,
    ) -> tuple[tuple[int, ...], bool]:
        """The frequencies of the next pass, and whether that pass is a sweep.

        ``heard`` maps a BSSID to the frequency and time of its last beacon. ``follow`` holds
        the BSSIDs of the radio to follow, those that are declared: the pass is then the one
        frequency of that radio while it is heard, and a sweep that searches it otherwise.
        ``announced`` maps a BSSID to the frequency its radio said it is about to move to: that
        frequency joins the pass beside the one the radio is on, which stays until the radio is
        heard elsewhere. An announcement can add a frequency to listen on, never take one away.
        """
        self.reason = None
        if not declared or not self.frequencies:
            return (), False
        if follow:
            found = self.followed_frequency(now, heard, follow)
            if found is not None:
                return self._with_announced((found,), follow, announced), False
            self.reason = "followed_radio_silent"
            return self.frequencies, True
        focus = sorted({heard[b][0] for b in declared if b in heard and heard[b][0] in self.frequencies})
        self.reason = self._sweep_due(now, declared, heard) if focus else "no_radio_heard"
        if self.reason is not None:
            return self.frequencies, True
        return self._with_announced(tuple(focus), declared, announced), False

    def _with_announced(self, cycle: tuple[int, ...], wanted: frozenset[str], announced: Mapping[str, int] | None) -> tuple[int, ...]:
        """``cycle`` with the frequencies the radios of ``wanted`` announced they move to, where the card can listen."""
        extra = {frequency for bssid, frequency in (announced or {}).items() if bssid in wanted and frequency in self.frequencies}
        return tuple(sorted(extra.union(cycle))) if extra - set(cycle) else cycle

    def followed_frequency(self, now: float, heard: Mapping[str, tuple[int, float]], follow: frozenset[str]) -> int | None:
        """Where the followed radio is heard now: the frequency of its latest beacon, None once it is silent."""
        fresh = [
            (heard[bssid][1], heard[bssid][0])
            for bssid in follow
            if bssid in heard and heard[bssid][0] in self.frequencies and now - heard[bssid][1] < FOLLOW_LOST_AFTER
        ]
        return max(fresh)[1] if fresh else None

    def swept(self, now: float, declared: frozenset[str], found: frozenset[str] = frozenset()) -> None:
        """Record a completed sweep of every frequency, and the declared BSSIDs it heard."""
        self.last_full_sweep = now
        for bssid in declared:
            self.searched_at[bssid] = now
            if bssid in found:
                self.missed.pop(bssid, None)
            else:
                # Counted no further than the longest wait needs: the count never grows without end.
                self.missed[bssid] = min(self.missed.get(bssid, 0) + 1, _MISSED_MOST)
        for bssid in list(self.searched_at):
            if bssid not in declared:
                del self.searched_at[bssid]
                self.missed.pop(bssid, None)

    def retry_after(self, bssid: str) -> float:
        """How long after a sweep that did not find ``bssid`` the next one looks for it."""
        doublings = min(max(self.missed.get(bssid, 1) - 1, 0), _MISSED_MOST)
        return min(RETRY_UNHEARD_FIRST * 2 ** doublings, RETRY_UNHEARD_AFTER)

    def _sweep_due(self, now: float, declared: frozenset[str], heard: Mapping[str, tuple[int, float]]) -> str | None:
        """Why a sweep of every frequency is due, None when none is."""
        if self.last_full_sweep is None:
            return "first_sweep"
        if now - self.last_full_sweep >= FULL_SWEEP_EVERY:
            return "periodic"
        for bssid in declared:
            found = heard.get(bssid)
            if found is not None and now - found[1] < STALE_AFTER:
                continue
            searched = self.searched_at.get(bssid)
            if searched is None or now - searched >= self.retry_after(bssid):
                return "radio_silent" if found is not None else "radio_not_found"
        return None
