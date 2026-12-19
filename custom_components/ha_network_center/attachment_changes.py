"""Changes of a client's Wi-Fi attachment, told once they hold.

A band, a wired or Wi-Fi report, or the access point the router names can flicker between
two polls. A change counts once the new value has held for ten minutes; the first value
seen for a device is its starting point, never a change; a missing reading says nothing.
Each device tells at most a dozen such changes a day, so a roaming phone cannot fill the
Journal. These figures are the defaults of thresholds an administrator may change
(Configuration › Thresholds); the tracker reads them from ``limits`` at each reading.

A router can also report many of its clients differently at about the same moment, for
instance naming itself as the access point of every client while it gathers its mesh data
again. Such a burst is the source's event, not a move of each device, and it is told like
a problem in a supervision tool: once when it starts, with the number of clients, then as
in progress with the number of clients still reported that way, then once when it ends,
with its duration. It has no time limit: it stays open until the last client left it.

- A client that comes back to the value it held before the burst is never told, however
  long it took: only the count of the burst goes down.
- A client that leaves the burst for another value is told with the value it held before
  the burst, not with the router's.
- A client the router no longer reports (switched off, or without that reading) does not
  hold the end of the burst; neither does a client removed from the topology. A client
  whose source says nothing at all (an unavailable tracker) still counts: nothing says it left.

What each device holds, the value a burst replaced and the bursts themselves are kept across
a Home Assistant restart (``export`` and ``restore``): a start is not a change, a return
after a start is as silent as before it, and a burst is still in progress after it.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field as data_field
from math import isfinite
from typing import Any, NamedTuple
from uuid import uuid4

from .thresholds import (
    ATTACHMENT_DAILY_LINES, ATTACHMENT_STABLE_MINUTES, BURST_MIN_CLIENTS, BURST_WINDOW_MINUTES, DEFAULTS,
)

FIELDS = ("band", "medium", "access_point")
# Ended bursts are kept this long, for the Journal days they were open on, and this many at most.
ENDED_SECONDS = 40 * 86400
ENDED_LIMIT = 50
# How a client left a burst: back to the value it held before, or to another one.
RETURNED = "returned"
MOVED = "moved"
# Marks a device field no value was ever held for (None is a reading like another once held).
_NEVER: Any = object()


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


@dataclass
class Burst:
    """One source reporting the same new value for many of its clients at once."""

    burst_id: str
    source: Any
    field: str
    after: Any
    # When the earliest change of the burst began, and how many clients it counted when told.
    started: float
    total: int
    # The value each client held before, for the clients still in the topology.
    members: dict[Any, Any] = data_field(default_factory=dict)
    # The clients that left, with how (RETURNED or MOVED) and when.
    left: dict[Any, tuple[str, float]] = data_field(default_factory=dict)
    # How many clients are still reported that way, as of the last reading.
    remaining: int = 0
    # Since when no client is reported that way, and when the burst ended.
    empty_since: float | None = None
    ended: float | None = None

    @property
    def nodes(self) -> tuple[Any, ...]:
        return tuple(self.members)

    def count(self, kind: str) -> int:
        """How many clients left the burst that way."""
        return sum(1 for how, _ in self.left.values() if how == kind)

    def remaining_at(self, at: float) -> int:
        """How many clients had not left the burst at a past moment."""
        return max(self.total - sum(1 for _, when in self.left.values() if when <= at), 0)

    def payload(self) -> dict[str, Any]:
        """What the Journal reads of the burst."""
        return {"id": self.burst_id, "source": str(self.source), "field": self.field, "after": self.after,
                "started": self.started, "ended": self.ended, "total": self.total, "remaining": self.remaining,
                "returned": self.count(RETURNED), "moved": self.count(MOVED),
                "left": sorted(when for _, when in self.left.values())}


def _plain(value: Any) -> bool:
    """Whether a stored value is one a field can hold: text or a finite number."""
    if isinstance(value, bool):
        return False
    return isinstance(value, str) or (isinstance(value, (int, float)) and isfinite(value))


def _moment(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


class AttachmentTracker:
    """The held value of each device field, the candidate that may replace it, and the bursts of the sources."""

    def __init__(self, limits: Mapping[str, float] = DEFAULTS) -> None:
        # The thresholds in force; the coordinator replaces them when an administrator changes one.
        self.limits = limits
        self.held: dict[tuple[Any, str], Any] = {}
        # The value seen since, when it was first seen, and the source that reports the device.
        self.candidate: dict[tuple[Any, str], tuple[Any, float, Any]] = {}
        self.told: dict[tuple[Any, int], int] = {}
        # The value a burst replaced, and that burst: coming back to it is never a change.
        self.returning: dict[tuple[Any, str], tuple[Any, str | None]] = {}
        # The bursts in progress, by identifier, and the ended ones, oldest first.
        self.bursts: dict[str, Burst] = {}
        self.ended: list[Burst] = []
        # The fields a source answers about without giving a value, as of the last reading.
        self.unreported: set[tuple[Any, str]] = set()
        # Set when what ``export`` returns has changed since it was last saved.
        self.dirty = False

    @property
    def stable_seconds(self) -> float:
        return self.limits[ATTACHMENT_STABLE_MINUTES] * 60

    @property
    def burst_seconds(self) -> float:
        return self.limits[BURST_WINDOW_MINUTES] * 60

    def observe(self, node: Any, field: str, value: Any, now: float, source: Any = None, answered: bool = False) -> Change | None:
        """Return the change once a new value has held long enough to count.

        ``answered`` says that the source reports on the device now: without a value, the
        device is then no longer reported that way. The caller passes every change of one
        refresh to ``settle``, which tells the bursts of a source apart from the changes of
        a single device, then calls ``progress``.
        """
        # Called for every client and field at every refresh: an unchanged reading costs one lookup.
        key = (node, field)
        if value is None:
            # Only a burst in progress asks whether a source stopped reporting a reading.
            if self.bursts:
                if answered:
                    self.unreported.add(key)
                else:
                    self.unreported.discard(key)
            elif self.unreported:
                self.unreported.clear()
            return None
        if self.unreported:
            self.unreported.discard(key)
        held = self.held.get(key, _NEVER)
        if held is _NEVER:
            self.held[key] = value
            self.dirty = True
            return None
        if value == held:
            if self.candidate:
                self.candidate.pop(key, None)
            return None
        pending = self.candidate.get(key)
        if pending is None or pending[0] != value:
            self.candidate[key] = (value, now, source)
            return None
        if now - pending[1] < self.stable_seconds:
            return None
        before = held
        self.held[key] = value
        self.dirty = True
        del self.candidate[key]
        replaced = self.returning.pop(key, None)
        if replaced is None:
            return Change(node, field, before, value, pending[1], source)
        origin, burst_id = replaced
        how = RETURNED if value == origin else MOVED
        self._leave(burst_id, node, how, now)
        if how == RETURNED:
            # Back to the value held before its source's burst: only the count of the burst moves.
            return None
        # Out of the burst on another value: told from the value held before the burst.
        return Change(node, field, origin, value, pending[1], source)

    def _leave(self, burst_id: str | None, node: Any, how: str, now: float) -> None:
        burst = self.bursts.get(burst_id) if burst_id else None
        if burst is not None and node in burst.members and node not in burst.left:
            burst.left[node] = (how, now)

    def settle(self, changes: Iterable[Change], now: float) -> tuple[list[Burst], list[Change]]:
        """Split the changes of one refresh into the bursts a source starts and the others.

        Changes of one source and one field to the same value whose start falls within the
        burst window of the earliest make a burst once enough clients are in it. The clients
        of that source still waiting for the same value to hold, seen within the same
        window, belong to it too: a refresh confirms only the changes that began at the same
        moment, and a router's report can spread over several refreshes. Every client of a
        burst takes the new value now and none is told on its own.
        """
        groups: dict[tuple[Any, str, Any], list[Change]] = {}
        single: list[Change] = []
        for change in changes:
            if change.source is None:
                single.append(change)
            else:
                groups.setdefault((change.source, change.field, change.after), []).append(change)
        started: list[Burst] = []
        window = self.burst_seconds
        for (source, field, after), members in groups.items():
            members.sort(key=lambda change: change.since)
            while members:
                first = members[0].since
                group = [change for change in members if change.since - first <= window]
                members = members[len(group):]
                waiting = [key for key, (value, start, origin) in self.candidate.items()
                           if key[1] == field and value == after and origin == source
                           and abs(start - first) <= window]
                if len(group) + len(waiting) < self.limits[BURST_MIN_CLIENTS]:
                    single.extend(group)
                    continue
                burst = Burst(uuid4().hex, source, field, after, first, len(group) + len(waiting))
                for change in group:
                    burst.members[change.node] = change.before
                    self.returning[(change.node, field)] = (change.before, burst.burst_id)
                for key in waiting:
                    # A client already out of an earlier burst keeps the value it held before that one.
                    earlier = self.returning.get(key)
                    origin = earlier[0] if earlier is not None else self.held[key]
                    if earlier is not None:
                        self._leave(earlier[1], key[0], MOVED, now)
                    burst.members[key[0]] = origin
                    self.returning[key] = (origin, burst.burst_id)
                    self.held[key] = after
                    del self.candidate[key]
                burst.remaining = len(burst.members)
                self.bursts[burst.burst_id] = burst
                self.dirty = True
                started.append(burst)
        return started, single

    def progress(self, now: float) -> list[Burst]:
        """Count the clients each burst still holds and return the bursts that ended.

        A burst ends once no client has been reported that way for as long as a change
        takes to count: a router that restarts reports every client as absent for a moment.
        The end is dated from the moment the last client left.
        """
        finished: list[Burst] = []
        for burst in list(self.bursts.values()):
            remaining = sum(1 for node in burst.members
                            if node not in burst.left and (node, burst.field) not in self.unreported
                            and self.held.get((node, burst.field)) == burst.after)
            if remaining != burst.remaining:
                burst.remaining = remaining
                self.dirty = True
            if remaining:
                if burst.empty_since is not None:
                    burst.empty_since = None
                    self.dirty = True
                continue
            if burst.empty_since is None:
                burst.empty_since = now
                self.dirty = True
            if now - burst.empty_since >= self.stable_seconds:
                burst.ended = burst.empty_since
                del self.bursts[burst.burst_id]
                self.ended.append(burst)
                self.dirty = True
                finished.append(burst)
        kept = [burst for burst in self.ended if burst.ended is not None and now - burst.ended < ENDED_SECONDS][-ENDED_LIMIT:]
        if len(kept) != len(self.ended):
            self.ended = kept
            self.dirty = True
        return finished

    def journal(self) -> list[dict[str, Any]]:
        """The bursts in progress and the recently ended ones, as the Journal reads them."""
        return [burst.payload() for burst in (*self.ended, *self.bursts.values())]

    def tell(self, node: Any, now: float) -> bool:
        """Count one change told for the device today; False once its daily share is spent."""
        day = (node, int(now // 86400))
        if self.told.get(day, 0) >= self.limits[ATTACHMENT_DAILY_LINES]:
            return False
        self.told[day] = self.told.get(day, 0) + 1
        # Only today's counts matter; older days are dropped as they pass.
        for stale in [item for item in self.told if item[1] < day[1]]:
            del self.told[stale]
        return True

    def forget(self, keep: Collection[Any]) -> None:
        """Drop the devices that left the topology: they hold no burst open.

        The caller asks once for each topology, not at every refresh.
        """
        for key in [key for key in self.held if key[0] not in keep]:
            self.held.pop(key, None)
            self.candidate.pop(key, None)
            self.returning.pop(key, None)
            self.unreported.discard(key)
            self.dirty = True
        for burst in self.bursts.values():
            for node in [node for node in burst.members if node not in keep]:
                del burst.members[node]
                burst.left.pop(node, None)
                self.dirty = True

    def export(self) -> dict[str, Any]:
        """What is kept across a restart: the held values, those a burst replaced, and the bursts."""
        held: dict[str, dict[str, Any]] = {}
        for (node, field), value in self.held.items():
            held.setdefault(str(node), {})[field] = value
        returning: dict[str, dict[str, Any]] = {}
        for (node, field), (value, burst_id) in self.returning.items():
            returning.setdefault(str(node), {})[field] = [value, burst_id]
        bursts = [{"id": burst.burst_id, "source": str(burst.source), "field": burst.field, "after": burst.after,
                   "started": burst.started, "total": burst.total,
                   "members": {str(node): before for node, before in burst.members.items()},
                   "left": {str(node): [how, when] for node, (how, when) in burst.left.items()},
                   "empty_since": burst.empty_since, "ended": burst.ended}
                  for burst in (*self.ended, *self.bursts.values())]
        return {"held": held, "returning": returning, "bursts": bursts}

    def _restore_burst(self, item: Any, nodes: Mapping[str, Any]) -> bool:
        """Take back one stored burst; False when it is damaged."""
        if not isinstance(item, dict):
            return False
        burst_id, source, field, after = item.get("id"), item.get("source"), item.get("field"), item.get("after")
        started, total, ended, empty = item.get("started"), item.get("total"), item.get("ended"), item.get("empty_since")
        members, left = item.get("members"), item.get("left")
        if (not isinstance(burst_id, str) or not burst_id or not isinstance(source, str) or field not in FIELDS
                or not _plain(after) or not _moment(started) or not isinstance(total, int) or isinstance(total, bool)
                or total < 1 or not isinstance(members, dict) or not isinstance(left, dict)
                or not (ended is None or _moment(ended)) or not (empty is None or _moment(empty))):
            return False
        burst = Burst(burst_id, source, field, after, float(started or 0), total, empty_since=empty, ended=ended)
        for node_key, before in members.items():
            # A client removed since the burst was saved no longer holds it open.
            if (node := nodes.get(node_key)) is not None and _plain(before):
                burst.members[node] = before
        for node_key, how in left.items():
            if ((node := nodes.get(node_key)) in burst.members and isinstance(how, list) and len(how) == 2
                    and how[0] in (RETURNED, MOVED) and _moment(how[1])):
                burst.left[node] = (how[0], float(how[1]))
        burst.remaining = sum(1 for node in burst.members if node not in burst.left)
        if ended is None:
            self.bursts[burst_id] = burst
        else:
            self.ended.append(burst)
        return True

    def restore(self, stored: Any, nodes: Mapping[str, Any]) -> int:
        """Take back what ``export`` kept for the known devices; return how many damaged entries were set aside."""
        if stored is None:
            return 0
        if not isinstance(stored, dict):
            return 1
        rejected = 0
        bursts = stored.get("bursts", [])
        if isinstance(bursts, list):
            rejected += sum(1 for item in bursts if not self._restore_burst(item, nodes))
        else:
            rejected += 1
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
                            and (value[1] is None or isinstance(value[1], str) or _moment(value[1]))):
                        # A burst told before bursts were kept has no identifier: the return stays silent all the same.
                        self.returning[(node, field)] = (value[0], value[1] if isinstance(value[1], str) else None)
                    else:
                        rejected += 1
        # A replaced value without the value that replaced it has nothing to return from.
        for key in [key for key in self.returning if key not in self.held]:
            del self.returning[key]
            rejected += 1
        return rejected
