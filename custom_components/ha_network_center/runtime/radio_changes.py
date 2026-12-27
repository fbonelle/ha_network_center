"""What the declared radios announce, as the Wi-Fi listeners hear it: the load of each radio,
the protection of each network, and the changes of channel and of protection worth telling.

Nothing here reads Home Assistant: the supervision passes what the listeners heard of each
declared BSSID (``listeners.heard_radios``) and the declared radios, and receives plain values.

- A radio's channel and a network's protection are told in the Journal when they change and
  the new value holds for the stable time of the Wi-Fi changes. The first value heard is a
  starting point; a reading that is missing says nothing; the values held are kept across
  restarts, so a start is not a change.
- The same change made by several equipment at about the same moment (the radios of one
  mesh that move to another channel together) is one change, which names them all.
- A radio that keeps changing channel never holds one long enough to be told. Every change
  of channel heard is counted per radio and per local day (``moves``), with those that
  held: the Journal reads these counts and gives one line a day to a radio that changed
  many times without settling. The counts are kept across restarts, as long as the Journal
  keeps its days, and nothing is written to the Recorder for them.
- A network broadcast without a password, and a network whose access points do not protect
  it the same way, are findings an administrator reviews; a finding marked as seen stays
  seen while what it says holds.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from datetime import date
from hashlib import sha256
from json import dumps
from typing import Any, NamedTuple

from ..model.finite import is_finite
from ..model.radios import radio_place
from ..sources.listeners import SECURITIES

CHANNEL, SECURITY = "channel", "security"
# A network name protected in several ways on one equipment reads as those ways joined.
SEVERAL = "+"
# The band on which only the newest protection exists: its radios are not compared with the others.
_SIX_GHZ = 6.0
# The findings an administrator marked as seen: at most this many are remembered.
MAX_SEEN = 128
_TOKEN_LENGTH = 16
# Days the changes of channel are counted for, the day in progress included: as long as the Journal keeps its days.
KEPT_DAYS = 40
# The channels a radio went through on one day, in the order it first took them: at most this many are kept.
MAX_CHANNELS = 8


class Reading(NamedTuple):
    """One value read at a refresh: what it is about, and how its change would be told."""

    field: str
    node_id: str
    # What tells the readings of one equipment apart: the radio (its first BSSID) or the network name.
    subject: str
    value: Any
    # What equipment share when they change together: the band of the radio, or the network name.
    label: Any
    # The place of the radio among those of its band, when its equipment declares several.
    place: int | None = None


class Change(NamedTuple):
    """A value that changed and held: for one equipment, or for several that changed together."""

    field: str
    label: Any
    before: Any
    after: Any
    since: float
    # Each equipment, with the place of its radio when the change is a radio's.
    members: tuple[tuple[str, int | None], ...]


def radio_readings(nodes: Iterable[Any], heard: Mapping[str, Mapping[str, Any]]) -> list[Reading]:
    """The channel of each declared radio and the protection of each declared network, as heard.

    A radio broadcasts every network on one channel: its BSSIDs give one reading, the first
    one heard in address order. A network name is protected the same way on the radios of an
    equipment, except on 6 GHz where only the newest protection exists: the 6 GHz BSSIDs are
    read only for a network that is broadcast nowhere else. A BSSID declared without a
    network name still gives its radio's channel, and no protection: there is no name to tell.
    """
    readings: list[Reading] = []
    for node in nodes:
        node_id = str(node.node_id)
        protections: dict[str, dict[bool, set[str]]] = {}
        for radio in node.wifi_radios:
            addresses = sorted(network.bssid for network in radio.networks if network.bssid)
            # The names whose band is not declared are no radio: they have no channel to follow.
            for address in addresses if radio.band_ghz is not None else ():
                facts = heard.get(address)
                if facts is not None and isinstance(facts.get("channel"), int):
                    readings.append(Reading(CHANNEL, node_id, addresses[0], facts["channel"], radio.band_ghz,
                                            radio_place(node.wifi_radios, address)))
                    break
            for network in radio.networks:
                # A BSSID declared without a name is no network to tell the protection of.
                facts = heard.get(network.bssid) if network.bssid and network.ssid else None
                if facts is not None and facts.get("security") in SECURITIES:
                    protections.setdefault(network.ssid, {}).setdefault(radio.band_ghz == _SIX_GHZ, set()).add(facts["security"])
        for ssid, by_band in protections.items():
            found = by_band.get(False) or by_band[True]
            readings.append(Reading(SECURITY, node_id, ssid, SEVERAL.join(sorted(found, key=SECURITIES.index)), ssid))
    return readings


def declared_subjects(nodes: Iterable[Any]) -> set[tuple[str, str, str]]:
    """What ``radio_readings`` can read of the declared radios: each radio's channel and each network's protection."""
    found: set[tuple[str, str, str]] = set()
    for node in nodes:
        for radio in node.wifi_radios:
            addresses = sorted(network.bssid for network in radio.networks if network.bssid)
            if addresses and radio.band_ghz is not None:
                found.add((CHANNEL, str(node.node_id), addresses[0]))
            found.update((SECURITY, str(node.node_id), network.ssid) for network in radio.networks if network.bssid and network.ssid)
    return found


class Moves:
    """The changes of channel one radio made on one local day."""

    __slots__ = ("band", "place", "count", "held", "first", "last", "channels")

    def __init__(self, band: Any, place: int | None, at: float) -> None:
        self.band, self.place = band, place
        # Every change of channel heard, and those that held long enough to have their own Journal line.
        self.count = self.held = 0
        self.first = self.last = at
        self.channels: list[int] = []


class RadioChangeTracker:
    """The value each reading held, and the value seen since that may replace it."""

    def __init__(self) -> None:
        self.held: dict[tuple[str, str, str], Any] = {}
        # Local day (YYYY-MM-DD) → radio (equipment, first BSSID) → its changes of channel that day.
        self.moves: dict[str, dict[tuple[str, str], Moves]] = {}
        # The local day of the readings observed last.
        self._day: str | None = None
        # The local day the change that began each candidate was counted on: a change that holds
        # after midnight is one of the day it was heard, not of the day it settled.
        self._began: dict[tuple[str, str, str], str] = {}
        # Set when only the counts of ``moves`` changed since they were last saved: they wait for the grouped write.
        self.counted = False
        # The value seen since, when it was first seen and when it was last seen.
        self.candidate: dict[tuple[str, str, str], tuple[Any, float, float]] = {}
        # How each reading is told, as of its last refresh.
        self._readings: dict[tuple[str, str, str], Reading] = {}
        # The changes told for an equipment on a day, to bound them.
        self._told: dict[tuple[str, int], int] = {}
        # Set when what ``export`` returns has changed since it was last saved.
        self.dirty = False

    def observe(self, readings: Iterable[Reading], now: float, day: str | None = None) -> None:
        """Take the readings of one refresh. A reading that is missing says nothing.

        ``day`` is the local day of ``now``: the changes of channel are counted on it.
        """
        if day is not None and day != self._day:
            self._day = day
            # Only the days the Journal still keeps are of use.
            for stale in sorted(self.moves)[:-(KEPT_DAYS - 1)]:
                del self.moves[stale]
        for reading in readings:
            key = (reading.field, reading.node_id, reading.subject)
            if reading.field == CHANNEL and day is not None:
                # After a restart nothing was read yet: the channel last held stands for the one read before.
                before = self._readings[key].value if key in self._readings else self.held.get(key)
                if before is not None and before != reading.value:
                    self._count(day, reading, before, now)
            self._readings[key] = reading
            if key not in self.held:
                self.held[key] = reading.value
                self.dirty = True
            elif reading.value == self.held[key]:
                self.candidate.pop(key, None)
                self._began.pop(key, None)
            elif key not in self.candidate or self.candidate[key][0] != reading.value:
                self.candidate[key] = (reading.value, now, now)
                if day is not None:
                    self._began[key] = day
            else:
                self.candidate[key] = (reading.value, self.candidate[key][1], now)

    def settle(self, now: float, stable: float, window: float) -> list[Change]:
        """The changes that have held for ``stable`` seconds, each with the equipment that made it together.

        Called with the time of the readings just observed: a value counts only while it is
        still read, so a value seen once before the readings stopped is never told. A change
        that has held brings with it the same change of the other equipment (same field, same
        band or network name, same values, still read too) begun within ``window`` seconds of it.
        """
        changes: list[Change] = []
        for key in sorted(self.candidate, key=lambda item: self.candidate[item][1]):
            if key not in self.candidate:
                continue
            after, since, seen = self.candidate[key]
            if seen != now or now - since < stable:
                continue
            before, label = self.held[key], self._label(key)
            together = [other for other, (value, began, read) in self.candidate.items()
                        if other[0] == key[0] and value == after and self.held[other] == before and read == now
                        and self._label(other) == label and abs(began - since) <= window]
            members: dict[str, int | None] = {}
            for other in together:
                since = min(since, self.candidate.pop(other)[1])
                self.held[other] = after
                began = self._began.pop(other, None) or self._day or ""
                if (moved := self.moves.get(began, {}).get(other[1:])) is not None and other[0] == CHANNEL:
                    # This change held: it has its own Journal line, and is not one of an unsettled radio.
                    # It is credited to the day it was counted on, which a wait over midnight has left.
                    moved.held = min(moved.held + 1, moved.count)
                reading = self._readings.get(other)
                # An equipment whose two radios of one band changed together is named once, without a place.
                members[other[1]] = None if other[1] in members else reading.place if reading else None
            self.dirty = True
            changes.append(Change(key[0], label, before, after, since, tuple(members.items())))
        return changes

    def _label(self, key: tuple[str, str, str]) -> Any:
        reading = self._readings.get(key)
        return reading.label if reading is not None else None

    def _count(self, day: str, reading: Reading, before: int, now: float) -> None:
        """Count one change of channel of a radio on its local day."""
        moved = self.moves.setdefault(day, {}).setdefault((reading.node_id, reading.subject), Moves(reading.label, reading.place, now))
        moved.band, moved.place = reading.label, reading.place
        moved.count += 1
        moved.last = now
        for channel in (before, reading.value):
            if channel not in moved.channels and len(moved.channels) < MAX_CHANNELS:
                moved.channels.append(channel)
        self.counted = True

    def unsettled(self, days: Iterable[str]) -> list[dict[str, Any]]:
        """The changes of channel counted on these local days, per radio, as the Journal reads them.

        ``count`` is every change heard and ``unheld`` those that did not hold long enough to
        be told on their own: the Journal decides from which number a radio is unsettled.
        """
        return [{"node_id": node_id, "band_ghz": moved.band, "index": moved.place, "count": moved.count,
                 "unheld": max(moved.count - moved.held, 0), "first": moved.first, "last": moved.last,
                 "channels": list(moved.channels)}
                for day in days for (node_id, _), moved in sorted(self.moves.get(day, {}).items())]

    def tell(self, node_id: str, now: float, limit: float) -> bool:
        """Whether one more change of this equipment may be told today (at most ``limit`` a day)."""
        day = int(now // 86400)
        if self._told and next(iter(self._told))[1] != day:
            self._told = {}
        count = self._told.get((node_id, day), 0)
        if count >= limit:
            return False
        self._told[node_id, day] = count + 1
        return True

    def forget(self, declared: Collection[tuple[str, str, str]]) -> None:
        """Forget the readings of what is no longer declared: an equipment, a radio or a network name."""
        for store in (self.held, self.candidate, self._readings):
            for key in [key for key in store if key not in declared]:
                del store[key]
                self.dirty = True
        for key in [key for key in self._began if key not in self.candidate]:
            del self._began[key]
        for radios in self.moves.values():
            for radio in [radio for radio in radios if (CHANNEL, *radio) not in declared]:
                del radios[radio]
                self.dirty = True

    def export(self) -> list[list[Any]]:
        """The values held, in their stored form: field, equipment, subject, value."""
        return [[*key, value] for key, value in sorted(self.held.items())]

    def restore(self, stored: Any) -> int:
        """Take back the values held before a restart, one by one; returns the entries set aside."""
        rejected = 0
        for item in stored if isinstance(stored, list) else ():
            if (isinstance(item, list) and len(item) == 4 and item[0] in (CHANNEL, SECURITY)
                    and isinstance(item[1], str) and isinstance(item[2], str) and _plain(item[0], item[3])):
                self.held[item[0], item[1], item[2]] = item[3]
            else:
                rejected += 1
        return rejected

    def export_moves(self) -> dict[str, list[list[Any]]]:
        """The changes of channel counted per local day, in their stored form.

        Each radio is a list: equipment, first BSSID, band, place, changes, those that held,
        first and last time, channels.
        """
        return {day: [[node_id, subject, moved.band, moved.place, moved.count, moved.held, moved.first, moved.last, list(moved.channels)]
                      for (node_id, subject), moved in sorted(radios.items())]
                for day, radios in sorted(self.moves.items()) if radios}

    def restore_moves(self, stored: Any) -> int:
        """Take back the counts kept before a restart, radio by radio; returns the entries set aside."""
        rejected = 0
        for day, radios in (stored.items() if isinstance(stored, dict) else ()):
            if not (isinstance(day, str) and _is_day(day) and isinstance(radios, list)):
                rejected += 1
                continue
            for item in radios:
                if not _sound_moves(item):
                    rejected += 1
                    continue
                node_id, subject, band, place, count, held, first, last, channels = item
                moved = Moves(band, place, first)
                moved.count, moved.held, moved.last, moved.channels = count, min(held, count), last, list(channels)
                self.moves.setdefault(day, {})[node_id, subject] = moved
        for stale in sorted(self.moves)[:-KEPT_DAYS]:
            del self.moves[stale]
        return rejected


def _plain(field: str, value: Any) -> bool:
    if field == CHANNEL:
        return type(value) is int and 0 < value < 256
    return isinstance(value, str) and bool(value) and all(part in SECURITIES for part in value.split(SEVERAL))


def _is_day(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return len(text) == 10


def _whole(value: Any) -> bool:
    """A count as this module writes it: a whole number, never a boolean, small enough to compute with."""
    return type(value) is int and 0 <= value < 10**9


def _sound_moves(item: Any) -> bool:
    """Whether one stored radio of ``export_moves`` can be read as it was written."""
    if not (isinstance(item, list) and len(item) == 9):
        return False
    node_id, subject, band, place, count, held, first, last, channels = item
    return (isinstance(node_id, str) and isinstance(subject, str) and (band is None or is_finite(band))
            and (place is None or _whole(place)) and _whole(count) and count > 0 and _whole(held)
            and is_finite(first) and is_finite(last) and isinstance(channels, list) and len(channels) <= MAX_CHANNELS
            and all(_plain(CHANNEL, channel) for channel in channels))


def radio_load(facts: Mapping[str, Any], loaded_percent: float) -> dict[str, Any]:
    """The load one BSSID announces, with whether its channel counts as loaded."""
    found: dict[str, Any] = {}
    stations, utilization = facts.get("stations"), facts.get("utilization")
    if type(stations) is int and stations >= 0:
        found["stations"] = stations
    if is_finite(utilization) and 0 <= utilization <= 100:
        found["utilization"] = round(utilization)
        if utilization >= loaded_percent:
            found["loaded"] = True
    return found


def finding_token(kind: str, ssid: str, protections: Iterable[str]) -> str:
    """What names a finding for as long as it says the same thing."""
    return sha256(dumps([kind, ssid, sorted(protections)], ensure_ascii=True).encode()).hexdigest()[:_TOKEN_LENGTH]


def seen_tokens_in_order(stored: Any) -> list[str]:
    """The findings marked as seen, oldest first, read back one by one from the options."""
    return [token for token in (stored if isinstance(stored, list) else ())
            if isinstance(token, str) and len(token) == _TOKEN_LENGTH and all(c in "0123456789abcdef" for c in token)]


def seen_tokens(stored: Any) -> frozenset[str]:
    """The findings marked as seen, read back one by one from the options."""
    return frozenset(seen_tokens_in_order(stored))


def security_findings(nodes: Iterable[Any], heard: Mapping[str, Mapping[str, Any]], seen: Collection[str]) -> list[dict[str, Any]]:
    """What the protection of the declared networks leaves to review.

    ``open``: a network broadcast without a password, with the equipment that broadcast it
    so. ``mismatch``: a network that its radios protect in more than one way, each way with
    its equipment; the 6 GHz radios, on which only the newest protection exists, are not
    compared. A BSSID declared without a network name is left out: a finding names its
    network. Each finding carries its ``token`` and whether it was marked as ``seen``.
    """
    by_network: dict[str, dict[str, set[str]]] = {}
    open_on: dict[str, set[str]] = {}
    for node in nodes:
        for radio in node.wifi_radios:
            for network in radio.networks:
                # A BSSID declared without a name has no network to name in a finding.
                facts = heard.get(network.bssid) if network.bssid and network.ssid else None
                protection = facts.get("security") if facts is not None else None
                if protection not in SECURITIES:
                    continue
                if protection == "open":
                    open_on.setdefault(network.ssid, set()).add(str(node.node_id))
                if radio.band_ghz != _SIX_GHZ:
                    by_network.setdefault(network.ssid, {}).setdefault(protection, set()).add(str(node.node_id))
    findings: list[dict[str, Any]] = []
    for ssid, node_ids in sorted(open_on.items()):
        token = finding_token("open", ssid, ["open"])
        findings.append({"kind": "open", "ssid": ssid, "node_ids": sorted(node_ids), "token": token, "seen": token in seen})
    for ssid, ways in sorted(by_network.items()):
        if len(ways) < 2:
            continue
        token = finding_token("mismatch", ssid, ways)
        findings.append({"kind": "mismatch", "ssid": ssid, "token": token, "seen": token in seen,
                         "protections": [{"security": way, "node_ids": sorted(ways[way])}
                                         for way in sorted(ways, key=SECURITIES.index)]})
    return findings
