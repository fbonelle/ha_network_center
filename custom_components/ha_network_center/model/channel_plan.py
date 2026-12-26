"""The room each radio takes on its band, and which channel would serve it better.

Pure functions on what the Wi-Fi listeners hear of the declared radios and on the channels of the
other radios of the home. The room a radio takes comes from its channel and its width. On 5 and
6 GHz a wide channel is a fixed block of its band. On 2.4 GHz a 40 MHz channel adds 20 MHz four
channels above or below the one announced; near an end of the band one side only exists, elsewhere
both are possible and only what the two share is certain. So are the two places a 320 MHz channel
may take on 6 GHz.

A channel is only ever said to be better than another by what is heard: fewer networks of the home
on it, or a load clearly lower, as an analysis of the channels measured it (see ``channel_usage``)
or, without one, as the radios announce it. What the neighbours use is known by an analysis only,
and is never claimed without one. The radios of one network on one channel are taken together:
they share it on purpose.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .impact import ImpactMap, names_of_radio

# The three channels of 2.4 GHz that do not touch each other at 20 MHz.
CLEAR_24 = (1, 6, 11)
# How much quieter another channel has to be, in points, to be worth a change.
QUIETER_BY = 30
# The channels of Zigbee and Thread on 2.4 GHz, and those tried first for a network to move: they
# stand between or beyond the three clear channels of Wi-Fi. Many devices do not know channel 26.
HOME_CHANNELS = range(11, 27)
_HOME_FIRST = (25, 20, 15, *(channel for channel in range(24, 10, -1) if channel not in (20, 15)))
# The channels where an access point first listens for radars.
RADAR = range(52, 145)

type Span = tuple[int, int]

# The 5 GHz channels stand in groups of eight that no channel crosses: 36 to 64, 100 to 128, 132 to 144, 149 to 177.
_BLOCKS_5 = ((36, 64), (100, 128), (132, 144), (149, 177))


def _block(channel: int, first: int, last: int, width: int) -> Span | None:
    """The first and last channel of the fixed block a wide channel takes, from the first one of its group."""
    count = width // 20
    start = first + (channel - first) // (4 * count) * 4 * count
    return (start, start + 4 * (count - 1)) if start + 4 * (count - 1) <= last else None


def possible_spans(band: float, channel: int, width: int) -> tuple[Span, ...]:
    """The rooms a channel may take, in MHz; several when what is announced does not tell which."""
    if band == 2.4:
        middle = 2484 if channel == 14 else 2407 + 5 * channel
        if width != 40:
            return ((middle - 10, middle + 10),)
        sides = [other for other in (channel + 4, channel - 4) if 1 <= other <= 13]
        return tuple((min(middle, 2407 + 5 * other) - 10, max(middle, 2407 + 5 * other) + 10) for other in sides)
    base, groups = (5000, _BLOCKS_5) if band == 5 else (5950, ((1, 233),))
    group = next((item for item in groups if item[0] <= channel <= item[1]), None)
    if group is None:
        return ()
    if width == 320:
        # Two sets of blocks exist, half a block apart.
        found = [_block(channel, start, group[1], 320) for start in (group[0], group[0] + 32) if channel >= start]
    else:
        found = [_block(channel, *group, width)]
    # A width that does not fit where the channel stands says nothing more than the channel itself.
    blocks = [item for item in found if item] or [(channel, channel)]
    return tuple((base + 5 * low - 10, base + 5 * high + 10) for low, high in blocks)


def overlap(left: Span, right: Span) -> bool:
    """Whether two rooms share some frequencies."""
    return left[0] < right[1] and right[0] < left[1]


@dataclass(frozen=True)
class HeardRadio:
    """One declared radio as the listeners hear it, whatever the number of its networks."""

    node_id: str
    band: float
    channel: int
    width: int
    spans: tuple[Span, ...]
    # The place of the radio among those of its band, when its equipment declares several.
    index: int | None
    utilization: int | None
    stations: int | None
    # The router and the names it belongs to: the radios of a mesh share them, and a channel, on purpose.
    group: tuple[str | None, tuple[str, ...]]

    @property
    def certain(self) -> Span:
        """The room the radio takes in every case."""
        return max(low for low, _ in self.spans), min(high for _, high in self.spans)

    def touches(self, other: HeardRadio) -> bool:
        """Whether the two share some room wherever each of them stands."""
        return self.band == other.band and all(overlap(mine, theirs) for mine in self.spans for theirs in other.spans)

    def reference(self) -> dict[str, Any]:
        return {"node_id": self.node_id, **({"index": self.index} if self.index else {})}


def heard_radios(network: ImpactMap) -> list[HeardRadio]:
    """The declared radios with a channel heard now, in the order of the rows then of their declaration."""
    found: list[HeardRadio] = []
    for key, row in network.rows.items():
        facts = {item["bssid"]: item for item in row.get("heard_radios") or ()}
        if not facts:
            continue
        declared = row.get("wifi_radios") or ()
        places: dict[float, int] = {}
        for radio in declared:
            band = radio.get("band_ghz")
            if band is None:
                continue
            places[band] = places.get(band, 0) + 1
            several = sum(item.get("band_ghz") == band for item in declared) > 1
            heard = [facts[item["bssid"]] for item in radio.get("networks") or () if item.get("bssid") in facts]
            told = next((item for item in heard if item.get("channel")), None)
            if told is None:
                continue
            width = told.get("channel_width_mhz") or 20
            if not (spans := possible_spans(band, told["channel"], width)):
                continue
            names = tuple(sorted(set(names_of_radio(radio))))
            busy = [item["utilization"] for item in heard if item.get("utilization") is not None]
            counts = [item["stations"] for item in heard if item.get("stations") is not None]
            found.append(HeardRadio(key, band, told["channel"], width, spans, places[band] if several else None,
                                    max(busy) if busy else None, sum(counts) if counts else None,
                                    (network.owner(key), names or (key,))))
    return found


@dataclass(frozen=True)
class HomeNetwork:
    """A Zigbee or Thread network of the home: a narrow channel of 2.4 GHz, far weaker than Wi-Fi."""

    name: str
    channel: int

    @property
    def span(self) -> Span:
        middle = 2405 + 5 * (self.channel - 11)
        return middle - 1, middle + 1

    def reference(self) -> dict[str, Any]:
        return {"name": self.name, "channel": self.channel}


@dataclass
class Unit:
    """The radios of one network on one channel, and the channel they stand on once a change was proposed."""

    radios: list[HeardRadio]
    channel: int

    @property
    def utilization(self) -> int | None:
        return max((item.utilization for item in self.radios if item.utilization is not None), default=None)

    @property
    def weight(self) -> tuple[int, int]:
        """What a change of channel moves: the lightest one is asked first."""
        return len(self.radios), sum(item.stations or 0 for item in self.radios)


def units_of(radios: Iterable[HeardRadio], band: float) -> list[Unit]:
    """The networks of a band, one per channel they use, in the order of their radios."""
    found: dict[tuple[Any, int], Unit] = {}
    for item in radios:
        if item.band == band:
            found.setdefault((item.group, item.channel), Unit([], item.channel)).radios.append(item)
    return list(found.values())


def room_24(channel: int) -> Span:
    """The room of a 2.4 GHz channel at 20 MHz."""
    return possible_spans(2.4, channel, 20)[0]


@dataclass(frozen=True)
class Place:
    """What a network would find on a channel: the other networks of the home, their load, Zigbee and Thread."""

    channel: int
    networks: int
    near: int
    utilization: int | None
    # The networks of others an analysis heard there; None without one.
    neighbours: int | None = None

    def move(self, unit: Unit) -> dict[str, Any]:
        return {"radios": [item.reference() for item in unit.radios], "channel": self.channel, "free": not self.networks,
                **({"utilization": self.utilization} if self.utilization is not None else {}),
                **({"neighbours": self.neighbours} if self.neighbours is not None else {})}


class Plan24:
    """The 2.4 GHz band with every network at 20 MHz, as the advice asks; a proposed change counts for the next one.

    ``analysed`` gives the share of the time each channel was found taken by an analysis,
    neighbours included, and the networks of others heard there; without one the load is the one
    the radios announce.
    """

    def __init__(self, radios: Sequence[HeardRadio], home: Sequence[HomeNetwork], analysed: Mapping[int, tuple[int, int]] | None = None) -> None:
        self.units = units_of(radios, 2.4)
        self.home = home
        self.busy = {channel: item[0] for channel, item in (analysed or {}).items()}
        self.neighbours = {channel: item[1] for channel, item in (analysed or {}).items()}

    def unit(self, radio: HeardRadio) -> Unit:
        return next(unit for unit in self.units if radio in unit.radios)

    def met(self, unit: Unit, channel: int) -> list[Unit]:
        """The other networks a network would share some room with on a channel."""
        return [other for other in self.units if other is not unit and overlap(room_24(channel), room_24(other.channel))]

    def place(self, unit: Unit, channel: int) -> Place:
        met = self.met(unit, channel)
        # Without an analysis, the load of a channel is known by the radios on it; one nobody of the home stands on says nothing.
        loads = [self.busy[channel]] if channel in self.busy else [other.utilization for other in met if other.utilization is not None]
        return Place(channel, len(met), sum(overlap(room_24(channel), item.span) for item in self.home), max(loads, default=None),
                     self.neighbours.get(channel))

    def take(self, unit: Unit) -> Place:
        """The clear channel a network that stands astride two of them should take, and takes from now on."""
        best = min((self.place(unit, channel) for channel in CLEAR_24),
                   key=lambda place: (place.networks, place.near, 50 if place.utilization is None else place.utilization, abs(place.channel - unit.channel)))
        unit.channel = best.channel
        return best

    def better(self, unit: Unit) -> Place | None:
        """A clear channel certainly better than the present one: fewer networks on it, or a load clearly lower."""
        now, own = self.place(unit, unit.channel), self.busy.get(unit.channel, unit.utilization)
        found = [place for channel in CLEAR_24 if channel != unit.channel and (place := self.place(unit, channel)).near <= now.near
                 and (place.networks < now.networks or (place.networks == now.networks and own is not None and place.utilization is not None
                                                        and place.utilization <= own - QUIETER_BY))]
        return min(found, key=lambda place: (place.networks, 50 if place.utilization is None else place.utilization, place.near), default=None)

    def away_from_home(self, unit: Unit) -> Place | None:
        """A clear channel over no Zigbee nor Thread network, that costs the Wi-Fi nothing."""
        now = self.place(unit, unit.channel)
        found = [place for channel in CLEAR_24 if channel != unit.channel and not (place := self.place(unit, channel)).near
                 and place.networks <= now.networks]
        return min(found, key=lambda place: (place.networks, 50 if place.utilization is None else place.utilization), default=None)

    def home_channel(self, moving: Sequence[HomeNetwork]) -> int | None:
        """A channel for Zigbee or Thread out of every Wi-Fi channel of the home, and of the other networks when one is left."""
        rooms = [room_24(unit.channel) for unit in self.units]
        clear = [channel for channel in _HOME_FIRST if not any(overlap(HomeNetwork("", channel).span, room) for room in rooms)]
        taken = {item.channel for item in self.home if item not in moving}
        return next((channel for channel in clear if channel not in taken), next(iter(clear), None))


def _open_blocks(band: float, width: int) -> list[tuple[int, Span]]:
    """The channels of a width that access points offer nearly everywhere, the lowest first.

    What a country, or an access point, leaves out is not known: 5 GHz stops at channel 128 for
    the wide ones and at 140 for the others, 6 GHz at channel 93.
    """
    step = width // 5
    if band == 5:
        starts = [*range(36, 65, step), *range(100, 129 if width >= 80 else 141, step)]
        last = {160: 128, 80: 128, 40: 136, 20: 140}.get(width, 0)
        starts = [channel for channel in starts if channel + step - 4 <= (64 if channel < 100 else last)]
    else:
        starts = [channel for channel in range(1, 94, step) if channel + step - 4 <= 93]
    return [(channel, spans[0]) for channel in starts if (spans := possible_spans(band, channel, width))]


def elsewhere(moving: Sequence[HeardRadio], others: Sequence[HeardRadio], halved: bool,
              taken: Mapping[tuple[float, int], int] | None = None) -> tuple[int, int] | None:
    """A channel of 5 or 6 GHz where no other radio of the home is heard, as wide as now or half as wide: its number and its width.

    ``taken`` gives how busy each channel was found by an analysis, neighbours included: the
    quietest place is then taken, the lowest one otherwise.
    """
    band, width = moving[0].band, max(item.width for item in moving)
    if halved:
        width //= 2
    # Under 80 MHz a half costs more than sharing.
    if halved and width < 80:
        return None
    free = [(channel, width) for channel, span in _open_blocks(band, width)
            if not any(item.band == band and overlap(span, room) for item in others for room in item.spans)]
    # The busiest channel of a wide block is the one its radio waits for. A channel the analysis could
    # not listen to is no quiet one: it stands between the free and the busy ones.
    found = taken or {}
    unknown = 50 if any(where == band for where, _ in found) else 0
    return min(free, key=lambda place: max(found.get((band, place[0] + step), unknown) for step in range(0, width // 5, 4)), default=None)


def moved(radios: Iterable[HeardRadio], channel: int, width: int) -> list[HeardRadio]:
    """These radios on another channel."""
    return [replace(item, channel=channel, width=width, spans=possible_spans(item.band, channel, width)) for item in radios]
