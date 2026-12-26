"""How busy the channel of each declared radio was over the last ten minutes.

A radio announces its load in its beacons and the figure jumps from one reading to the next. The
Wi-Fi advice rests on what lasts: without this average, a piece of advice would come and go
within a minute. Kept in memory only: after a start the average begins with the first reading.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from typing import Any

from ..model.finite import is_finite

# How far back the average goes, in seconds.
WINDOW = 600


class RadioLoads:
    """The readings of the last minutes, by BSSID: when each figure was first read, and the figure."""

    def __init__(self) -> None:
        self._read: dict[str, deque[tuple[float, float]]] = {}

    def observe(self, heard: Mapping[str, Mapping[str, Any]], now: float) -> None:
        """Take in what the listeners hear at a refresh. A radio that is heard no more is forgotten."""
        kept: dict[str, deque[tuple[float, float]]] = {}
        for bssid, facts in heard.items():
            value = facts.get("utilization")
            if not is_finite(value) or not 0 <= value <= 100:
                continue
            kept[bssid] = readings = self._read.get(bssid) or deque()
            # A clock set back leaves readings of the future: the average starts again from now.
            if readings and readings[-1][0] > now:
                readings.clear()
            if not readings or readings[-1][1] != value:
                readings.append((now, float(value)))
            # A figure holds until the next one: the last one read before the window still counts in it.
            while len(readings) > 1 and readings[1][0] <= now - WINDOW:
                readings.popleft()
        self._read = kept

    def averages(self, now: float) -> dict[str, int]:
        """The share of the time each channel was busy on average, each figure counting for as long as it held."""
        found = {}
        for bssid, readings in self._read.items():
            starts = [max(start, now - WINDOW) for start, _ in readings]
            lasted = [max(0.0, end - start) for start, end in zip(starts, [*starts[1:], max(now, starts[-1])], strict=True)]
            total = sum(lasted)
            found[bssid] = round(sum(value * time for (_, value), time in zip(readings, lasted, strict=True)) / total if total else readings[-1][1])
        return found
