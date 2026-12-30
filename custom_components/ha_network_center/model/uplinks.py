"""The cable of each access point: lost when its router sees it on Wi-Fi instead, found again when it is back.

An access point of a mesh that loses its cable goes on by Wi-Fi: it still answers and its clients
stay connected, often more slowly. Its router says so. Only an equipment an administrator
declared on a cable, and that its router has seen on that cable, can lose it: one its router
never saw that way is a declaration to review, not an event.

A change counts once it has held as long as any other Wi-Fi change (``attachment_stable_minutes``),
and is dated from the reading that first gave it. A missing reading says nothing. What is known
here is kept across a restart, so a start is neither a loss nor a return.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any, NamedTuple

from .finite import is_finite


class CableChange(NamedTuple):
    """A cable lost, or found again, dated from the first reading that said so."""

    lost: bool
    at: float
    # For a cable found again, when it had been lost.
    since: float | None = None


class Uplinks:
    """The equipment whose router has seen their cable, and since when each has gone on without it."""

    def __init__(self) -> None:
        # None while the router sees the cable, else when it was lost.
        self.known: dict[Any, float | None] = {}
        # When the other link was first read, for a change that has not held yet.
        self.candidate: dict[Any, float] = {}
        # The cables found again since an alert last asked, with the time each was.
        self.found: dict[Any, float] = {}
        # Set when what ``export`` returns has changed since it was last saved.
        self.dirty = False

    def observe(self, node: Any, medium: str | None, now: float, stable_seconds: float) -> CableChange | None:
        """Take one reading of the link of an equipment declared on a cable; return the change it confirms."""
        if medium is None:
            return None
        if node not in self.known:
            if medium == "wired":
                self.known[node] = None
                self.dirty = True
            return None
        lost_at = self.known[node]
        if (medium == "wifi") == (lost_at is not None):
            self.candidate.pop(node, None)
            return None
        first = self.candidate.setdefault(node, now)
        if now - first < stable_seconds:
            return None
        del self.candidate[node]
        self.dirty = True
        if lost_at is None:
            self.known[node] = first
            self.found.pop(node, None)
            return CableChange(True, first)
        self.known[node] = None
        self.found[node] = first
        return CableChange(False, first, lost_at)

    def lost(self) -> dict[Any, float]:
        """The equipment without their cable now, and since when."""
        return {node: at for node, at in self.known.items() if at is not None}

    def keep(self, nodes: Collection[Any]) -> None:
        """Forget those no longer declared on a cable, or removed: a setting neither loses a cable nor finds one."""
        for node in [node for node in self.known if node not in nodes]:
            del self.known[node]
            self.candidate.pop(node, None)
            self.found.pop(node, None)
            self.dirty = True

    def export(self) -> dict[str, float | None]:
        return {str(node): at for node, at in self.known.items()}

    def restore(self, stored: Any, nodes: Mapping[str, Any]) -> int:
        """Take back what ``export`` kept for the known equipment; return how many damaged entries were set aside."""
        if stored is None:
            return 0
        if not isinstance(stored, dict):
            return 1
        rejected = 0
        for key, at in stored.items():
            if at is not None and not is_finite(at):
                rejected += 1
            elif (node := nodes.get(key)) is not None:
                self.known[node] = at
        return rejected
