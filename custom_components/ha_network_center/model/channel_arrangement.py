"""One arrangement per band: where each Wi-Fi network of the home would stand best, all of them taken together.

Pure functions on the radios heard, on the channels of Zigbee and Thread and on what the analyses
of the channels found. Every network of a band is placed at once, so that two pieces of advice
never contradict each other: moving one counts for the others.

What an arrangement costs, in points, is what is known of it: networks of the home that share
some frequencies, the time the *others* take on a channel (the traffic of the home follows it
wherever it goes, and is never held against a channel), a Zigbee or Thread network covered, and
what each change asks of the administrator. A change is therefore only proposed when it is worth
the trouble, and the present arrangement wins at equal cost.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from typing import TYPE_CHECKING, Any

from .channel_plan import CLEAR_24, HOME_FIRST, RADAR, HomeNetwork, Span, Unit, open_blocks, overlap, possible_spans, room_24

if TYPE_CHECKING:
    from .channel_usage import Channels

# Two networks of the home on the same frequencies take turns; astride each other they do not even
# hear when to wait. The access points of one network brought together hear each other at least.
_TOGETHER, _ASTRIDE, _SAME_NETWORK = 100, 140, 60
# What changing the channel of a network asks, and what each of its radios and clients adds.
_MOVE, _MOVE_RADIO, _MOVE_CLIENT = 26, 1, 0.1
# Half of a wide channel is half of its top speed: worth it only to leave another network.
_NARROWER = 30
# A Zigbee or Thread network under a Wi-Fi channel: these transmit far more weakly.
_COVERED = 40
# A channel the analysis could not listen to is no quiet one: it stands between the free and the busy ones.
_UNHEARD = 30
# Listening for radars delays each start of an access point; a neighbour less counts between two equal channels.
_RADAR_WAIT, _NEIGHBOUR = 5, 0.5
# Between two networks one of which has to move, the one that stands on none of channels 1, 6 and 11 leaves.
_OFF_GRID = 2
# How many arrangements are tried at most: the best one found then is kept. The present one is the first.
_TRIES = 20_000
# A channel taken less than this share of the time, without a neighbour, has room.
_QUIET = 15
# Under 80 MHz a half costs more than sharing.
_NARROWEST_HALF = 80


@dataclass(frozen=True)
class Stand:
    """A place a network may take: its first channel, its width and the room of that channel."""

    channel: int
    width: int
    spans: tuple[Span, ...]

    def touches(self, other: Stand) -> bool:
        """Whether the two share some frequencies wherever each of them stands."""
        return all(overlap(mine, theirs) for mine in self.spans for theirs in other.spans)


@dataclass
class Arrangement:
    """The networks of a band, where each stands and where it would stand best."""

    band: float
    units: list[Unit]
    now: list[Stand]
    then: list[Stand]
    usage: Channels
    home: Sequence[HomeNetwork] = ()
    # The channel each Zigbee or Thread network that stays under the Wi-Fi could move to.
    home_to: dict[HomeNetwork, int] = field(default_factory=dict)

    @property
    def changes(self) -> list[Unit]:
        """The networks something changes for."""
        return [unit for unit, now, then in zip(self.units, self.now, self.then, strict=True) if (now.channel, now.width) != (then.channel, then.width)]

    def meetings(self, stands: Sequence[Stand]) -> list[tuple[Unit, Unit, bool]]:
        """The networks of the home that share some frequencies, and whether they do so on two different channels."""
        return [(one, two, here.channel != there.channel) for (one, here), (two, there) in combinations(zip(self.units, stands, strict=True), 2)
                if one.group != two.group and here.touches(there)]

    def others(self, stand: Stand) -> int | None:
        """How much of the time others take where a network would stand, once an analysis told it."""
        return others_on(self.usage, self.band, stand)

    def places(self) -> list[dict[str, Any]]:
        """Each network, where it stands, and where it should when that is elsewhere."""
        found = []
        for unit, now, then in zip(self.units, self.now, self.then, strict=True):
            place: dict[str, Any] = {"radios": [item.reference() for item in unit.radios], "from": {"channel": now.channel, "width": now.width}}
            if (now.channel, now.width) != (then.channel, then.width):
                place["to"] = {"channel": then.channel, "width": then.width}
                heard = [item for step in _channels(self.band, then) if (item := self.usage.get((self.band, step))) is not None]
                if heard:
                    place["neighbours"] = sum(item.networks for item in heard)
                if _on_radar(self.band, then) and then.channel != now.channel:
                    place["radar"] = True
            found.append(place)
        return found

    def relieved(self) -> bool:
        """Whether a Zigbee or Thread network the Wi-Fi may cover now is out of it once the changes are made."""
        return any(_reaches(self.now, item) and (item in self.home_to or not _reaches(self.then, item)) for item in self.home)

    def home_places(self) -> list[dict[str, Any]]:
        """Each Zigbee and Thread network, with the channel it should take or what the Wi-Fi leaves it once the changes are made.

        ``state`` reads ``clear`` (out of the Wi-Fi, as now), ``freed`` (out of it from then on) or
        ``under`` (still covered). It is left out while the second half of a wide channel may stand there.
        """
        found = []
        for item in self.home:
            told: dict[str, Any] = {**item.reference()}
            if item in self.home_to:
                told["to"] = self.home_to[item]
            elif _covers(self.then, item):
                told["state"] = "under"
            elif not _reaches(self.then, item):
                told["state"] = "freed" if _reaches(self.now, item) else "clear"
            found.append(told)
        return found


def _channels(band: float, stand: Stand) -> range:
    """The channels of 20 MHz a place is made of; on 2.4 GHz the one it is centred on."""
    return range(stand.channel, stand.channel + 1) if band == 2.4 else _block_of(band, stand)


def _block_of(band: float, stand: Stand) -> range:
    base = 5000 if band == 5 else 5950
    low, high = stand.spans[0]
    return range((low + 10 - base) // 5, (high - 10 - base) // 5 + 1, 4)


def _on_radar(band: float, stand: Stand) -> bool:
    return band == 5 and any(channel in RADAR for channel in _block_of(band, stand))


def _covers(stands: Sequence[Stand], network: HomeNetwork) -> bool:
    """Whether a Wi-Fi network certainly stands over a Zigbee or Thread one, wherever its second half is."""
    return any(all(overlap(span, network.span) for span in stand.spans) for stand in stands)


def _reaches(stands: Sequence[Stand], network: HomeNetwork) -> bool:
    """Whether a Wi-Fi network may stand over a Zigbee or Thread one, on one side or the other."""
    return any(overlap(span, network.span) for stand in stands for span in stand.spans)


def others_on(usage: Channels, band: float, stand: Stand) -> int | None:
    """The share of the time the others take on the busiest channel of a place; None when no analysis listened there."""
    heard = [max(0, item.busy - item.own) for step in _channels(band, stand) if (item := usage.get((band, step))) is not None]
    return max(heard) if heard else None


def _search(choices: Sequence[Sequence[Stand]], alone: Callable[[int, Stand], float], pair: Callable[[int, Stand, int, Stand], float],
            whole: Callable[[Sequence[Stand]], float]) -> list[Stand]:
    """The places that cost the least together. The first option of each network is where it stands: the present wins at equal cost."""
    count = len(choices)
    # Every cost is worked out once: the search then only adds them up.
    single = [[alone(index, stand) for stand in stands] for index, stands in enumerate(choices)]
    between = {(one, two): [[pair(one, here, two, there) for there in choices[two]] for here in choices[one]] for one, two in combinations(range(count), 2)}
    ordered = [sorted(range(len(costs)), key=costs.__getitem__) for costs in single]
    best = [0] * count
    price = sum(costs[0] for costs in single) + sum(table[0][0] for table in between.values()) + whole([stands[0] for stands in choices])
    tries = _TRIES

    def place(chosen: list[int], cost: float) -> None:
        nonlocal best, price, tries
        tries -= 1
        index = len(chosen)
        if index == count:
            if (total := cost + whole([choices[place][taken] for place, taken in enumerate(chosen)])) < price - 1e-6:
                best, price = list(chosen), total
            return
        for option in ordered[index]:
            more = cost + single[index][option] + sum(between[other, index][taken][option] for other, taken in enumerate(chosen))
            # What follows only adds to the cost: an arrangement already dearer is left there.
            if more < price and tries > 0:
                place([*chosen, option], more)

    place([], 0)
    return [stands[taken] for stands, taken in zip(choices, best, strict=True)]


def _pair_cost(units: Sequence[Unit], now: Sequence[Stand]) -> Callable[[int, Stand, int, Stand], float]:
    """What two networks on the same frequencies cost. The access points of one network are only counted once a change would bring them together."""
    def cost(one: int, here: Stand, two: int, there: Stand) -> float:
        if not here.touches(there):
            return 0
        if units[one].group == units[two].group:
            return 0 if now[one].touches(now[two]) else _SAME_NETWORK
        # A wide channel of 5 or 6 GHz is a fixed block: two of them always hear each other.
        return _ASTRIDE if units[one].radios[0].band == 2.4 and here.channel != there.channel else _TOGETHER
    return cost


def _alone_cost(band: float, units: Sequence[Unit], now: Sequence[Stand], usage: Channels) -> Callable[[int, Stand], float]:
    """What a place costs by itself: the others there, the change it asks and its speed."""
    analysed = any(where == band for where, _ in usage)

    def cost(index: int, stand: Stand) -> float:
        unit, stands = units[index], now[index]
        others = others_on(usage, band, stand)
        price = float(others) if others is not None else float(_UNHEARD if analysed else 0)
        price += _NEIGHBOUR * min(10, sum(usage[band, step].networks for step in _channels(band, stand) if (band, step) in usage))
        if stand.width < stands.width:
            price += _NARROWER
        if band == 2.4 and stand.channel not in CLEAR_24:
            price += _OFF_GRID
        if stand.channel != stands.channel:
            radios, clients = unit.weight
            price += _MOVE + _MOVE_RADIO * min(5, radios) + _MOVE_CLIENT * min(40, clients)
            if _on_radar(band, stand) and not _on_radar(band, stands):
                price += _RADAR_WAIT
        return price
    return cost


def _nothing(_stands: Sequence[Stand]) -> float:
    return 0


def _heard(unit: Unit) -> Stand:
    return Stand(unit.channel, unit.width, unit.spans)


def arrange_24(units: list[Unit], narrowed: Sequence[Unit], home: Sequence[HomeNetwork], usage: Channels) -> Arrangement:
    """The 2.4 GHz band. ``narrowed`` are the networks whose 40 MHz channel meets somebody: they are placed at 20 MHz.

    Each network keeps its channel or takes one of the three that do not touch each other. A
    Zigbee or Thread network that stays under the Wi-Fi is told a channel out of its reach.
    """
    now = [_heard(unit) for unit in units]
    slim = [Stand(unit.channel, 20, (room_24(unit.channel),)) if unit in narrowed else stand for unit, stand in zip(units, now, strict=True)]
    choices = [[stand, *(Stand(channel, 20, (room_24(channel),)) for channel in CLEAR_24 if channel != stand.channel)] if stand.width == 20 else [stand] for stand in slim]

    def covered(stands: Sequence[Stand]) -> float:
        return _COVERED * sum(_covers(stands, network) for network in home)

    # The width is settled before: only the channel is weighed here.
    then = _search(choices, _alone_cost(2.4, units, slim, usage), _pair_cost(units, slim), covered)
    found = Arrangement(2.4, units, now, then, usage, home)
    rooms = [span for stand in then for span in stand.spans]
    clear = [channel for channel in HOME_FIRST if not any(overlap(HomeNetwork("", channel).span, room) for room in rooms)]
    for channel in sorted({item.channel for item in home if _covers(then, item)}):
        # The networks that share a channel today move together, away from those that stay.
        moving = [item for item in home if item.channel == channel]
        taken = {found.home_to.get(item, item.channel) for item in home if item not in moving}
        if (free := next((item for item in clear if item not in taken), next(iter(clear), None))) is not None:
            found.home_to.update(dict.fromkeys(moving, free))
    return found


def _wide_places(band: float, unit: Unit, stand: Stand) -> list[Stand]:
    """Where a network of 5 or 6 GHz may stand: its place first, then the others as wide, then half as wide.

    A block that holds the present channel keeps its number: the radio then only gives up its width.
    """
    places = [stand]
    for width in (stand.width, stand.width // 2):
        if width < stand.width and (width < _NARROWEST_HALF or len(stand.spans) > 1):
            continue
        kept = Stand(unit.channel, width, possible_spans(band, unit.channel, width))
        if width < stand.width:
            places.append(kept)
        places += [Stand(channel, width, (span,)) for channel, span in open_blocks(band, width) if not any(overlap(span, mine) for mine in kept.spans)]
    return places


def arrange_wide(band: float, units: list[Unit], usage: Channels) -> Arrangement:
    """The 5 or the 6 GHz band: each network keeps its width where a place is left, else takes half of it."""
    now = [_heard(unit) for unit in units]
    choices = [_wide_places(band, unit, stand) for unit, stand in zip(units, now, strict=True)]
    return Arrangement(band, units, now, _search(choices, _alone_cost(band, units, now, usage), _pair_cost(units, now), _nothing), usage)


def free_rooms(usage: Channels, taken: Mapping[float, Sequence[Span]]) -> list[dict[str, Any]]:
    """The longest stretch of 5 and of 6 GHz where nearly nothing is heard and no radio of the home stands, by blocks of 80 MHz.

    Only the blocks access points offer nearly everywhere are told: a channel that exists on paper
    alone, or that a wide channel of the home already covers, is no room.
    """
    found = []
    for band in (5.0, 6.0):
        stretches: list[list[int]] = []
        for channel, span in open_blocks(band, 80):
            heard = [usage.get((band, step)) for step in range(channel, channel + 13, 4)]
            if any(item is None or item.networks or item.peak >= _QUIET for item in heard) or any(overlap(span, room) for room in taken.get(band, ())):
                continue
            if stretches and channel - stretches[-1][-1] == 16:
                stretches[-1].append(channel)
            else:
                stretches.append([channel])
        if longest := max(stretches, key=len, default=[]):
            found.append({"band_ghz": int(band), "first": longest[0], "last": longest[-1] + 12})
    return found
