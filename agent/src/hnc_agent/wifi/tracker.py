"""What the listener knows about clients and radios, and when Home Assistant must hear of it.

The tracker holds no clock and no connection: each call receives the time and returns the
changes to publish, so that every rule is tested with plain values. The time it is given is
the one delays are measured on (the caller's clock that only moves forward): every time it
keeps is in that frame, and the caller dates what it publishes from them. What the broker
retained is dated by the wall clock: ``restore_*`` take both readings and bring it over.

- A client is home from a frame with a declared BSSID that shows it joined (a data frame, or
  the access point accepting it) and follows another frame of its own, its request to join
  included, within ``MET_WITHIN`` seconds: a frame received with a weak signal can come
  through damaged, the card saying nothing of it, and the address it then names is nobody's
  and is not heard twice. It is away once it has not been heard for ``away_after`` seconds.
  Its entity is removed once it has not been heard for ``forget_after`` seconds. A request to
  join makes no client present.
- At most ``CLIENT_LIMIT`` clients are kept and ``NEW_CLIENTS_A_MINUTE`` new ones announced in a
  minute. Beyond, the client away for the longest leaves its place; with none away, and
  beyond the rate, a new address is refused and counted (``refused``).
- A radio is where it says it is: its frequency is the one of the channel it announces, and
  a client's the one of its radio. A frame received on a channel beside changes nothing.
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
from dataclasses import dataclass, field, replace
from math import isfinite

from .addresses import normalize
from .channels import band_of, channel_of, frequency_of
from .frames import BANDS, ROAMING, SECURITIES, STANDARDS, ClientFrame, RadioBeacon

# A radio's load is told again when its occupancy moved by this many points, and at most
# once in this many seconds.
LOAD_STEP, LOAD_EVERY = 5, 60.0
# A measure not heard for this long is no longer current: it then reads unknown.
RADIO_SILENT = 300.0
# The signal a radio is received with is told again when it moved by this many dB; each beacon
# weighs this much in the smoothed value, so that one odd frame does not move it.
SIGNAL_STEP, SIGNAL_WEIGHT = 3, 0.25
# Anyone within radio range can send frames that name a declared BSSID with a new address each
# time. The clients kept are therefore bounded, and so are the new ones announced in a
# minute: beyond either, a new address is refused and counted, and nothing is published.
CLIENT_LIMIT = 512
NEW_CLIENTS_A_MINUTE = 30
# An address never heard is a client once a frame of it follows another within this time. The
# addresses heard once are bounded, the one heard the longest ago leaving first.
MET_WITHIN, MET_LIMIT = 3600.0, 256
# What a station said it can do when it asked to join waits this long for the station to be
# seen joined, for this many stations at most.
ASKED_FOR, ASKED_LIMIT = 60.0, 64
# The link addresses of multi-link clients that are kept, and those one client may have.
LINK_LIMIT, LINKS_A_CLIENT = 1024, 8
# How long a multi-link client stays placed under a BSSID it is no longer heard with, while it
# is heard on another of its links.
LINK_HOLD = 30.0
# No time at all: a radio never heard, a measure never told. It lies before every reading of a
# clock, whatever that clock counts from.
NEVER = float("-inf")


class Kind(enum.Enum):
    """What a change is about."""

    CLIENT = "client"
    RADIO = "radio"


class Action(enum.Enum):
    """What of it is to publish."""

    ANNOUNCE = "announce"  # discovery configuration, then state and attributes
    STATE = "state"
    ATTRIBUTES = "attributes"
    REMOVE = "remove"
    MEASURES_ANNOUNCE = "measures_announce"  # discovery of the measure sensors a radio has, then its measures
    MEASURES = "measures"


@dataclass(frozen=True, slots=True)
class Change:
    """One thing to publish: ``key`` is the address of the client or the BSSID of the radio."""

    kind: Kind
    key: str
    action: Action


@dataclass(slots=True)
class Client:
    """One client, as heard last."""

    mac: str
    bssid: str
    frequency: int
    rssi: int | None
    last_seen: float
    home: bool = True
    placement: tuple[str, int, str | None] | None = None
    # The addresses a multi-link client sends from, one per link, when they differ from its own.
    links: tuple[str, ...] = ()
    # When a frame was last heard with the BSSID the client is placed under.
    placed_seen: float = NEVER
    # What the client said it can do when it asked to join: the newest Wi-Fi generation, its
    # bands, and when that was last learnt. Nothing until one of its requests was heard.
    standard: str | None = None
    bands: tuple[str, ...] = ()
    capabilities_at: float | None = None


@dataclass(slots=True)
class Radio:
    """One declared radio, as heard last."""

    bssid: str
    frequency: int
    ssid: str | None = None
    channel: int | None = None
    channel_width: int | None = None
    standard: str | None = None
    last_beacon: float = NEVER
    announced: bool = False
    # The frequency the radio announced it is about to move to, and when that was last heard;
    # None once it is heard there, or while it announces none. Nothing of it is published.
    switch_to: int | None = None
    switch_heard: float = NEVER
    security: str | None = None
    # The aids to roaming the radio announces; None until a beacon said so.
    roaming: tuple[str, ...] | None = None
    # The load last told (clients, channel occupancy in percent), None while nothing current
    # is told; when it was told, and when the radio last announced a load.
    # Its clients and the occupancy of its channel; no count of clients for a network hosted
    # by another beacon, which takes that beacon's occupancy and not its clients.
    load: tuple[int | None, int] | None = None
    load_at: float = NEVER
    load_heard: float = NEVER
    load_announced: bool = False
    # The signal the listener receives the radio with, in dBm: smoothed over its beacons, the
    # value last told (None while nothing current is told), when it was told and last heard.
    signal_smoothed: float | None = None
    signal: int | None = None
    signal_at: float = NEVER
    signal_heard: float = NEVER
    signal_announced: bool = False


def _best(standard: str | None, bands: tuple[str, ...], frame: ClientFrame) -> tuple[str | None, tuple[str, ...]]:
    """The newest generation and every band, between what a station said before and what a request says."""
    known = STANDARDS.index(standard) if standard else -1
    said = STANDARDS.index(frame.standard) if frame.standard in STANDARDS else -1
    return (frame.standard if said > known else standard,
            tuple(name for name in BANDS if name in bands or name in frame.bands))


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
    """Everything heard, and what each frame and each moment change of it."""

    away_after: float
    forget_after: float
    clients: dict[str, Client] = field(default_factory=dict)
    radios: dict[str, Radio] = field(default_factory=dict)
    declared: frozenset[str] = frozenset()
    # New addresses refused since the start, by the bound on the clients or on the announcements.
    refused: int = 0
    # What stations not known yet said they can do, and when: address -> (standard, bands, time).
    _asked: dict[str, tuple[str | None, tuple[str, ...], float]] = field(default_factory=dict)
    # The addresses heard once, and when, the oldest first: nobody is told of them.
    _met: dict[str, float] = field(default_factory=dict)
    # The minute in progress for the new clients: when it began, and how many it admitted.
    _admitted: tuple[float, int] = (NEVER, 0)
    # The address a multi-link client sends from on a link, and the address the network knows
    # it by, as its request to join said: link address -> MLD address, the oldest first.
    _links: dict[str, str] = field(default_factory=dict)

    # Frames ------------------------------------------------------------------------------

    def client_frame(self, frame: ClientFrame, now: float) -> list[Change]:
        """Record a frame between a client and a declared BSSID."""
        if frame.bssid not in self.declared:
            return []
        merged: list[Change] = []
        if frame.mld is not None:
            merged = self._link(frame.client, frame.mld)
        elif not frame.present and frame.client in self._links:
            # A request to join that names no multi-link device: this address joins as itself. Nothing proves
            # who sent the request that linked it (a listener cannot), so the latest request decides, and a
            # link learnt from a forged or stale one does not outlive the next genuine one.
            merged = self._unlink(frame.client)
        if (known := self._links.get(frame.client)) is not None:
            # A frame on one link of a multi-link client is a frame of that client.
            frame = replace(frame, client=known)
        return [*merged, *self._client_frame(frame, now)]

    def _link(self, link: str, mld: str) -> list[Change]:
        """Remember that ``link`` is an address of the multi-link client ``mld``; returns the removal of a client met under it.

        A client heard before its request to join was met under its link address: it leaves,
        and what follows is told under the address the network knows the device by.
        """
        self._links.pop(link, None)
        while len(self._links) >= LINK_LIMIT:
            del self._links[next(iter(self._links))]
        self._links[link] = mld
        changes: list[Change] = []
        if link in self.clients:
            del self.clients[link]
            changes.append(Change(Kind.CLIENT, link, Action.REMOVE))
        if (client := self.clients.get(mld)) is not None and link not in client.links and len(client.links) < LINKS_A_CLIENT:
            client.links = tuple(sorted({*client.links, link}))
            changes.append(Change(Kind.CLIENT, mld, Action.ATTRIBUTES))
        return changes

    def _unlink(self, link: str) -> list[Change]:
        """Forget that ``link`` is an address of a multi-link client; returns the change of that client's attributes."""
        mld = self._links.pop(link)
        if (client := self.clients.get(mld)) is None or link not in client.links:
            return []
        client.links = tuple(address for address in client.links if address != link)
        return [Change(Kind.CLIENT, mld, Action.ATTRIBUTES)]

    def _client_frame(self, frame: ClientFrame, now: float) -> list[Change]:
        client = self.clients.get(frame.client)
        if not frame.present:
            # A request to join: what the station can do, and no presence.
            if client is None:
                self._heard_twice(frame.client, now)
                self._remember(frame, now)
                return []
            return [Change(Kind.CLIENT, client.mac, Action.ATTRIBUTES)] if self._learn(client, frame, now) else []
        if client is None:
            if not self._heard_twice(frame.client, now):
                return []
            left = self._admit(now)
            if left is None:
                self.refused += 1
                return []
            del self._met[frame.client]
            client = Client(frame.client, frame.bssid, self._frequency(frame), frame.rssi, now, placed_seen=now)
            client.links = tuple(sorted(link for link, mld in self._links.items() if mld == frame.client))[:LINKS_A_CLIENT]
            self.clients[frame.client] = client
            client.placement = self._placement(client)
            self._learn(client, frame, now)
            asked = self._asked.pop(frame.client, None)
            if asked is not None and now - asked[2] < ASKED_FOR and (asked[0] or asked[1]):
                client.standard, client.bands, client.capabilities_at = asked
            return [*left, Change(Kind.CLIENT, client.mac, Action.ANNOUNCE)]
        if client.links and client.home and frame.bssid != client.bssid and now - client.placed_seen < LINK_HOLD:
            # A multi-link client talks on several links at once, each with its own BSSID: it
            # is there, and stays where it is placed while that link is heard, so that it is
            # not told as moving at each frame.
            client.last_seen = now
            return [Change(Kind.CLIENT, client.mac, Action.ATTRIBUTES)] if self._learn(client, frame, now) else []
        client.bssid, client.frequency, client.last_seen, client.placed_seen = frame.bssid, self._frequency(frame), now, now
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
        found = radio is None
        if radio is None:
            radio = Radio(beacon.bssid, beacon.frequency)
            self.radios[beacon.bssid] = radio
        before = (radio.frequency, radio.ssid, radio.channel, radio.channel_width, radio.standard, radio.security, radio.roaming)
        # A hidden network leaves the name empty: the name heard before stays.
        radio.ssid = beacon.ssid or radio.ssid
        radio.channel = beacon.channel or radio.channel
        # The radio is on the channel it announces. Its beacon is also received on the channels
        # beside, where the card may be tuned: the frequency it was received on says where the
        # radio is only when the beacon names no channel of that band.
        band = band_of(beacon.frequency)
        radio.frequency = (frequency_of(radio.channel, band) if radio.channel is not None and band is not None else None) or beacon.frequency
        radio.channel_width = beacon.channel_width or radio.channel_width
        radio.standard = beacon.standard or radio.standard
        # A protection that cannot be read says nothing: the one read before stays.
        radio.security = beacon.security or radio.security
        radio.roaming = beacon.roaming
        radio.last_beacon = now
        if beacon.switch_to is not None:
            radio.switch_to, radio.switch_heard = beacon.switch_to, now
        elif radio.switch_to == radio.frequency:
            # It is where it said it would go.
            radio.switch_to = None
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
        if found or after[1] != before[1] or after[0] != before[0]:
            # The clients of this radio are where it is, and read its name.
            for client in self.clients.values():
                if client.bssid == radio.bssid:
                    client.frequency = radio.frequency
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

    def forget(self, mac: str) -> None:
        """Erase a client removed from Network Center: its place, its links and what it said it can do.

        One that is still there is met again at its next frames, as a client never heard.
        """
        self.clients.pop(mac, None)
        self._met.pop(mac, None)
        self._asked.pop(mac, None)
        for link in [link for link, mld in self._links.items() if mld == mac]:
            del self._links[link]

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

    def restore_client(self, mac: str, attributes: Mapping[str, object], now: float, home: bool | None = None,
                       wall_now: float | None = None) -> None:
        """Take back a client from the attributes and the state it last published (retained by the broker).

        ``wall_now`` is the wall clock's reading at ``now``: the times the broker kept are wall
        times, checked against it and brought into the frame delays are measured in. Left
        out, both are one clock.

        A client the listener left present (``home``) stays present, as from this restart:
        nothing was published while it stayed where it was, so the time in its attributes
        only says when it last moved. It has the away delay to be heard again. A client left
        away keeps the time it was last heard, which counts towards forgetting it. Without a
        retained state (``home`` is None) the time in the attributes decides.
        """
        if mac in self.clients or len(self.clients) >= CLIENT_LIMIT:
            # Known already, or beyond what the listener keeps: not taken back.
            return
        frequency = attributes.get("frequency")
        bssid = normalize(found) if isinstance(found := attributes.get("bssid"), str) else None
        # A time that cannot be one (not finite, out of reach, after this start) restores nothing:
        # the client is heard again or not at all, and no later message is built from that value.
        # The same holds for an access point that is no address and a frequency outside the bands.
        wall = now if wall_now is None else wall_now
        # From the wall clock's frame to the one delays are measured in.
        shift = now - wall
        last_seen = _moment(attributes.get("last_seen_ts"), wall)
        if bssid is None or type(frequency) is not int or band_of(frequency) is None or last_seen is None:
            return
        left_present = home is True
        if home is None:
            home = wall - last_seen < self.away_after
        rssi = attributes.get("listener_rssi")
        client = Client(
            mac,
            bssid,
            frequency,
            _whole(rssi, -128, 0),
            now if left_present else last_seen + shift,
            home=home,
        )
        said = attributes.get("capabilities")
        if isinstance(said, Mapping):
            standard, bands, heard = said.get("standard"), said.get("bands"), said.get("heard_ts")
            client.standard = standard if standard in STANDARDS else None
            client.bands = tuple(name for name in BANDS if isinstance(bands, list) and name in bands)
            if client.standard or client.bands:
                # What cannot be dated is not told: a time that cannot be one leaves it undated.
                learnt = _moment(heard, wall)
                client.capabilities_at = None if learnt is None else learnt + shift
        # The addresses a multi-link client sends from: its frames are its own again from the start.
        links = attributes.get("links")
        client.links = tuple(sorted({found for raw in (links if isinstance(links, list) else [])
                                     if isinstance(raw, str) and (found := normalize(raw)) is not None and found != mac}))[:LINKS_A_CLIENT]
        for link in client.links:
            if len(self._links) < LINK_LIMIT:
                self._links[link] = mac
        client.placement = self._placement(client)
        self.clients[mac] = client

    def restore_radio(self, bssid: str, attributes: Mapping[str, object], now: float, wall_now: float | None = None) -> None:
        """Take back a radio's frequency and announcement from its last attributes.

        The time of its last beacon is taken back only when it can be one; a radio restored
        without it has not been heard yet, as far as this session knows. The channel is the
        primary channel the radio announced, which may differ from the channel of the
        frequency its beacon was received on: it is taken back when it is a whole number that
        exists on that band, and is the channel of the frequency otherwise. ``wall_now`` is
        the wall clock's reading at ``now``, as for a client.
        """
        frequency = attributes.get("frequency")
        if bssid in self.radios or type(frequency) is not int or (band := band_of(frequency)) is None:
            return
        wall = now if wall_now is None else wall_now
        ssid, width, standard = attributes.get("ssid"), attributes.get("channel_width"), attributes.get("standard")
        last = _moment(attributes.get("last_beacon_ts"), wall)
        announced = attributes.get("channel")
        security, roaming = attributes.get("security"), attributes.get("roaming")
        self.radios[bssid] = Radio(
            bssid,
            frequency,
            ssid if isinstance(ssid, str) and len(ssid) <= _SSID_LONGEST else None,
            announced if type(announced) is int and frequency_of(announced, band) is not None else channel_of(frequency),
            width if type(width) is int and width in _WIDTHS else None,
            standard if standard in STANDARDS else None,
            NEVER if last is None else last + (now - wall),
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
        if utilization is not None and (stations is not None or measures.get("stations") is None):
            # Heard at the radio's last beacon at the latest. A hosted network has no count of
            # its own, published as null; a count that is no count restores no load at all.
            radio.load, radio.load_heard = (stations, utilization), radio.last_beacon
        if signal is not None:
            radio.signal, radio.signal_smoothed, radio.signal_heard = signal, float(signal), radio.last_beacon

    # Inside ------------------------------------------------------------------------------

    def _frequency(self, frame: ClientFrame) -> int:
        """Where a client is: on the frequency of its radio, once that radio was heard."""
        radio = self.radios.get(frame.bssid)
        return radio.frequency if radio is not None else frame.frequency

    def _heard_twice(self, mac: str, now: float) -> bool:
        """Whether this address was already heard lately; the first time it is only remembered."""
        heard = self._met.get(mac)
        if heard is not None and now - heard < MET_WITHIN:
            return True
        self._met.pop(mac, None)
        while len(self._met) >= MET_LIMIT:
            del self._met[next(iter(self._met))]
        self._met[mac] = now
        return False

    def _admit(self, now: float) -> list[Change] | None:
        """Make room for one new client: the removals it takes, or None when it is refused."""
        began, admitted = self._admitted
        if now - began >= 60.0:
            began, admitted = now, 0
        if admitted >= NEW_CLIENTS_A_MINUTE:
            return None
        left: list[Change] = []
        if len(self.clients) >= CLIENT_LIMIT:
            away = [client for client in self.clients.values() if not client.home]
            if not away:
                return None
            oldest = min(away, key=lambda client: client.last_seen)
            del self.clients[oldest.mac]
            left.append(Change(Kind.CLIENT, oldest.mac, Action.REMOVE))
        self._admitted = (began, admitted + 1)
        return left

    def _remember(self, frame: ClientFrame, now: float) -> None:
        """Keep what a station not known yet said it can do, until it is seen joined."""
        if frame.standard is None and not frame.bands:
            return
        for mac in [mac for mac, asked in self._asked.items() if now - asked[2] >= ASKED_FOR]:
            del self._asked[mac]
        asked = self._asked.get(frame.client)
        if asked is None and len(self._asked) >= ASKED_LIMIT:
            return
        # A station asks on each band with what exists there: the best of what it said is kept,
        # as for a client already known.
        standard, bands = _best(asked[0], asked[1], frame) if asked is not None else (frame.standard, frame.bands)
        self._asked[frame.client] = (standard, bands, now)

    def _learn(self, client: Client, frame: ClientFrame, now: float) -> bool:
        """Keep the best of what a client said it can do; whether this frame taught something."""
        if frame.standard is None and not frame.bands:
            return False
        standard, bands = _best(client.standard, client.bands, frame)
        if (standard, bands) == (client.standard, client.bands):
            return False
        client.standard, client.bands, client.capabilities_at = standard, bands, now
        return True

    def _load(self, radio: Radio, beacon: RadioBeacon, now: float) -> list[Change]:
        """The load a beacon announces, told when it moved enough and not too often."""
        if beacon.utilization is None:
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
