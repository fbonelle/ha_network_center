"""Whether the access point a router names for a client still stands against what a Wi-Fi listener hears.

A router's integration names the access point of each client. It is usually right, and quicker
than a listener that shares its time between the channels. It can also be wrong for as long as
it runs: an integration that failed to read a mesh once may name the router itself for every
client until it is reloaded. A listener then hears frames that contradict it, and a frame is a
proof: the client exchanged it with that access point, at that moment.

The most recent proof wins, never the listener as such. What it says of a client dates from its
last frame, up to its away delay ago, and it does not hear every band: a phone that has just
moved to a 6 GHz radio stays, for the listener, where it was. A frame therefore counts against
a router only when it was heard after the router began to say what it says, and when the router
said it again since. Nor does a listener know which equipment a BSSID belongs to: the topology
says so, and may be wrong. A BSSID counts once the router and the listener have agreed on a
client heard with it for longer than a listener may miss a client: it was then heard with it
while the router said the same.

- **Many clients at once.** When ``enough`` clients, all named under one access point of one
  router and contradicted since about the same moment (``window``), were each heard elsewhere
  that way, the router no longer reads its access points. Once that has held for
  ``DOUBT_SECONDS`` what it says of that access point is doubted: a client it names there is
  placed where a listener hears it, and one no listener hears, if the router only names it
  there since then, stays where it was last known to be. The doubt ends as soon as the router says otherwise.
- **One client.** A listener publishes the time of a frame only when a client joins, moves or
  comes back. Without it, the contradiction has to outlast the away delay of the listener:
  past it, the listener has necessarily heard the client there again. The same delay tells
  when an equipment declared under one access point is really heard under another.

This module decides and keeps the time. It reads nothing of Home Assistant. Only the BSSIDs
agreed on are kept across a restart (``agreed``): a router that is still wrong is found wrong again.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, NamedTuple

from ..model.declared_radios import bssid

# How long the contradiction of many clients has to hold: a router read every half minute has
# then followed clients that really moved together.
DOUBT_SECONDS = 60
# A frame proves something against a router when it is later than what the router says by this
# much: the two times come from two clocks.
PROOF_MARGIN_SECONDS = 10
# How long a router has to be wrong before somebody is asked to look: one that has just started
# names itself for a few minutes and corrects itself.
REPORTED_SECONDS = 600
# What is added to the away delay of a listener before a client is believed heard again.
AWAY_MARGIN_SECONDS = 120
# The longest time between two refreshes, which come every few seconds, before what was followed is forgotten.
BREAK_SECONDS = 120


class HeardAt(NamedTuple):
    """Where a listener hears a client now."""

    access_point: str
    bssid: str
    # When its last frame was heard, when the listener dates one.
    frame_at: float | None
    # Since when that listener listens without a break.
    listening_since: float
    listener: str


class Named(NamedTuple):
    """What a router says of one client now."""

    access_point: str
    router: str
    # When the router last said it.
    said_at: float
    # The access point the client was last known under before, and when.
    before: tuple[str, float] | None
    # The tracker that says it: another one follows another address of the equipment.
    tracker: str


@dataclass(slots=True)
class Claim:
    """What one router has said of one client without a break, and what contradicts it."""

    access_point: str
    router: str
    tracker: str
    since: float
    # Where the client was last known to be, by anything but this claim.
    known: tuple[str, float] | None
    # Where a listener hears the client instead, and since when.
    elsewhere: str | None = None
    elsewhere_since: float = 0.0
    # The listener that hears it there.
    listener: str = ""
    # Whether a frame heard there proves the router wrong.
    proved: bool = False
    # The BSSID a listener hears it with where the router says, and since when.
    agreed: tuple[str, float] | None = None


class Doubt(NamedTuple):
    """An access point a router names for clients that are not there."""

    router: str
    access_point: str
    # How many clients it is wrong about now.
    clients: int
    # Whether it has lasted long enough to be reported.
    lasting: bool = False


class Placed(NamedTuple):
    """What the listeners change to what the routers say, for one refresh."""

    # The clients to place where a listener hears them, whatever their router names.
    heard: frozenset[Any]
    # The clients no listener hears while their router is doubted: where they were last known, and when.
    kept: Mapping[Any, tuple[str, float]]
    doubts: tuple[Doubt, ...]


def together(moments: Iterable[float], size: int, window: float) -> bool:
    """Whether ``size`` of these moments fall within ``window`` seconds of one another."""
    found = sorted(moments)
    return any(end - start <= window for start, end in zip(found, found[size - 1:], strict=False))


class NamedAccessPoints:
    """Follows what the routers name and what the listeners hear, from one refresh to the next."""

    def __init__(self) -> None:
        # When the last refresh was read: what was followed before a break in them says nothing any more.
        self._read_at: float | None = None
        self.claims: dict[Any, Claim] = {}
        # The BSSIDs a router and a listener have agreed on, with their access point.
        self.agreed: dict[str, str] = {}
        # Since when enough clients prove a router wrong about one access point, before it is doubted.
        self._suspected: dict[tuple[str, str], float] = {}
        # The router and the access point it names, since when what it says is doubted.
        self.doubted: dict[tuple[str, str], float] = {}
        # When each doubt began.
        self._began: dict[tuple[str, str], float] = {}
        # The listeners each doubt rests on, and since when one of them no longer listens.
        self._witnesses: dict[tuple[str, str], set[str]] = {}
        self._deaf_since: dict[str, float] = {}
        # The equipment heard elsewhere than under its declared access point: where, and since when.
        self._declared: dict[Any, tuple[str, float]] = {}

    def export(self, declared: Mapping[str | None, str]) -> dict[str, str]:
        """The BSSIDs agreed on that the topology still declares the same way, for the private store."""
        return {address: access_point for address, access_point in self.agreed.items() if declared.get(address) == access_point}

    def restore(self, stored: Any) -> int:
        """Take back the BSSIDs agreed on before a restart, each read alone; returns how many entries were set aside."""
        self.agreed = {}
        entries = stored.items() if isinstance(stored, dict) else ()
        for address, access_point in entries:
            if (known := bssid(address) if isinstance(address, str) else None) and isinstance(access_point, str) and access_point:
                self.agreed[known] = access_point
        return len(entries) - len(self.agreed) if isinstance(stored, dict) else int(stored is not None)

    def resume(self, now: float) -> None:
        """Start over after a break in the refreshes, a pause of supervision or a clock set back."""
        if self._read_at is not None and not 0 <= now - self._read_at <= BREAK_SECONDS:
            for followed in (self.claims, self._suspected, self.doubted, self._began, self._witnesses, self._deaf_since, self._declared):
                followed.clear()
        self._read_at = now

    def settle(self, named: Mapping[Any, Named], heard: Mapping[Any, HeardAt], left: Mapping[Any, tuple[str, float]],
               now: float, *, listening: Collection[str], enough: int, window: float, away: float) -> Placed:
        """Read one refresh: what each router names, what the listeners hear, and who is to be believed.

        ``heard`` holds the clients heard under an access point of the network that names them,
        ``left`` the access point each client heard no longer was last heard with, and when.
        ``enough`` and ``window`` (seconds) say how many clients at about the same moment make a
        router wrong; ``away`` is the longest away delay of the listeners, in seconds.
        ``listening`` names the listeners that listen now: the clients of another one contradict
        nobody. A router one of them proved wrong before stays doubted for as long as a listener
        may miss a client: an agent that is updated restarts its listener, which corrects no router.
        """
        hold = away + AWAY_MARGIN_SECONDS
        self._follow(named, heard, left, now, hold)
        self._deaf_since = {listener: self._deaf_since.get(listener, now)
                            for listener in set().union(*self._witnesses.values()) if listener not in listening}
        alone = {node for node, claim in self.claims.items() if self._heard_again(claim, heard.get(node), now, hold)}
        self._doubt(alone, now, enough, window, away)
        placed: set[Any] = set()
        kept: dict[Any, tuple[str, float]] = {}
        wrong = dict.fromkeys(self.doubted, 0)
        for node, claim in self.claims.items():
            key = (claim.router, claim.access_point)
            doubted = key in self.doubted
            if claim.elsewhere is not None and (doubted or node in alone):
                claim.known = (claim.elsewhere, now)
                placed.add(node)
            elif (doubted and node not in heard and claim.known is not None and claim.known[0] != claim.access_point
                  and claim.since >= self.doubted[key]):
                kept[node] = claim.known
            else:
                continue
            if doubted:
                wrong[key] += 1
        return Placed(frozenset(placed), kept, tuple(
            Doubt(*key, count, now - self._began[key] >= REPORTED_SECONDS) for key, count in sorted(wrong.items())))

    def _follow(self, named: Mapping[Any, Named], heard: Mapping[Any, HeardAt],
                left: Mapping[Any, tuple[str, float]], now: float, hold: float) -> None:
        """Keep what each router says of each client, and since when a listener contradicts it."""
        for node in [node for node in self.claims if node not in named]:
            del self.claims[node]
        for node, said in named.items():
            claim = self.claims.get(node)
            if claim is None or (claim.access_point, claim.router, claim.tracker) != (said.access_point, said.router, said.tracker):
                claim = self.claims[node] = Claim(said.access_point, said.router, said.tracker, now, said.before)
            found = heard.get(node)
            if found is None or found.access_point == claim.access_point:
                last = (claim.access_point, now) if found is not None else left.get(node)
                if last is not None and (claim.known is None or last[1] > claim.known[1]):
                    # Heard last where the router says, nothing else is known of the client.
                    claim.known = last if last[0] != claim.access_point else None
                claim.elsewhere, claim.proved = None, False
                self._agree(claim, found, now, hold)
                continue
            claim.agreed = None
            if self.agreed.get(found.bssid) != found.access_point:
                # Nothing says that this BSSID is where the topology puts it.
                claim.elsewhere, claim.proved = None, False
                continue
            if claim.elsewhere != found.access_point:
                claim.elsewhere, claim.elsewhere_since = found.access_point, now
            claim.listener = found.listener
            # Heard there after the router began to say otherwise, and the router said it again since.
            # A listener that starts dates from its start the clients it finds in its memory: only a
            # frame later than that start was heard.
            began = max(claim.since, found.listening_since)
            claim.proved = found.frame_at is not None and began + PROOF_MARGIN_SECONDS < found.frame_at < said.said_at

    def _agree(self, claim: Claim, found: HeardAt | None, now: float, hold: float) -> None:
        """Keep a BSSID the router and the listener have agreed on for ``hold`` seconds.

        Until then the listener may only remember the client: one that has left for a radio it
        does not hear stays, for its away delay, where it was heard last.
        """
        if found is None or self.agreed.get(found.bssid) == found.access_point:
            claim.agreed = None
        elif claim.agreed is None or claim.agreed[0] != found.bssid:
            claim.agreed = found.bssid, now
        elif now - max(claim.agreed[1], found.listening_since) >= hold:
            self.agreed[found.bssid] = found.access_point

    def _doubt(self, alone: set[Any], now: float, enough: int, window: float, away: float) -> None:
        """Start doubting a router many clients prove wrong, and stop once it says otherwise.

        A router that says nothing at all, because it is out of reach or its integration
        starts, has not corrected itself: the doubt waits for its next word, as it waits, for its
        away delay, for a listener it rests on that restarts, whatever the others hear. It ends
        when fewer clients than one short of ``enough`` still contradict it, so that a client
        which comes and goes does not start and end it in turn.
        """
        speaking = {claim.router for claim in self.claims.values()}
        contradicted: dict[tuple[str, str], int] = {}
        proved: dict[tuple[str, str], list[float]] = {}
        said: dict[tuple[str, str], float] = {}
        witnesses: dict[tuple[str, str], set[str]] = {}
        for node, claim in self.claims.items():
            if claim.elsewhere is None:
                continue
            key = (claim.router, claim.access_point)
            contradicted[key] = contradicted.get(key, 0) + 1
            witnesses.setdefault(key, set()).add(claim.listener)
            if claim.proved or node in alone:
                proved.setdefault(key, []).append(claim.elsewhere_since)
                said[key] = min(said.get(key, claim.since), claim.since)
        for key in list(self.doubted):
            deaf = {listener for listener in self._witnesses[key] if listener in self._deaf_since}
            self._witnesses[key] = witnesses.get(key, set()) | deaf
            if (key[0] in speaking and contradicted.get(key, 0) < max(1, enough - 1)
                    and not any(now - self._deaf_since[listener] <= away for listener in deaf)):
                del self.doubted[key], self._began[key], self._witnesses[key]
        suspected = {key for key, moments in proved.items() if key not in self.doubted and together(moments, enough, window)}
        for key in [key for key in self._suspected if key not in suspected]:
            del self._suspected[key]
        for key in suspected:
            if now - self._suspected.setdefault(key, now) >= DOUBT_SECONDS:
                del self._suspected[key]
                # What the router said before the first of them is not in question.
                self.doubted[key], self._began[key], self._witnesses[key] = said[key], now, witnesses[key]

    @staticmethod
    def _heard_again(claim: Claim, found: HeardAt | None, now: float, hold: float) -> bool:
        """Whether the listener has necessarily heard the client there again since the router contradicts it."""
        return (claim.elsewhere is not None and found is not None
                and now - max(claim.elsewhere_since, found.listening_since) >= hold)

    def declared_elsewhere(self, heard: Mapping[Any, HeardAt], now: float, away: float) -> dict[Any, str]:
        """The equipment a listener has kept hearing under another access point than the declared one, and which.

        ``heard`` holds the equipment heard elsewhere than declared now. The declaration stands:
        the difference is only told.
        """
        for node in [node for node in self._declared if node not in heard]:
            del self._declared[node]
        told = {}
        for node, found in heard.items():
            held = self._declared.get(node)
            if held is None or held[0] != found.access_point:
                held = self._declared[node] = (found.access_point, now)
            if now - max(held[1], found.listening_since) >= away + AWAY_MARGIN_SECONDS:
                told[node] = found.access_point
        return told
