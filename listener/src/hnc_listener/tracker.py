"""What the listener knows about clients and radios, and when Home Assistant must hear of it.

The tracker holds no clock and no connection: each call receives the time and returns the
changes to publish, so that every rule is tested with plain values.

- A client is home from its first frame with a declared BSSID, and away once it has not been
  heard for ``away_after`` seconds. Its entity is removed once it has not been heard for
  ``forget_after`` seconds.
- Its attributes are published at once when what places it changes (BSSID, network name,
  frequency), and otherwise at most once per ``attribute_interval`` (five minutes).
- A radio is announced at its first beacon and published again when what it announces
  changes; a radio that is no longer declared is removed.
"""

from __future__ import annotations

import enum
from collections.abc import Mapping
from dataclasses import dataclass, field

from .channels import band_of, channel_of
from .frames import ClientFrame, RadioBeacon

# Attributes of a client still being heard are refreshed at most this often, in seconds: each
# publication is a state write in Home Assistant's Recorder, and the listener decides presence
# itself, so a fresher last_seen would add writes without telling more.
ATTRIBUTE_INTERVAL = 300.0


class Kind(enum.Enum):
    CLIENT = "client"
    RADIO = "radio"


class Action(enum.Enum):
    ANNOUNCE = "announce"  # discovery configuration, then state and attributes
    STATE = "state"
    ATTRIBUTES = "attributes"
    REMOVE = "remove"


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
    frames: int
    home: bool = True
    published_at: float | None = None
    placement: tuple[str, int, str | None] | None = None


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


@dataclass(slots=True)
class Tracker:
    away_after: float
    forget_after: float
    attribute_interval: float = ATTRIBUTE_INTERVAL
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
            client = Client(frame.client, frame.bssid, frame.frequency, frame.rssi, now, 1)
            self.clients[frame.client] = client
            client.placement = self._placement(client)
            client.published_at = now
            return [Change(Kind.CLIENT, client.mac, Action.ANNOUNCE)]
        client.bssid, client.frequency, client.last_seen = frame.bssid, frame.frequency, now
        client.frames += 1
        if frame.rssi is not None:
            client.rssi = frame.rssi
        changes: list[Change] = []
        if not client.home:
            client.home = True
            changes.append(Change(Kind.CLIENT, client.mac, Action.STATE))
        changes.extend(self._attributes_if_due(client, now))
        return changes

    def beacon(self, beacon: RadioBeacon, now: float) -> list[Change]:
        """Record what a declared radio announces."""
        if beacon.bssid not in self.declared:
            return []
        radio = self.radios.get(beacon.bssid)
        if radio is None:
            radio = Radio(beacon.bssid, beacon.frequency)
            self.radios[beacon.bssid] = radio
        before = (radio.frequency, radio.ssid, radio.channel, radio.channel_width, radio.standard)
        radio.frequency = beacon.frequency
        # A hidden network leaves the name empty: the name heard before stays.
        radio.ssid = beacon.ssid or radio.ssid
        radio.channel = beacon.channel or radio.channel
        radio.channel_width = beacon.channel_width or radio.channel_width
        radio.standard = beacon.standard or radio.standard
        radio.last_beacon = now
        after = (radio.frequency, radio.ssid, radio.channel, radio.channel_width, radio.standard)
        changes: list[Change] = []
        if not radio.announced:
            radio.announced = True
            changes.append(Change(Kind.RADIO, radio.bssid, Action.ANNOUNCE))
        elif after != before:
            changes.append(Change(Kind.RADIO, radio.bssid, Action.STATE))
        if after[1] != before[1] or after[0] != before[0]:
            # The clients of this radio now read another name or band.
            for client in self.clients.values():
                if client.bssid == radio.bssid:
                    changes.extend(self._attributes_if_due(client, now))
        return changes

    # Time and declarations ---------------------------------------------------------------

    def tick(self, now: float) -> list[Change]:
        """Clients that went away or are forgotten, and attributes that fell due."""
        changes: list[Change] = []
        for mac in list(self.clients):
            client = self.clients[mac]
            silent = now - client.last_seen
            if silent >= self.forget_after:
                del self.clients[mac]
                changes.append(Change(Kind.CLIENT, mac, Action.REMOVE))
            elif client.home and silent >= self.away_after:
                client.home = False
                changes.append(Change(Kind.CLIENT, mac, Action.STATE))
            elif client.home:
                changes.extend(self._attributes_if_due(client, now))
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

    def restore_client(self, mac: str, attributes: Mapping[str, object], now: float) -> None:
        """Take back a client from the attributes it last published (retained by the broker)."""
        bssid, frequency = attributes.get("bssid"), attributes.get("frequency")
        last_seen, frames = attributes.get("last_seen_ts"), attributes.get("frames")
        if not isinstance(bssid, str) or not isinstance(frequency, int) or not isinstance(last_seen, (int, float)):
            return
        if mac in self.clients or last_seen > now:
            return
        rssi = attributes.get("listener_rssi")
        client = Client(
            mac,
            bssid,
            frequency,
            rssi if isinstance(rssi, int) else None,
            float(last_seen),
            frames if isinstance(frames, int) and frames >= 0 else 0,
            home=now - last_seen < self.away_after,
            published_at=float(last_seen),
        )
        client.placement = self._placement(client)
        self.clients[mac] = client

    def restore_radio(self, bssid: str, attributes: Mapping[str, object]) -> None:
        """Take back a radio's frequency and announcement from its last attributes."""
        frequency = attributes.get("frequency")
        if bssid in self.radios or not isinstance(frequency, int) or band_of(frequency) is None:
            return
        ssid, width, standard = attributes.get("ssid"), attributes.get("channel_width"), attributes.get("standard")
        last = attributes.get("last_beacon_ts")
        self.radios[bssid] = Radio(
            bssid,
            frequency,
            ssid if isinstance(ssid, str) else None,
            channel_of(frequency),
            width if isinstance(width, int) else None,
            standard if isinstance(standard, str) else None,
            float(last) if isinstance(last, (int, float)) else 0.0,
            announced=True,
        )

    # Inside ------------------------------------------------------------------------------

    def _placement(self, client: Client) -> tuple[str, int, str | None]:
        radio = self.radios.get(client.bssid)
        return (client.bssid, client.frequency, radio.ssid if radio else None)

    def _attributes_if_due(self, client: Client, now: float) -> list[Change]:
        placement = self._placement(client)
        moved = placement != client.placement
        # Only what was heard since the last publication is worth publishing again.
        due = client.published_at is None or (
            client.last_seen > client.published_at and now - client.published_at >= self.attribute_interval
        )
        if not moved and not due:
            return []
        client.placement, client.published_at = placement, now
        return [Change(Kind.CLIENT, client.mac, Action.ATTRIBUTES)]
