"""What a connector says of one integration: only where it departs from what Home Assistant already defines.

Home Assistant says itself that a tracker follows a connection, its IPv4 address, its MAC
address and its host name. It says nothing of the link of a client: the words read here for
every integration are those most of them use (``connection``, ``band``, ``ssid``). A connector
adds what its integration writes under another name or in words of its own; a field left out
means "like the others". Everything here reads plain attributes: no state, no registry. The one
exception is the reader of a home radio (Zigbee, Thread), whose channel no entity gives.
"""

from __future__ import annotations

import math
import re
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from ..model.address_plan import private_ipv4
from ..model.declared_radios import bssid as parse_mac
from ..model.declared_radios import ssid
from ..model.finite import is_finite
from ..model.models import Source
from ..model.reservations import MAX_RESERVATIONS

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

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
_BARE_NUMBER = re.compile(r"[\d.]+")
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
class ByDevice:
    """The access point that serves a client is the device Home Assistant says it is connected through.

    Home Assistant defines that field for every device ("Connected via"), so there is no
    attribute to name. Only an integration that keeps it current for each client may be read
    this way: most write there, once and for all, the router that lists the client, whichever
    access point serves it. The router itself is never one: an integration names it too when
    it does not know better.
    """


# The rules that designate an access point by its MAC address rather than by its name.
BY_MAC = (ByMac, ByDevice)


@dataclass(frozen=True, slots=True)
class Words:
    """An attribute whose words are the integration's own: what each one means (wired, Wi-Fi or a band in GHz)."""

    attribute: str
    meanings: Mapping[str, str | float]


@dataclass(frozen=True, slots=True)
class Infrastructure:
    """How a tracker says that it follows a router or an access point, not a client of it.

    The attribute is there, or it holds one of ``values``; or, for an integration that marks
    its clients and not its equipment, a tracker that gives a MAC address lacks every
    attribute of ``client_marks``.
    """

    attribute: str = ""
    values: frozenset[str] = frozenset()
    client_marks: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Rates:
    """The rates the radio of a client negotiated: towards it, from it, and what turns them into Mbit/s."""

    down: str
    up: str
    to_mbps: float


def _meaning(value: Any, own: Mapping[str, str | float], numbers: bool) -> str | float | None:
    """What one word means, in the integration's own words first, then in the common ones.

    A bare number names a band in an attribute that says the band; without ``numbers`` it says
    nothing: in the connection of a client, "5" may be a count, a port or a level.
    """
    if value is None or isinstance(value, bool):
        return None
    word = str(value).strip().casefold()
    if (said := own.get(word)) is not None:
        return said
    return COMMON_WORDS.get(word.replace(" ", "").replace("ghz", "g")) if numbers or not _BARE_NUMBER.fullmatch(word) else None


@dataclass(frozen=True, slots=True)
class Tracker:
    """How to read the device trackers of an integration."""

    # The attribute that says how a client is connected, and its own words.
    link: Words | None = None
    # The attribute that says the band of its radio, and its own words.
    band: Words | None = None
    # The attribute that names the Wi-Fi network it is on.
    network: str = "ssid"
    access_point: ByName | ByMac | ByDevice | None = None
    # Without this attribute the report of a Wi-Fi client is incomplete: what it said before is kept.
    partial_without: str | None = None
    infrastructure: Infrastructure | None = None
    rates: Rates | None = None
    # It scans the network from the Home Assistant host instead of reading the client list of a router.
    scan: bool = False

    @staticmethod
    def _said(chosen: Words | None, common: tuple[str, ...], attributes: Mapping[str, Any], *,
              numbers: bool = True) -> str | float | None:
        """What the first of these attributes that says something means: the integration's own, then the common ones."""
        if chosen is not None and (found := _meaning(attributes.get(chosen.attribute), chosen.meanings, numbers)) is not None:
            return found
        return next((found for name in common if (found := _meaning(attributes.get(name), {}, numbers)) is not None), None)

    def _link(self, attributes: Mapping[str, Any]) -> str | float | None:
        """What the tracker says of the connection of a client: a medium, or the band of its radio."""
        return self._said(self.link, LINK_ATTRIBUTES, attributes, numbers=False)

    def read_band(self, attributes: Mapping[str, Any]) -> float | None:
        """The band of the radio a client is on, in GHz. A client on a cable has none."""
        link = self._link(attributes)
        if link == WIRED:
            return None
        band = self._said(self.band, BAND_ATTRIBUTES, attributes)
        return next((said for said in (band, link) if isinstance(said, float | int)), None)

    def read_medium(self, attributes: Mapping[str, Any]) -> str | None:
        """How a client is connected: on a cable, by Wi-Fi, or nothing the tracker says.

        A client whose tracker names a band or a Wi-Fi network is on Wi-Fi, whatever else it leaves out.
        """
        link = self._link(attributes)
        if isinstance(link, str):
            return link
        return WIFI if self.read_band(attributes) is not None or ssid(attributes.get(self.network)) else None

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
        if (rule := self.infrastructure) is None:
            return False
        if rule.client_marks:
            return "mac" in attributes and not any(mark in attributes for mark in rule.client_marks)
        if rule.attribute not in attributes:
            return False
        return not rule.values or str(attributes[rule.attribute]).casefold() in rule.values


def _rate(value: Any, factor: float) -> float | None:
    """A negotiated rate in Mbit/s, or nothing for a figure that cannot be one."""
    if not is_finite(value):
        # Not a number, or a whole number too large to compute with: an attribute can hold either.
        return None
    rate = value * factor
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
class ReservationList:
    """The addresses a router keeps for given devices: a sensor, found by its translation key, whose attribute lists them.

    Each item of the list holds the MAC address of the device, the address kept for it, its name
    and whether the reservation is on, under these keys.
    """

    sensor: str
    attribute: str
    mac: str = "mac"
    ip: str = "ip"
    name: str = "name"
    enabled: str = "enabled"

    def read(self, attributes: Mapping[str, Any]) -> dict[str, tuple[str, str]] | None:
        """The address and the name kept for each MAC address, or None when there is no list. An item that cannot be read is left out alone."""
        items = attributes.get(self.attribute)
        if not isinstance(items, list | tuple):
            return None
        found: dict[str, tuple[str, str]] = {}
        for item in items[:MAX_RESERVATIONS]:
            if not isinstance(item, Mapping) or item.get(self.enabled, True) is not True:
                # Kept by the router and turned off: it gives that address to nobody.
                continue
            mac, name = parse_mac(str(item.get(self.mac) or "")), item.get(self.name)
            if mac is not None and (ip := private_ipv4(item.get(self.ip))) is not None:
                found.setdefault(mac, (ip, _one_line(name)))
        return found


def _one_line(name: Any) -> str:
    """A name written on the router as one printable line."""
    return " ".join("".join(char if char.isprintable() else " " for char in name).split())[:80] if isinstance(name, str) else ""


@dataclass(frozen=True, slots=True)
class HomeReading:
    """One Zigbee or Thread network, as its integration tells it."""

    channel: int | None
    # Which one it is when its integration runs several, as their administrator named them.
    name: str = ""
    # It runs on a radio that also runs the other protocol: both are then on one channel, and change it together.
    shared_radio: bool = False
    # The channels the network itself allows, when something says it; None when nothing does.
    allowed: frozenset[int] | None = None
    # Its bridge, its border router or what stands before it does not answer now: its channel is at best the last one known.
    silent: bool = False


@dataclass(frozen=True, slots=True)
class HomeRadio:
    """Another radio of the home on 2.4 GHz, beside Wi-Fi: how to read the channels its networks use.

    ``read_channels`` answers from what Home Assistant already holds, keeps what ``HomeReading``
    names and nothing else, and may raise when the integration is not ready: the caller then goes by
    the channel last read. A network that is there and whose channel cannot be read now has none;
    one that is not there any more is left out.
    """

    # The name the panel shows, with its technology: "Zigbee ZHA".
    label: str
    read_channels: Callable[[HomeAssistant], Awaitable[Sequence[HomeReading]]]
    # Its devices follow a change of channel by themselves; else some may have to be paired again.
    follows: bool = False
    # The integration that has to run, and whose source switch counts, when it is not the connector's own.
    through: str | None = None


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
    radio: HomeRadio | None = None
    # The addresses its router keeps, when a sensor lists them.
    reservations: ReservationList | None = None
