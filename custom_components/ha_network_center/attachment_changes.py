"""Changes of a client's Wi-Fi attachment, told once they hold.

A band, a wired or Wi-Fi report, or the access point the router names can flicker between
two polls. A change counts once the new value has held for ten minutes; the first value
seen for a device is its starting point, never a change; a missing reading says nothing.
Each device tells at most a dozen such changes a day, so a roaming phone cannot fill the
Journal.

A router can also report many of its clients differently at the same moment, for instance
naming itself as the access point of every client while it gathers its mesh data again.
Such a burst is the source's event, not a move of each device: it is told once, the
devices keep their held value, and their return to it is not a change either.

The held values are kept across a Home Assistant restart (``export`` and ``restore``), so a
value that comes back after a restart is compared with the one held before it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

STABLE_SECONDS = 600
DAILY_CAP = 12
# At least this many clients of one source whose change to the same value began within
# BURST_SECONDS of each other make one event of the source.
BURST_MIN = 3
BURST_SECONDS = 120
FIELDS = ("band", "medium", "access_point")


class AttachmentTracker:
    """The held value of each device field, and the candidate that may replace it."""

    def __init__(self) -> None:
        self.held: dict[tuple[Any, str], Any] = {}
        self.candidate: dict[tuple[Any, str], tuple[Any, float]] = {}
        self.told: dict[tuple[Any, int], int] = {}
        # A value a source reported for many clients at once: no change while it lasts.
        self.absorbed: dict[tuple[Any, str], Any] = {}
        self.dirty = False

    def observe(self, node: Any, field: str, value: Any, now: float) -> tuple[Any, Any, float] | None:
        """Return (before, after, since) when a new value has held long enough to count.

        ``since`` is when the new value was first seen. The caller decides whether the
        change is told on its own (``tell``) or belongs to a burst of its source (``absorb``).
        """
        if value is None:
            return None
        key = (node, field)
        if key in self.absorbed:
            if value == self.absorbed[key]:
                return None
            del self.absorbed[key]
        if key not in self.held:
            self.held[key] = value
            self.dirty = True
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
        self.dirty = True
        del self.candidate[key]
        return before, value, pending[1]

    def tell(self, node: Any, now: float) -> bool:
        """Count one change told for the device today; False once its daily share is spent."""
        day = (node, int(now // 86400))
        if self.told.get(day, 0) >= DAILY_CAP:
            return False
        self.told[day] = self.told.get(day, 0) + 1
        # Only today's counts matter; older days are dropped as they pass.
        for stale in [item for item in self.told if item[1] < day[1]]:
            del self.told[stale]
        return True

    def absorb(self, node: Any, field: str, before: Any, after: Any) -> None:
        """Keep the device's held value: the new one is its source's, while it lasts."""
        key = (node, field)
        self.held[key] = before
        self.absorbed[key] = after
        self.dirty = True

    def forget(self, keep: set[Any]) -> None:
        """Drop the devices that left the topology."""
        for key in [key for key in self.held if key[0] not in keep]:
            self.held.pop(key, None)
            self.candidate.pop(key, None)
            self.absorbed.pop(key, None)
            self.dirty = True

    def export(self) -> dict[str, dict[str, Any]]:
        """The held values in their stored form: device, then field."""
        stored: dict[str, dict[str, Any]] = {}
        for (node, field), value in self.held.items():
            stored.setdefault(str(node), {})[field] = value
        return stored

    def restore(self, stored: Any, nodes: Mapping[str, Any]) -> int:
        """Take back stored held values of known devices; return how many damaged entries were set aside."""
        rejected = 0
        if not isinstance(stored, dict):
            return 1 if stored is not None else 0
        for node_key, fields in stored.items():
            if not isinstance(fields, dict):
                rejected += 1
                continue
            # A device removed since the values were saved has nothing left to compare.
            if (node := nodes.get(node_key)) is None:
                continue
            for field, value in fields.items():
                if field in FIELDS and isinstance(value, (str, int, float)) and not isinstance(value, bool):
                    self.held[(node, field)] = value
                else:
                    rejected += 1
        return rejected


def bursts(changes: Iterable[tuple[Any, str, Any, Any, float, Any]]) -> list[list[tuple[Any, str, Any, Any, float, Any]]]:
    """Group held changes that one source reported for many clients at once.

    Each change is (node, field, before, after, since, source). Changes of one source and one
    field to the same value whose start falls within BURST_SECONDS of the group's first make a
    burst once there are BURST_MIN of them.
    """
    groups: dict[tuple[Any, str, Any], list[tuple[Any, str, Any, Any, float, Any]]] = {}
    for change in changes:
        _node, field, _before, after, _since, source = change
        if source is None:
            continue
        groups.setdefault((source, field, after), []).append(change)
    found = []
    for members in groups.values():
        members.sort(key=lambda change: change[4])
        while members:
            first = members[0][4]
            group = [change for change in members if change[4] - first <= BURST_SECONDS]
            members = members[len(group):]
            if len(group) >= BURST_MIN:
                found.append(group)
    return found
