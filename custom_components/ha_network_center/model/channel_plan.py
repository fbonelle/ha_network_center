"""The room each radio takes on its band.

Pure functions on what the Wi-Fi listeners hear of the declared radios and on the channels of the
other radios of the home. The room a radio takes comes from its channel and its width. On 5 and
6 GHz a wide channel is a fixed block of its band. On 2.4 GHz a 40 MHz channel adds 20 MHz four
channels above or below the one announced; near an end of the band one side only exists, elsewhere
both are possible and only what the two share is certain. So are the two places a 320 MHz channel
may take on 6 GHz.

The radios of one network on one channel are taken together: they share it on purpose. Which
channel would serve them better is worked out in ``channel_arrangement``.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .impact import ImpactMap, names_of_radio
from .network_uses import NetworkUses

# The three channels of 2.4 GHz that do not touch each other at 20 MHz.
CLEAR_24 = (1, 6, 11)
# The channels of Zigbee and Thread on 2.4 GHz, and those tried first for a network to move: they
# stand between or beyond the three clear channels of Wi-Fi. Many devices do not know channel 26, or
# use it at a lower power: no network is ever sent there.
HOME_CHANNELS = range(11, 27)
LAST_CHANNEL = 26
HOME_FIRST = (25, 20, 15, *(channel for channel in range(24, 10, -1) if channel not in (20, 15)))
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
    # The router and the networks it belongs to: the radios of a mesh share them, and a channel, on purpose.
    group: tuple[str | None, tuple[tuple[str, str | None], ...]]
    # What its networks are for, None for one nobody says it of, the goals they were given, and the Wi-Fi generation it announces.
    purposes: frozenset[str | None] = frozenset()
    goals: frozenset[str] = frozenset()
    standard: str | None = None

    @property
    def names(self) -> set[str]:
        """The names it broadcasts."""
        return {name for name, _ in self.group[1]}

    @property
    def certain(self) -> Span:
        """The room the radio takes in every case."""
        return max(low for low, _ in self.spans), min(high for _, high in self.spans)

    def touches(self, other: HeardRadio) -> bool:
        """Whether the two share some room wherever each of them stands."""
        return self.band == other.band and all(overlap(mine, theirs) for mine in self.spans for theirs in other.spans)

    def reference(self) -> dict[str, Any]:
        return {"node_id": self.node_id, **({"index": self.index} if self.index else {})}


def heard_radios(network: ImpactMap, uses: NetworkUses, loads: Mapping[str, int] | None = None) -> list[HeardRadio]:
    """The declared radios with a channel heard now, in the order of the rows then of their declaration.

    ``loads`` gives, by BSSID, how busy its channel was on average lately, in the place of the last reading.
    """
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
            names = sorted(set(names_of_radio(radio)))
            mine = uses.on(key, names)
            # One name that is another network on this access point is not shared with the others.
            apart = {item.name for item in mine if item.own}
            busy = [(loads or {}).get(item["bssid"], item["utilization"]) for item in heard if item.get("utilization") is not None]
            counts = [item["stations"] for item in heard if item.get("stations") is not None]
            found.append(HeardRadio(key, band, told["channel"], width, spans, places[band] if several else None,
                                    max(busy) if busy else None, sum(counts) if counts else None,
                                    (network.owner(key), tuple((name, key if name in apart else None) for name in names) or ((key, key),)),
                                    frozenset(item.use and item.use[0] for item in mine), frozenset(item.goal for item in mine if item.goal),
                                    next((item["standard"] for item in heard if item.get("standard")), None)))
    return found


@dataclass(frozen=True)
class HomeNetwork:
    """A Zigbee or Thread network of the home: a narrow channel of 2.4 GHz, far weaker than Wi-Fi."""

    name: str
    channel: int
    # Its devices follow a change of channel by themselves; else some may have to be paired again.
    follows: bool = False
    # Its radio runs the other protocol too: the networks it runs are on one channel and change it together.
    shared_radio: bool = False
    # The channels the network itself allows; None when nothing says it.
    allowed: frozenset[int] | None = None
    # Its bridge does not answer now: its channel is the last one known, and nobody is asked to change it. The same network all the same.
    silent: bool = field(default=False, compare=False)

    def may_stand_on(self, channel: int) -> bool:
        """Whether nothing known of the network is against a channel."""
        return self.allowed is None or channel in self.allowed

    @property
    def may_check_last(self) -> bool:
        """Whether channel 26 is worth a look once no other is left: a network that says it allows it, and whose devices follow. Nothing says so of Zigbee."""
        return self.follows and self.allowed is not None and LAST_CHANNEL in self.allowed

    @property
    def span(self) -> Span:
        middle = 2405 + 5 * (self.channel - 11)
        return middle - 1, middle + 1

    def reference(self) -> dict[str, Any]:
        return {"name": self.name, "channel": self.channel}


@dataclass
class Unit:
    """The radios of one network on one channel."""

    radios: list[HeardRadio]
    channel: int

    @property
    def group(self) -> tuple[str | None, tuple[tuple[str, str | None], ...]]:
        return self.radios[0].group

    @property
    def width(self) -> int:
        """The widest channel of these radios: the one a change is asked of."""
        return max(item.width for item in self.radios)

    @property
    def spans(self) -> tuple[Span, ...]:
        """The room of the widest of these radios."""
        return max(self.radios, key=lambda item: item.width).spans

    @property
    def weight(self) -> tuple[int, int]:
        """What a change of channel moves: the lightest one is asked first."""
        return len(self.radios), sum(item.stations or 0 for item in self.radios)

    @property
    def purposes(self) -> frozenset[str | None]:
        """What its networks are for, None for one nobody says it of."""
        return frozenset().union(*(item.purposes for item in self.radios))

    @property
    def goals(self) -> frozenset[str]:
        """The goals its networks were given."""
        return frozenset().union(*(item.goals for item in self.radios))

    @property
    def for_objects(self) -> bool:
        """Whether it serves connected devices alone, and was not said to be meant for speed: most of them use 20 MHz and nothing else on 2.4 GHz."""
        return self.purposes == {"iot"} and "throughput" not in self.goals

    @property
    def every_device(self) -> bool:
        """Whether it has to be seen by devices of every kind: said so, or for connected devices, many of which only see the channels sold everywhere."""
        return "compatibility" in self.goals or self.for_objects

    @property
    def modest(self) -> bool:
        """Whether a wider channel does not serve it: one of its networks is meant to stay up or to take every device, or it only has connected devices."""
        return bool(self.goals & {"stability", "compatibility"}) or self.for_objects

    @property
    def rank(self) -> tuple[int, int]:
        """What makes a network the main one of its band: declared so, else one nobody says the use of, a secondary or custom one, then those for objects or guests; then the most radios.

        Never the clients of the moment, which would make another network the main one from one
        minute to the next, nor a name: between two equal networks the first one of the tree is taken.
        """
        purposes = self.purposes or {None}
        place = 3 if "main" in purposes else 2 if None in purposes else 1 if purposes & {"secondary", "custom"} else 0
        return place, len(self.radios)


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


def open_blocks(band: float, width: int) -> list[tuple[int, Span]]:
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
