"""The absences, the Internet outages and the lost cables being told: who knows of what, whatever was sent and when.

One ``Outage`` holds one of them from the moment its alert is due to the moment everybody it
concerns knows how it ended. A message is written from it when it is sent, never before: what
was queued cannot contradict what happened meanwhile. An absence that ends before a recipient
could be told makes one message, not two.

Everything here is plain data; ``alert_delivery`` decides when to send.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import uuid4

from ..model.finite import is_finite

# The recipient that is Home Assistant itself: a persistent notification.
LOCAL = "home_assistant"
# Where the recipients and the silent hours of an alert come from, besides a rule's scope.
DEFAULT_ORIGIN = "default"
INTERNET_ORIGIN = "internet"
# A recipient out of reach is tried again after these delays, then every hour.
RETRY_SECONDS = (60, 300, 900, 3600)
# After this long an alert is no news any more: it stays in the Journal and in Home Assistant.
GIVE_UP_SECONDS = 86400

Kind = Literal["down", "back", "was"]
# What is told of an equipment: it does not answer, or it goes on by Wi-Fi without its cable.
What = Literal["absence", "uplink"]


@dataclass(slots=True)
class Outage:
    """One absence of an equipment, or of the Internet access (``node`` is None), or the cable an access point lost (``what``)."""

    node: str | None
    # A rule's scope, ``default``, ``internet``, or None for the delay of the record itself.
    origin: str | None
    since: float
    # When there was something new to tell: the alert due, then the end.
    at: float
    source: str = "supervision"
    until: float | None = None
    what: What = "absence"
    # Whether the end is told to those who know of the beginning.
    recovery: bool = True
    # The Journal lines still to write, each under its own identifier.
    lines: dict[str, str] = field(default_factory=dict)
    # The recipients who know of the beginning, and of the end.
    told: set[str] = field(default_factory=set)
    ended: set[str] = field(default_factory=set)
    # Those written to while the Internet access was down: nothing says the message arrived.
    unsure: set[str] = field(default_factory=set)
    # Those of them it is to be told again: they may know of the beginning all the same.
    doubted: set[str] = field(default_factory=set)
    # Those being written to: a restart in between leaves the send uncertain.
    sending: set[str] = field(default_factory=set)
    # Those that could not be reached: Home Assistant shows the alert until they are.
    failed: set[str] = field(default_factory=set)
    # Silent hours held the alert back.
    held: bool = False

    def end(self, at: float) -> None:
        self.until = self.at = at

    def line(self, kind: str) -> None:
        self.lines[uuid4().hex] = kind

    def to_tell(self, target: str) -> Kind | None:
        """What a recipient does not know yet; None when there is nothing to tell."""
        if self.until is None:
            return None if target in self.told else "down"
        if target in self.ended:
            return None
        if target in self.told:
            return "back" if self.recovery else None
        # Over before the end of the silent hours: the Journal keeps it. The Internet access is always
        # told, and so is whoever may have been told of the beginning.
        return None if self.held and self.node is not None and target not in self.doubted else "was"

    def tell(self, target: str, sure: bool) -> None:
        """Note that a recipient was told what there is to tell now."""
        self.failed.discard(target)
        self.told.add(target)
        if self.until is not None:
            self.ended.add(target)
        if not sure:
            self.unsure.add(target)

    def doubt(self) -> None:
        """The Internet access is back: what was sent without it is told again, as things stand now."""
        self.doubted |= self.unsure
        self.told -= self.unsure
        self.ended -= self.unsure
        self.unsure.clear()

    def shown(self, recipients: Collection[str]) -> bool:
        """Whether Home Assistant shows it: nobody else to tell, or a recipient that could not be reached."""
        return LOCAL in recipients or bool(self.failed)

    def settled(self, recipients: Collection[str], now: float) -> bool:
        """Whether nothing is left to tell anybody."""
        if self.until is None or self.lines:
            return False
        return now - self.at >= GIVE_UP_SECONDS or not self.unsure and all(self.to_tell(target) is None for target in recipients)

    def stored(self) -> dict[str, Any]:
        return {"node": self.node, "origin": self.origin, "since": self.since, "at": self.at, "source": self.source, "what": self.what,
                "until": self.until, "recovery": self.recovery, "held": self.held, "lines": dict(self.lines),
                **{name: sorted(getattr(self, name)) for name in _SETS}}


_SETS = ("told", "ended", "unsure", "doubted", "sending", "failed")


@dataclass(slots=True)
class Reach:
    """A recipient that did not take the last message: when it is tried again."""

    since: float
    failures: int = 0
    next: float = 0.0

    def failed_at(self, now: float) -> None:
        self.next = now + RETRY_SECONDS[min(self.failures, len(RETRY_SECONDS) - 1)]
        self.failures += 1

    def stored(self) -> dict[str, float]:
        return {"since": self.since, "failures": self.failures, "next": self.next}


def _time(value: Any) -> bool:
    return is_finite(value) and 0 <= value < 1e12


def _names(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def decode_outage(raw: Any, node_ids: Collection[str]) -> Outage | None:
    """One outage read back from the store, or None when a field cannot be read or its equipment is gone.

    A message being sent when Home Assistant stopped may have arrived: its recipient counts as
    told, and Home Assistant shows the alert too.
    """
    if not isinstance(raw, Mapping):
        return None
    node, origin, until, lines = raw.get("node"), raw.get("origin"), raw.get("until"), raw.get("lines", {})
    if not ((node is None or isinstance(node, str) and node in node_ids) and (origin is None or isinstance(origin, str))
            and _time(raw.get("since")) and _time(raw.get("at")) and (until is None or _time(until))
            and isinstance(raw.get("source", ""), str) and raw.get("what", "absence") in ("absence", "uplink") and all(isinstance(raw.get(name, False), bool) for name in ("recovery", "held"))
            and isinstance(lines, Mapping) and all(isinstance(key, str) and kind in ("absence_alert", "absence_recovered") for key, kind in lines.items())
            and all(_names(raw.get(name, [])) for name in _SETS)):
        return None
    found = Outage(node, origin, float(raw["since"]), float(raw["at"]), raw.get("source") or "supervision", until,
                   raw.get("what", "absence"), raw.get("recovery", True), dict(lines), held=raw.get("held", False),
                   **{name: set(raw.get(name, [])) for name in _SETS})
    for target in found.sending:
        found.tell(target, True)
        found.failed.add(target)
    found.sending = set()
    return found


def decode_reach(raw: Any) -> Reach | None:
    """One recipient out of reach, read back from the store."""
    if not isinstance(raw, Mapping) or not _time(raw.get("since")) or not _time(raw.get("next")):
        return None
    failures = raw.get("failures")
    if not isinstance(failures, int) or isinstance(failures, bool) or not 0 <= failures < 1e6:
        return None
    return Reach(float(raw["since"]), failures, float(raw["next"]))


def from_former(token: str, raw: Mapping[str, Any]) -> Outage:
    """An absence alert, or a return, an earlier version had queued."""
    from homeassistant.util import dt as dt_util

    moment = dt_util.parse_datetime(raw["at"])
    at = moment.timestamp() if moment is not None else dt_util.utcnow().timestamp()
    targets = {raw["target"] or LOCAL} if raw.get("target") or raw["elapsed"] is not None else set()
    if raw["elapsed"] is None:
        found = Outage(raw["node"], raw.get("origin"), at - raw["minutes"] * 60, at, raw["source"], recovery=bool(raw.get("recovery")))
        if raw["phase"] == "sending" and raw.get("target"):
            # Whoever was being written to may have received it: Home Assistant shows it too.
            found.told, found.failed = {raw["target"]}, {raw["target"]}
        found.lines = {token: "absence_alert"}
    else:
        found = Outage(raw["node"], raw.get("origin"), at - raw["elapsed"], at, raw["source"], until=at, recovery=bool(raw.get("recovery")), told=targets)
        found.lines = {token: "absence_recovered"}
    return found
