"""What a connector says of one integration: only where it departs from what Home Assistant already defines.

Home Assistant says itself that a tracker follows a connection, its IPv4 address, its MAC
address and its host name. It says nothing of the link of a client: the words read here for
every integration are those most of them use (``connection``, ``band``, ``ssid``). A connector
adds what its integration writes under another name or in words of its own; a field left out
means "like the others". Everything here reads plain attributes: no state, no registry.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from ..model.models import Source

WIRED = "wired"
WIFI = "wifi"

# The words read for every integration, without case, once spaces and "GHz" are reduced: a
# medium, or a band in GHz, which is a radio.
COMMON_WORDS: Mapping[str, str | float] = {
    **dict.fromkeys(("wired", "ethernet", "wire", "lan"), WIRED),
    **dict.fromkeys(("wifi", "wireless", "wlan", "guest", "guestwifi"), WIFI),
    **dict.fromkeys(("2g", "2.4g", "2.4"), 2.4), **dict.fromkeys(("5g", "5", "5g-2"), 5), **dict.fromkeys(("6g", "6"), 6),
}
# The attributes read for every integration, first one that says something.
LINK_ATTRIBUTES = ("connection", "connection_type")
BAND_ATTRIBUTES = ("band", "frequency_band", "connection_type")


@dataclass(frozen=True, slots=True)
class ByName:
    """The access point that serves a client is given by its name, in this attribute."""

    attribute: str


@dataclass(frozen=True, slots=True)
class ByMac:
    """The access point that serves a client is given by its MAC address, in this attribute."""

    attribute: str


@dataclass(frozen=True, slots=True)
class Words:
    """An attribute whose words are the integration's own: what each one means (wired, Wi-Fi or a band in GHz)."""

    attribute: str
    meanings: Mapping[str, str | float]


@dataclass(frozen=True, slots=True)
class Infrastructure:
    """How a tracker says that it follows a router or an access point, not a client of it.

    The attribute is there, or it holds one of ``values``.
    """

    attribute: str
    values: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Rates:
    """The rates the radio of a client negotiated: towards it, from it, and what turns them into Mbit/s."""

    down: str
    up: str
    to_mbps: float


def _meaning(value: Any, own: Mapping[str, str | float]) -> str | float | None:
    """What one word means, in the integration's own words first, then in the common ones."""
    if value is None or isinstance(value, bool):
        return None
    word = str(value).strip().casefold()
    return own.get(word) or COMMON_WORDS.get(word.replace(" ", "").replace("ghz", "g"))


@dataclass(frozen=True, slots=True)
class Tracker:
    """How to read the device trackers of an integration."""

    # The attribute that says how a client is connected, and its own words.
    link: Words | None = None
    # The attribute that says the band of its radio, and its own words.
    band: Words | None = None
    # The attribute that names the Wi-Fi network it is on.
    network: str = "ssid"
    access_point: ByName | ByMac | None = None
    # Without this attribute the report of a Wi-Fi client is incomplete: what it said before is kept.
    partial_without: str | None = None
    infrastructure: Infrastructure | None = None
    rates: Rates | None = None
    # It scans the network from the Home Assistant host instead of reading the client list of a router.
    scan: bool = False

    @staticmethod
    def _said(chosen: Words | None, common: tuple[str, ...], attributes: Mapping[str, Any]) -> str | float | None:
        """What the first of these attributes that says something means: the integration's own, else the common ones."""
        words = {chosen.attribute: chosen.meanings} if chosen else dict.fromkeys(common, {})
        return next((found for name, own in words.items() if (found := _meaning(attributes.get(name), own)) is not None), None)

    def read_band(self, attributes: Mapping[str, Any]) -> float | None:
        """The band of the radio a client is on, in GHz. A client on a cable has none."""
        link = self._said(self.link, LINK_ATTRIBUTES, attributes)
        if link == WIRED:
            return None
        band = self._said(self.band, BAND_ATTRIBUTES, attributes)
        return next((said for said in (band, link) if isinstance(said, float | int)), None)

    def read_medium(self, attributes: Mapping[str, Any]) -> str | None:
        """How a client is connected: on a cable, by Wi-Fi, or nothing the tracker says.

        A client whose tracker names a band or a Wi-Fi network is on Wi-Fi, whatever else it leaves out.
        """
        link = self._said(self.link, LINK_ATTRIBUTES, attributes)
        if isinstance(link, str):
            return link
        return WIFI if self.read_band(attributes) is not None or attributes.get(self.network) else None

    def read_rates(self, attributes: Mapping[str, Any]) -> tuple[float | None, float | None]:
        """The negotiated rates of a client in Mbit/s, towards it then from it, when this integration gives them."""
        if self.rates is None:
            return None, None
        return _rate(attributes.get(self.rates.down), self.rates.to_mbps), _rate(attributes.get(self.rates.up), self.rates.to_mbps)

    def incomplete(self, attributes: Mapping[str, Any]) -> bool:
        """Whether the report of a client lacks what a complete one holds."""
        return bool(self.partial_without and not attributes.get(self.partial_without) and self.read_medium(attributes) != WIRED)

    def follows_infrastructure(self, attributes: Mapping[str, Any]) -> bool:
        """Whether the tracker follows a router or an access point, not one of its clients."""
        if (rule := self.infrastructure) is None or rule.attribute not in attributes:
            return False
        return not rule.values or str(attributes[rule.attribute]).casefold() in rule.values


def _rate(value: Any, factor: float) -> float | None:
    """A negotiated rate in Mbit/s, or nothing for a figure that cannot be one."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    rate = float(value) * factor
    return round(rate, 1) if math.isfinite(rate) and 0 < rate <= 100_000 else None


@dataclass(frozen=True, slots=True)
class Monitor:
    """How to read the monitors of a supervision tool: a sensor per monitor, found by its translation key."""

    # The sensor that holds the state of a monitor, and what its words mean: answers, does not
    # answer, or the reason why the monitor says nothing now.
    status: str
    states: Mapping[str, bool | str]
    # The sensors that say what kind of check it is, the host it asks and how long the answer took.
    kind: str
    host: str
    response_time: str
    # The kind of check whose host is the literal address of the equipment.
    address_kind: str


@dataclass(frozen=True, slots=True)
class Measures:
    """The sensors of an integration this one can use, by device class."""

    # Those that describe the Internet access rather than one device.
    internet: frozenset[str] = frozenset()
    # Those that measure one equipment, and what they measure: its traffic or its power.
    equipment: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Advice:
    """The option of an integration to turn on when none of its Wi-Fi clients names its access point.

    ``labels`` holds the name of that option as the integration shows it, by language; English serves the others.
    """

    option: str
    labels: Mapping[str, str]


@dataclass(frozen=True, slots=True)
class Connector:
    """One integration, and where it departs from the others."""

    domain: str
    name: str
    tracker: Tracker = Tracker()
    # What its presence entity is, when a record says it by a word of its own.
    presence: Source | None = None
    monitor: Monitor | None = None
    measures: Measures = Measures()
    advice: Advice | None = None


