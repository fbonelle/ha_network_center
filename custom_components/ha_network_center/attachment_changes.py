"""Changes of a client's Wi-Fi attachment, told once they hold.

A band, a wired or Wi-Fi report, or the access point the router names can flicker between
two polls. A change counts once the new value has held for ten minutes; the first value
seen for a device is its starting point, never a change; a missing reading says nothing.
Each device tells at most a dozen such changes a day, so a roaming phone cannot fill the
Journal.
"""

from __future__ import annotations

from typing import Any

STABLE_SECONDS = 600
DAILY_CAP = 12


class AttachmentTracker:
    """The held value of each device field, and the candidate that may replace it."""

    def __init__(self) -> None:
        self.held: dict[tuple[Any, str], Any] = {}
        self.candidate: dict[tuple[Any, str], tuple[Any, float]] = {}
        self.told: dict[tuple[Any, int], int] = {}

    def observe(self, node: Any, field: str, value: Any, now: float) -> tuple[Any, Any] | None:
        """Return (before, after) when a new value has held long enough to be told."""
        if value is None:
            return None
        key = (node, field)
        if key not in self.held:
            self.held[key] = value
            return None
        if value == self.held[key]:
            self.candidate.pop(key, None)
            return None
        pending = self.candidate.get(key)
        if pending is None or pending[0] != value:
            self.candidate[key] = (value, now)
            return None
        if now - pending[1] < STABLE_SECONDS:
            return None
        before = self.held[key]
        self.held[key] = value
        del self.candidate[key]
        day = (node, int(now // 86400))
        if self.told.get(day, 0) >= DAILY_CAP:
            return None
        self.told[day] = self.told.get(day, 0) + 1
        # Only today's counts matter; older days are dropped as they pass.
        for stale in [item for item in self.told if item[1] < day[1]]:
            del self.told[stale]
        return before, value

    def forget(self, keep: set[Any]) -> None:
        """Drop the devices that left the topology."""
        for key in [key for key in self.held if key[0] not in keep]:
            self.held.pop(key, None)
            self.candidate.pop(key, None)
