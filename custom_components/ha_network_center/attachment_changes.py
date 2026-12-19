"""Changes of a client's Wi-Fi attachment, told once they hold.

A band, a wired or Wi-Fi report, or the access point the router names can flicker between
two polls. A change counts once the new value has held for ten minutes; the first value
seen for a device is its starting point, never a change; a missing reading says nothing.
Each device tells at most a dozen such changes a day, so a roaming phone cannot fill the
Journal.

A router can also report many of its clients differently at about the same moment, for
instance naming itself as the access point of every client while it gathers its mesh data
again. Such a burst is the source's event, not a move of each device: it is told once. The
devices take the new value, which is what their source says now, and their return to the
value they held before, within a day, is not a change either.

What each device holds, and the value a burst replaced, are kept across a Home Assistant
restart (``export`` and ``restore``): a start is not a change, and a return after a start
is as silent as before it.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from math import isfinite
from typing import Any, NamedTuple

STABLE_SECONDS = 600
DAILY_CAP = 12
# At least this many clients of one source whose change to the same value began within
# BURST_SECONDS of each other make one event of the source.
BURST_MIN = 3
BURST_SECONDS = 120
# How long after a burst a device's return to the value it held before stays untold.
RETURN_SECONDS = 86400
FIELDS = ("band", "medium", "access_point")


class Change(NamedTuple):
    """A new value of one device field that has held long enough to count."""

    node: Any
    field: str
    before: Any
    after: Any
    # When the new value was first seen.
    since: float
    # The router that reports the device, when one does.
    source: Any


class Burst(NamedTuple):
    """One source reporting the same new value for many of its clients at once."""

    source: Any
    field: str
    after: Any
    nodes: tuple[Any, ...]


def _plain(value: Any) -> bool:
    """Whether a stored value is one a field can hold: text or a finite number."""
    if isinstance(value, bool):
        return False
    return isinstance(value, str) or (isinstance(value, (int, float)) and isfinite(value))


class AttachmentTracker:
    """The held value of each device field, and the candidate that may replace it."""

    def __init__(self) -> None:
        self.held: dict[tuple[Any, str], Any] = {}
        # The value seen since, when it was first seen, and the source that reports the device.
        self.candidate: dict[tuple[Any, str], tuple[Any, float, Any]] = {}
        self.told: dict[tuple[Any, int], int] = {}
        # The value a burst replaced and when: coming back to it within a day is not a change.
        self.returning: dict[tuple[Any, str], tuple[Any, float]] = {}
        # Set when what ``export`` returns has changed since it was last saved.
        self.dirty = False

    def observe(self, node: Any, field: str, value: Any, now: float, source: Any = None) -> Change | None:
        """Return the change once a new value has held long enough to count.

        The caller passes every change of one refresh to ``settle``, which tells the bursts
        of a source apart from the changes of a single device.
        """
        if value is None:
            return None
        key = (node, field)
        if key not in self.held:
            self.held[key] = value
            self.dirty = True
            return None
        if value == self.held[key]:
            self.candidate.pop(key, None)
            return None
        pending = self.candidate.get(key)
        if pending is None or pending[0] != value:
            self.candidate[key] = (value, now, source)
            return None
        if now - pending[1] < STABLE_SECONDS:
            return None
        before = self.held[key]
        self.held[key] = value
        self.dirty = True
        del self.candidate[key]
        replaced = self.returning.pop(key, None)
        if replaced is not None and value == replaced[0] and pending[1] - replaced[1] < RETURN_SECONDS:
            # Back to the value held before its source's burst: the end of that event.
            return None
        return Change(node, field, before, value, pending[1], source)

    def settle(self, changes: Iterable[Change], now: float) -> tuple[list[Burst], list[Change]]:
        """Split the changes of one refresh into the bursts of a source and the others.

        Changes of one source and one field to the same value whose start falls within
        BURST_SECONDS of the earliest make a burst once BURST_MIN clients are in it. The
        clients of that source still waiting for the same value to hold, seen within the
        same window, belong to it too: a refresh confirms only the changes that began at
        the same moment, and a router's report can spread over several refreshes. Every
        client of a burst takes the new value now and none is told on its own.
        """
        groups: dict[tuple[Any, str, Any], list[Change]] = {}
        single: list[Change] = []
        for change in changes:
            if change.source is None:
                single.append(change)
            else:
                groups.setdefault((change.source, change.field, change.after), []).append(change)
        bursts: list[Burst] = []
        for (source, field, after), members in groups.items():
            members.sort(key=lambda change: change.since)
            while members:
                first = members[0].since
                group = [change for change in members if change.since - first <= BURST_SECONDS]
                members = members[len(group):]
                waiting = [key for key, (value, start, origin) in self.candidate.items()
                           if key[1] == field and value == after and origin == source
                           and abs(start - first) <= BURST_SECONDS]
                if len(group) + len(waiting) < BURST_MIN:
                    single.extend(group)
                    continue
                for change in group:
                    self.returning[(change.node, field)] = (change.before, now)
                for key in waiting:
                    self.returning[key] = (self.held[key], now)
                    self.held[key] = after
                    del self.candidate[key]
                self.dirty = True
                bursts.append(Burst(source, field, after, (*(change.node for change in group), *(key[0] for key in waiting))))
        return bursts, single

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

    def forget(self, keep: set[Any]) -> None:
        """Drop the devices that left the topology."""
        for key in [key for key in self.held if key[0] not in keep]:
            self.held.pop(key, None)
            self.candidate.pop(key, None)
            self.returning.pop(key, None)
            self.dirty = True

    def export(self) -> dict[str, dict[str, dict[str, Any]]]:
        """What is kept across a restart: the held values and those a burst replaced, by device then field."""
        held: dict[str, dict[str, Any]] = {}
        for (node, field), value in self.held.items():
            held.setdefault(str(node), {})[field] = value
        returning: dict[str, dict[str, Any]] = {}
        for (node, field), (value, at) in self.returning.items():
            returning.setdefault(str(node), {})[field] = [value, at]
        return {"held": held, "returning": returning}

    def restore(self, stored: Any, nodes: Mapping[str, Any]) -> int:
        """Take back what ``export`` kept for the known devices; return how many damaged entries were set aside."""
        if stored is None:
            return 0
        if not isinstance(stored, dict):
            return 1
        rejected = 0
        for part in ("held", "returning"):
            devices = stored.get(part, {})
            if not isinstance(devices, dict):
                rejected += 1
                continue
            for node_key, fields in devices.items():
                if not isinstance(fields, dict):
                    rejected += 1
                    continue
                # A device removed since the values were saved has nothing left to compare.
                if (node := nodes.get(node_key)) is None:
                    continue
                for field, value in fields.items():
                    if field not in FIELDS:
                        rejected += 1
                    elif part == "held" and _plain(value):
                        self.held[(node, field)] = value
                    elif (part == "returning" and isinstance(value, list) and len(value) == 2 and _plain(value[0])
                            and _plain(value[1]) and not isinstance(value[1], str)):
                        self.returning[(node, field)] = (value[0], float(value[1]))
                    else:
                        rejected += 1
        # A replaced value without the value that replaced it has nothing to return from.
        for key in [key for key in self.returning if key not in self.held]:
            del self.returning[key]
            rejected += 1
        return rejected
