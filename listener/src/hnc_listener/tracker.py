"""What the listener knows about clients and radios, and when Home Assistant must hear of it.

The tracker holds no clock and no connection: each call receives the time and returns the
changes to publish, so that every rule is tested with plain values.

- A client is home from its first frame with a declared BSSID, and away once it has not been
  heard for ``away_after`` seconds. Its entity is removed once it has not been heard for
  ``forget_after`` seconds.
- Its attributes are published when what places it changes (BSSID, network name, frequency)
  and when it leaves or comes back, never on a schedule: a client that stays where it is
  publishes nothing, and its tracker's state alone says that it is still heard.
- What a client says it can do when it asks to join (its Wi-Fi generation, its bands) is
  kept with it, the best of what it said: its attributes are published again when that grows,
  with the time it was heard, and never because it joined again saying the same.
- A radio is announced at its first beacon and published again when what it announces
  changes; a radio that is no longer declared is removed.
- The load a radio announces about itself (clients, channel occupancy) is a measure: it is
  told when its clients change or its occupancy moves by ``LOAD_STEP`` points, at most once
  every ``LOAD_EVERY`` seconds, and reads unknown once the radio has not announced it for
  ``RADIO_SILENT`` seconds.
- The signal the listener receives a radio with is a measure too: smoothed over its beacons,
  told when it moves by ``SIGNAL_STEP`` dB, at most once every ``LOAD_EVERY`` seconds, and
  unknown once the radio has not been heard for ``RADIO_SILENT`` seconds. It says how well
  the listener hears that radio, never how well a client does.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping
from dataclasses import dataclass, field
from math import isfinite

from .addresses import normalize
from .channels import band_of, channel_of
from .frames import BANDS, ROAMING, SECURITIES, STANDARDS, ClientFrame, RadioBeacon

# A radio's load is told again when its occupancy moved by this many points, and at most
# once in this many seconds.
LOAD_STEP, LOAD_EVERY = 5, 60.0
# A measure not heard for this long is no longer current: it then reads unknown.
RADIO_SILENT = 300.0
# The signal a radio is received with is told again when it moved by this many dB; each beacon
# weighs this much in the smoothed value, so that one odd frame does not move it.
SIGNAL_STEP, SIGNAL_WEIGHT = 3, 0.25


class Kind(enum.Enum):
    CLIENT = "client"
    RADIO = "radio"


class Action(enum.Enum):
    ANNOUNCE = "announce"  # discovery configuration, then state and attributes
    STATE = "state"
    ATTRIBUTES = "attributes"
    REMOVE = "remove"
    MEASURES_ANNOUNCE = "measures_announce"  # discovery of the measure sensors a radio has, then its measures
    MEASURES = "measures"


@dataclass(frozen=True, slots=True)
class Change:
    kind: Kind
    key: str
    action: Action


@dataclass(slots=True)
class Client:
    mac: str
    bssid: str
    frequency: int
    rssi: int | None
    last_seen: float
    home: bool = True
    placement: tuple[str, int, str | None] | None = None
    # What the client said it can do when it asked to join: the newest Wi-Fi generation, its
    # bands, and when that was last learnt. Nothing until one of its requests was heard.
    standard: str | None = None
    bands: tuple[str, ...] = ()
    capabilities_at: float | None = None


@dataclass(slots=True)
class Radio:
    bssid: str
    frequency: int
    ssid: str | None = None
    channel: int | None = None
    channel_width: int | None = None
    standard: str | None = None
    last_beacon: float = 0.0
    announced: bool = False
    security: str | None = None
    # The aids to roaming the radio announces; None until a beacon said so.
    roaming: tuple[str, ...] | None = None
    # The load last told (clients, channel occupancy in percent), None while nothing current
    # is told; when it was told, and when the radio last announced a load.
    load: tuple[int, int] | None = None
    load_at: float = 0.0
    load_heard: float = 0.0
    load_announced: bool = False
    # The signal the listener receives the radio with, in dBm: smoothed over its beacons, the
    # value last told (None while nothing current is told), when it was told and last heard.
    signal_smoothed: float | None = None
    signal: int | None = None
    signal_at: float = 0.0
    signal_heard: float = 0.0
    signal_announced: bool = False


def _moment(value: object, now: float) -> float | None:
    """A time the broker kept, when it can be one: a finite number after the epoch and not after ``now``.

    What the broker retains is read back at each start, whoever wrote it. A text, a boolean,
    a number that is not finite and a date out of reach are no time: a message built from one
    would fail, and fail again at every restart, since the broker would hand it back.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        moment = float(value)
    except OverflowError:
        return None
    return moment if isfinite(moment) and 0 < moment <= now else None


def _whole(value: object, lowest: int, highest: int) -> int | None:
    """A whole number the broker kept, when it lies within the bounds the contract gives it.

    A boolean is no number, and a number out of its bounds is no measure: a later message
    would carry it, or a conversion would fail on it.
    """
    return value if type(value) is int and lowest <= value <= highest else None


# The channel widths and the longest network name the contract knows.
_WIDTHS = (20, 40, 80, 160, 320)
_SSID_LONGEST = 32


@dataclass(slots=True)
class Tracker:
    away_after: float
    forget_after: float
    clients: dict[str, Client] = field(default_factory=dict)
    radios: dict[str, Radio] = field(default_factory=dict)
    declared: frozenset[str] = frozenset()

    # Frames ------------------------------------------------------------------------------

    def client_frame(self, frame: ClientFrame, now: float) -> list[Change]:
        """Record a frame between a client and a declared BSSID."""
        if frame.bssid not in self.declared:
            return []
        client = self.clients.get(frame.client)
        if client is None:
            client = Client(frame.client, frame.bssid, frame.frequency, frame.rssi, now)
            self.clients[frame.client] = client
            client.placement = self._placement(client)
            self._learn(client, frame, now)
            return [Change(Kind.CLIENT, client.mac, Action.ANNOUNCE)]
        client.bssid, client.frequency, client.last_seen = frame.bssid, frame.frequency, now
        if frame.rssi is not None:
            client.rssi = frame.rssi
        learnt = self._learn(client, frame, now)
        if not client.home:
            # Back: the state, then the attributes with the time of this frame.
            client.home = True
            client.placement = self._placement(client)
            return [Change(Kind.CLIENT, client.mac, Action.STATE), Change(Kind.CLIENT, client.mac, Action.ATTRIBUTES)]
        moved = self._attributes_if_moved(client)
        return moved or ([Change(Kind.CLIENT, client.mac, Action.ATTRIBUTES)] if learnt else [])

    def beacon(self, beacon: RadioBeacon, now: float) -> list[Change]:
        """Record what a declared radio announces."""
        if beacon.bssid not in self.declared:
            return []
        radio = self.radios.get(beacon.bssid)
        if radio is None:
            radio = Radio(beacon.bssid, beacon.frequency)
            self.radios[beacon.bssid] = radio
        before = (radio.frequency, radio.ssid, radio.channel, radio.channel_width, radio.standard, radio.security, radio.roaming)
        radio.frequency = beacon.frequency
        # A hidden network leaves the name empty: the name heard before stays.
        radio.ssid = beacon.ssid or radio.ssid
        radio.channel = beacon.channel or radio.channel
        radio.channel_width = beacon.channel_width or radio.channel_width
        radio.standard = beacon.standard or radio.standard
        # A protection that cannot be read says nothing: the one read before stays.
        radio.security = beacon.security or radio.security
        radio.roaming = beacon.roaming
        radio.last_beacon = now
        after = (radio.frequency, radio.ssid, radio.channel, radio.channel_width, radio.standard, radio.security, radio.roaming)
        changes: list[Change] = []
        if not radio.announced:
            radio.announced = True
            changes.append(Change(Kind.RADIO, radio.bssid, Action.ANNOUNCE))
        elif after != before:
            changes.append(Change(Kind.RADIO, radio.bssid, Action.STATE))
        measures = [*self._load(radio, beacon, now), *self._signal(radio, beacon, now)]
        # One message carries every measure of a radio: a discovery, else the measures, once.
        announce = Change(Kind.RADIO, radio.bssid, Action.MEASURES_ANNOUNCE)
        changes.extend([announce] if announce in measures else measures[:1])
        if after[1] != before[1] or after[0] != before[0]:
            # The clients of this radio now read another name or band.
            for client in self.clients.values():
                if client.bssid == radio.bssid:
                    changes.extend(self._attributes_if_moved(client))
        return changes

    # Time and declarations ---------------------------------------------------------------

    def tick(self, now: float) -> list[Change]:
        """Clients that went away or are forgotten.

        A client that leaves publishes its state, then its attributes: they carry the time
        it was last heard, which nothing published while it stayed.
        """
        changes: list[Change] = []
        for mac in list(self.clients):
            client = self.clients[mac]
            silent = now - client.last_seen
            if silent >= self.forget_after:
                del self.clients[mac]
                changes.append(Change(Kind.CLIENT, mac, Action.REMOVE))
            elif client.home and silent >= self.away_after:
                client.home = False
                changes.extend((Change(Kind.CLIENT, mac, Action.STATE), Change(Kind.CLIENT, mac, Action.ATTRIBUTES)))
        for bssid, radio in self.radios.items():
            stale = False
            if radio.load is not None and now - radio.load_heard >= RADIO_SILENT:
                # No longer announced, or no longer heard: the load told is not current.
                radio.load, stale = None, True
            if radio.signal is not None and now - radio.signal_heard >= RADIO_SILENT:
                # The next beacon starts the smoothing again from what it is received with.
                radio.signal = radio.signal_smoothed = None
                stale = True
            if stale:
                changes.append(Change(Kind.RADIO, bssid, Action.MEASURES))
        return changes

    def set_declared(self, declared: frozenset[str]) -> list[Change]:
        """Take another list of BSSIDs: a radio no longer declared is removed.

        Its clients are no longer heard and leave by the usual delays.
        """
        self.declared = declared
        changes: list[Change] = []
        for bssid in list(self.radios):
            if bssid not in declared:
                radio = self.radios.pop(bssid)
                if radio.announced:
                    changes.append(Change(Kind.RADIO, bssid, Action.REMOVE))
        return changes

    # Restoring what the broker kept --------------------------------------------------------

    def restore_client(self, mac: str, attributes: Mapping[str, object], now: float, home: bool | None = None) -> None:
        """Take back a client from the attributes and the state it last published (retained by the broker).

        A client the listener left present (``home``) stays present, as from this restart:
        nothing was published while it stayed where it was, so the time in its attributes
        only says when it last moved. It has the away delay to be heard again. A client left
        away keeps the time it was last heard, which counts towards forgetting it. Without a
        retained state (``home`` is None) the time in the attributes decides.
        """
        frequency = attributes.get("frequency")
        bssid = normalize(found) if isinstance(found := attributes.get("bssid"), str) else None
        # A time that cannot be one (not finite, out of reach, after this start) restores nothing:
        # the client is heard again or not at all, and no later message is built from that value.
        # The same holds for an access point that is no address and a frequency outside the bands.
        last_seen = _moment(attributes.get("last_seen_ts"), now)
        if bssid is None or type(frequency) is not int or band_of(frequency) is None or last_seen is None:
            return
        if mac in self.clients:
            return
        left_present = home is True
        if home is None:
            home = now - last_seen < self.away_after
        rssi = attributes.get("listener_rssi")
        client = Client(
            mac,
            bssid,
            frequency,
            _whole(rssi, -128, 0),
            now if left_present else last_seen,
            home=home,
        )
        said = attributes.get("capabilities")
        if isinstance(said, Mapping):
            standard, bands, heard = said.get("standard"), said.get("bands"), said.get("heard_ts")
            client.standard = standard if standard in STANDARDS else None
            client.bands = tuple(name for name in BANDS if isinstance(bands, list) and name in bands)
            if client.standard or client.bands:
                # What cannot be dated is not told: a time that cannot be one leaves it undated.
                client.capabilities_at = _moment(heard, now)
        client.placement = self._placement(client)
        self.clients[mac] = client

    def restore_radio(self, bssid: str, attributes: Mapping[str, object], now: float) -> None:
        """Take back a radio's frequency and announcement from its last attributes.

        The time of its last beacon is taken back only when it can be one; a radio restored
        without it has not been heard yet, as far as this session knows.
        """
        frequency = attributes.get("frequency")
        if bssid in self.radios or type(frequency) is not int or band_of(frequency) is None:
            return
        ssid, width, standard = attributes.get("ssid"), attributes.get("channel_width"), attributes.get("standard")
        last = _moment(attributes.get("last_beacon_ts"), now)
        security, roaming = attributes.get("security"), attributes.get("roaming")
        self.radios[bssid] = Radio(
            bssid,
            frequency,
            ssid if isinstance(ssid, str) and len(ssid) <= _SSID_LONGEST else None,
            channel_of(frequency),
            width if type(width) is int and width in _WIDTHS else None,
            standard if standard in STANDARDS else None,
            last or 0.0,
            announced=True,
            security=security if security in SECURITIES else None,
            roaming=tuple(aid for aid in ROAMING if aid in roaming) if isinstance(roaming, list) else None,
        )

    def restore_measures(self, bssid: str, measures: Mapping[str, object]) -> None:
        """Take back the measures a restored radio last told, so that they are told unknown once stale.

        A measure the message names had its sensor announced, whatever its value.
        """
        radio = self.radios.get(bssid)
        if radio is None:
            return
        # Each measure within the bounds the contract gives it: what lies outside is no measure.
        stations, utilization = _whole(measures.get("stations"), 0, 65535), _whole(measures.get("utilization"), 0, 100)
        signal = _whole(measures.get("signal"), -128, 0)
        radio.load_announced = "stations" in measures
        radio.signal_announced = "signal" in measures
        if stations is not None and utilization is not None:
            # Heard at the radio's last beacon at the latest.
            radio.load, radio.load_heard = (stations, utilization), radio.last_beacon
        if signal is not None:
            radio.signal, radio.signal_smoothed, radio.signal_heard = signal, float(signal), radio.last_beacon

    # Inside ------------------------------------------------------------------------------

    def _learn(self, client: Client, frame: ClientFrame, now: float) -> bool:
        """Keep the best of what a client said it can do; whether this frame taught something."""
        if frame.standard is None and not frame.bands:
            return False
        known = STANDARDS.index(client.standard) if client.standard else -1
        said = STANDARDS.index(frame.standard) if frame.standard in STANDARDS else -1
        standard = frame.standard if said > known else client.standard
        bands = tuple(name for name in BANDS if name in client.bands or name in frame.bands)
        if (standard, bands) == (client.standard, client.bands):
            return False
        client.standard, client.bands, client.capabilities_at = standard, bands, now
        return True

    def _load(self, radio: Radio, beacon: RadioBeacon, now: float) -> list[Change]:
        """The load a beacon announces, told when it moved enough and not too often."""
        if beacon.stations is None or beacon.utilization is None:
            return []
        radio.load_heard = now
        load = (beacon.stations, beacon.utilization)
        if not radio.load_announced:
            radio.load_announced, radio.load, radio.load_at = True, load, now
            return [Change(Kind.RADIO, radio.bssid, Action.MEASURES_ANNOUNCE)]
        told = radio.load
        moved = told is None or told[0] != load[0] or abs(told[1] - load[1]) >= LOAD_STEP
        if not moved or (told is not None and now - radio.load_at < LOAD_EVERY):
            return []
        radio.load, radio.load_at = load, now
        return [Change(Kind.RADIO, radio.bssid, Action.MEASURES)]

    def _signal(self, radio: Radio, beacon: RadioBeacon, now: float) -> list[Change]:
        """The signal a beacon is received with, smoothed, told when it moved enough and not too often."""
        if beacon.rssi is None:
            return []
        radio.signal_heard = now
        smoothed = radio.signal_smoothed
        smoothed = float(beacon.rssi) if smoothed is None else smoothed + SIGNAL_WEIGHT * (beacon.rssi - smoothed)
        radio.signal_smoothed = smoothed
        if not radio.signal_announced:
            radio.signal_announced, radio.signal, radio.signal_at = True, round(smoothed), now
            return [Change(Kind.RADIO, radio.bssid, Action.MEASURES_ANNOUNCE)]
        told = radio.signal
        if told is not None and (abs(smoothed - told) < SIGNAL_STEP or now - radio.signal_at < LOAD_EVERY):
            return []
        radio.signal, radio.signal_at = round(smoothed), now
        return [Change(Kind.RADIO, radio.bssid, Action.MEASURES)]

    def _placement(self, client: Client) -> tuple[str, int, str | None]:
        radio = self.radios.get(client.bssid)
        return (client.bssid, client.frequency, radio.ssid if radio else None)

    def _attributes_if_moved(self, client: Client) -> list[Change]:
        """The attributes, when what places the client changed since they were published.

        Each publication is a state write in Home Assistant's Recorder, and the tracker's
        state already says that the client is heard: nothing is published while it stays.
        """
        placement = self._placement(client)
        if placement == client.placement:
            return []
        client.placement = placement
        return [Change(Kind.CLIENT, client.mac, Action.ATTRIBUTES)]
