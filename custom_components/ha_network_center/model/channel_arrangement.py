"""One arrangement per band: where each Wi-Fi network of the home would stand best, all of them taken together.

Pure functions on the radios heard, on the channels of Zigbee and Thread and on what the analyses
of the channels found. Every network of a band is placed at once, so that two pieces of advice
never contradict each other: moving one counts for the others.

What an arrangement costs, in points, depends on what the band is for (``wifi_modes``):

- in ``compatibility`` each network has a place of its own, at the width every device knows
  (20 MHz on 2.4 GHz, 80 MHz at most on 5 GHz), and the main one stands on the channels of
  5 GHz every device sees and no radar can stop. Zigbee and Thread stay where they are;
- in ``performance`` a point is one percent of the time a network loses: half of its width is
  half of its speed, and sharing a place costs the traffic of the others there, which is often
  less. A wide channel is offered where there is room, and the main network of 2.4 GHz keeps
  40 MHz as long as the others can leave it the place and its second half is quiet.

In both, the time the *others* take on a channel counts, the traffic of the home follows it
wherever it goes and is never held against a channel, a Zigbee or Thread network covered has a
cost, and so has what each change asks of the administrator: a change is only proposed when it is
worth the trouble, and the present arrangement wins at equal cost.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from typing import TYPE_CHECKING, Any

from .channel_plan import CLEAR_24, HOME_FIRST, LAST_CHANNEL, RADAR, HomeNetwork, Span, Unit, open_blocks, overlap, possible_spans
from .channel_usage import reached_24
from .wifi_modes import COMPATIBILITY

if TYPE_CHECKING:
    from .channel_usage import Channels

# Two networks of the home on the same frequencies take turns, whatever their names; astride each
# other they do not even hear when to wait.
_TOGETHER, _ASTRIDE = 100, 140
# In performance, sharing a place costs the time each one takes from the other, and a little for the turns themselves.
_TURNS = 10
# What changing the channel of a network asks, and what each of its radios and clients adds.
_MOVE, _MOVE_RADIO, _MOVE_CLIENT = 26, 1, 0.1
# Half of a wide channel is half of its top speed. On 2.4 GHz many devices never use 40 MHz: a
# network that is not the main one gives it up more easily there.
_HALF, _HALF_24 = 50, 15
# Where a wider channel does not serve a network, its half is only worth the trouble of the change.
_HALF_MODEST = 20
# The main network of 2.4 GHz keeps 40 MHz while the others take less than this share of the time on its
# second half, and while the networks of the home that share a channel take less than this together.
_QUIET_HALF, _SHARED_WELL = 30, 50
# A width some devices only can use, that the network does not have yet: it takes a quiet place to be worth it.
_WIDER = 25
# Where no other place is left in compatibility, a narrower channel is asked only to leave another network.
_NARROWER = 30
# A Zigbee or Thread network under a Wi-Fi channel: these transmit far more weakly.
_COVERED = 40
# A channel the analysis could not listen to is no quiet one to go to: it stands between the free and the busy
# ones. Where a network already stands, nothing says that it is busy.
_UNHEARD = 30
# The share of the time a network is taken to fill when nothing measured it: what a home network usually does.
_USUAL = 20
# Listening for radars delays each start of an access point; a neighbour less counts between two equal channels.
_RADAR_WAIT, _NEIGHBOUR = 5, 0.5
# In compatibility: some devices only see channels 36 to 48, and the main network has the most to lose elsewhere.
_LESS_SEEN, _MAIN_LESS_SEEN = 25, 75
# Between two networks one of which has to move, the one that stands on none of channels 1, 6 and 11 leaves.
_OFF_GRID = 2
# How many arrangements are tried at most: the best one found then is kept. The present one is the first.
_TRIES = 20_000
# A channel taken less than this share of the time, without a neighbour, has room.
_QUIET = 15
# What the others take less of the time on the new channel of a network for it to be told as a gain.
_QUIETER = 10
# Every device of 5 and 6 GHz knows 80 MHz: under it, a half costs more than sharing.
_COMMON_WIDTH = 80
# The channels of 5 GHz every device sees, wherever it was sold.
_SEEN_BY_ALL = frozenset((36, 40, 44, 48))
# The widest channel each Wi-Fi generation is offered on, beyond what every device knows.
_WIDEST = {5: {"wifi6": 160, "wifi6e": 160, "wifi7": 160}, 6: {"wifi6e": 160, "wifi7": 320}}


@dataclass(frozen=True)
class Stand:
    """A place a network may take: its first channel, its width and the room of that channel."""

    channel: int
    width: int
    spans: tuple[Span, ...]

    def may_touch(self, other: Stand) -> bool:
        """Whether the two share some room on one side or the other, when the side of one of them is not known."""
        return any(overlap(mine, theirs) for mine in self.spans for theirs in other.spans)

    def told(self, band: float) -> dict[str, Any]:
        """The channel and its width, with the first and last channels of the block a wide one of 5 or 6 GHz takes, whichever channel of the block names it."""
        block = _channels(band, self) if band != 2.4 and self.width > 20 and len(self.spans) == 1 else ()
        return {"channel": self.channel, "width": self.width, **({"block": [block[0], block[-1]]} if block else {})}

    def touches(self, other: Stand) -> bool:
        """Whether the two share some frequencies wherever each of them stands."""
        return all(overlap(mine, theirs) for mine in self.spans for theirs in other.spans)


@dataclass
class Arrangement:
    """The networks of a band, where each stands and where it would stand best."""

    band: float
    mode: str
    units: list[Unit]
    now: list[Stand]
    then: list[Stand]
    usage: Channels
    home: Sequence[HomeNetwork] = ()
    # The channel each Zigbee or Thread network that stays under the Wi-Fi could move to, and those no channel was confirmed for.
    home_to: dict[HomeNetwork, int] = field(default_factory=dict)
    home_stuck: list[HomeNetwork] = field(default_factory=list)

    def sent(self, network: HomeNetwork) -> bool:
        """Whether a Zigbee or Thread network is asked to change channel: never while its bridge, or the other network of its radio, does not answer."""
        return network in self.home_to and not any(item.silent for item in self.home if item == network or (item.shared_radio and network.shared_radio))

    @property
    def changes(self) -> list[Unit]:
        """The networks something changes for."""
        return [unit for unit, now, then in zip(self.units, self.now, self.then, strict=True) if (now.channel, now.width) != (then.channel, then.width)]

    def meetings(self, stands: Sequence[Stand]) -> list[tuple[Unit, Unit, bool]]:
        """The networks of the home that share some frequencies, and whether they do so on two different channels.

        The access points of one network on one channel are one network here, which shares it on
        purpose; on two channels that overlap they are in each other's way like any two networks.
        """
        return [(one, two, here.channel != there.channel) for (one, here), (two, there) in combinations(zip(self.units, stands, strict=True), 2) if here.touches(there)]

    @property
    def main(self) -> int:
        """The place of the main network among those of the band."""
        return main_of(self.units)

    def main_astride(self) -> bool:
        """Whether the main network would share some frequencies with another one on another channel."""
        main = self.units[self.main]
        return any(astride and main in (one, two) for one, two, astride in self.meetings(self.then))

    def narrowed(self) -> list[Unit]:
        """The networks asked to give up some of their width."""
        return [unit for unit, now, then in zip(self.units, self.now, self.then, strict=True) if then.width < now.width]

    def kept_wide(self) -> list[Unit]:
        """The networks of 2.4 GHz that stay at 40 MHz."""
        return [unit for unit, now, then in zip(self.units, self.now, self.then, strict=True) if self.band == 2.4 and now.width == then.width == 40]

    def in_reach(self) -> int | None:
        """How many networks of others an analysis heard on the channels a network kept at 40 MHz reaches.

        The standard has it go back to 20 MHz because of a single one (20/40 MHz coexistence): an
        access point that follows it does so by itself. None without such a network or an analysis.
        """
        wide = self.kept_wide()
        counts = [neighbours_in_reach(self.usage, then) for unit, then in zip(self.units, self.then, strict=True) if unit in wide]
        return max((count for count in counts if count is not None), default=None)

    def main_seen(self) -> bool:
        """Whether the main network ends on the channels of 5 GHz every device sees, which no radar can stop."""
        channels = _channels(self.band, self.then[self.main])
        return self.band == 5 and bool(channels) and _SEEN_BY_ALL.issuperset(channels)

    def main_leaves_radar(self) -> bool:
        """Whether the main network leaves a channel a radar can stop for one every device sees."""
        return self.main_seen() and _on_radar(self.band, self.now[self.main])

    def main_leaves_less_seen(self) -> int | None:
        """The channel of 5 GHz the main network leaves for one every device sees, when no radar can stop it but some devices do not see it."""
        now = self.now[self.main]
        return now.channel if self.main_seen() and _less_seen(self.band, now) and not _on_radar(self.band, now) else None

    def main_less_seen(self) -> int | None:
        """The channel the main network ends on when no radar can stop it but some devices do not see it."""
        then = self.then[self.main]
        return then.channel if _less_seen(self.band, then) and not _on_radar(self.band, then) else None

    def main_on_radar(self) -> bool:
        """Whether the main network ends on a channel a radar can stop, which some devices do not see."""
        return _on_radar(self.band, self.then[self.main])

    def places(self) -> list[dict[str, Any]]:
        """Each network, where it stands, where it should when that is elsewhere, what its own change brings (``gains``) and what stays shared (``left``)."""
        found = []
        for index, (unit, now, then) in enumerate(zip(self.units, self.now, self.then, strict=True)):
            place: dict[str, Any] = {"radios": [item.reference() for item in unit.radios], "from": now.told(self.band),
                                     **({"main": True} if unit is self.units[self.main] else {}),
                                     **({"left": left} if (left := self._left(index)) else {})}
            if (now.channel, now.width) != (then.channel, then.width):
                place["to"] = then.told(self.band)
                if gains := self._gains(index):
                    place["gains"] = gains
                heard = [item for step in _channels(self.band, then) if (item := self.usage.get((self.band, step))) is not None]
                if heard:
                    place["neighbours"] = sum(item.networks for item in heard)
                if _on_radar(self.band, then) and (then.channel != now.channel or not _on_radar(self.band, now)):
                    place["radar"] = True
            found.append(place)
        return found

    def _gains(self, index: int) -> dict[str, Any]:
        """What the change of one network brings, told apart from what the others bring.

        ``apart`` are the networks it no longer shares any frequency with, by their place in the
        arrangement, ``both`` saying that the change of the other one is needed too; one the
        other's change alone parts is left out. ``home`` are the Zigbee and Thread networks it
        no longer covers. Both come from the channels and the widths alone. ``quieter`` is
        what the analyses measured: the share of the time the others take, before and after.
        ``seen`` says that some devices do not see the channel it leaves, and that every one sees the new one.
        """
        now, then = self.now[index], self.then[index]
        apart = []
        for other, (theirs, later) in enumerate(zip(self.now, self.then, strict=True)):
            if other == index or not now.touches(theirs) or then.may_touch(later):
                continue
            alone = not then.may_touch(theirs)
            if alone or now.may_touch(later):
                apart.append({"place": other, **({} if alone else {"both": True})})
        home = [item.reference() for item in self.home if _covers([now], item) and not _reaches([then], item)]
        before, after = _measured(self.usage, self.band, now), _measured(self.usage, self.band, then)
        quieter = before is not None and after is not None and before - after >= _QUIETER
        return {**({"apart": apart} if apart else {}), **({"home": home} if home else {}), **({"quieter": [before, after]} if quieter else {}),
                **({"seen": True} if _less_seen(self.band, now) and not _less_seen(self.band, then) else {})}

    def _left(self, index: int) -> dict[str, Any]:
        """What a network goes on sharing for certain once every change is made.

        ``same`` are the networks on its very channel, ``block`` those on other channels of the
        same wide place of 5 or 6 GHz, which hear each other and take turns too, and ``astride`` those of
        2.4 GHz on another channel, which do not. ``home`` are the Zigbee and Thread networks it goes on covering.
        """
        then, kinds = self.then[index], dict[str, list[int]]()
        for other, stand in enumerate(self.then):
            if other != index and then.touches(stand):
                kinds.setdefault("same" if stand.channel == then.channel else "astride" if self.band == 2.4 else "block", []).append(other)
        home = [item.reference() for item in self.home if not self.sent(item) and _covers([then], item)]
        return {**kinds, **({"home": home} if home else {})}

    def wide_busy(self) -> bool:
        """Whether the others take a 40 MHz channel a network gives up for more of the time than its second half is worth."""
        narrowed = self.narrowed()
        # The first half may be a channel nobody listened to: the second one still counts.
        return any(max(others_on(self.usage, self.band, now) or 0, _on_second_half(self.usage, now)) >= _HALF_24 for unit, now in zip(self.units, self.now, strict=True) if unit in narrowed)

    def relieved(self) -> bool:
        """Whether a Zigbee or Thread network the Wi-Fi certainly covers now is no longer once the changes are made."""
        return any(_covers(self.now, item) and (self.sent(item) or not _covers(self.then, item)) for item in self.home)

    def covers(self, network: HomeNetwork) -> bool:
        """Whether the Wi-Fi certainly stays over a Zigbee or Thread network once the changes are made."""
        return _covers(self.then, network)

    def home_places(self) -> list[dict[str, Any]]:
        """Each Zigbee and Thread network, with the channel it should take or what the Wi-Fi leaves it once the changes are made.

        ``state`` reads ``clear`` (out of the Wi-Fi, as now), ``freed`` (out of it from then on) or
        ``under`` (still covered). It is left out while the second half of a wide channel may stand there.
        ``covered`` says that the Wi-Fi certainly stands over it now, ``shared`` that it moves with the
        other network of its radio, ``silent`` that its bridge does not answer: nothing is asked of it then.
        """
        found = []
        for item in self.home:
            told: dict[str, Any] = {**item.reference(), **({"covered": True} if _covers(self.now, item) else {}), **({"silent": True} if item.silent else {})}
            if self.sent(item):
                told["to"] = self.home_to[item]
                if item.shared_radio and sum(other.shared_radio and other in self.home_to for other in self.home) > 1:
                    told["shared"] = True
            elif _covers(self.then, item):
                told = {**told, "state": "under", **self.no_channel(item)}
            elif not _reaches(self.then, item):
                told["state"] = "freed" if _reaches(self.now, item) else "clear"
            found.append(told)
        return found


    def no_channel(self, network: HomeNetwork) -> dict[str, Any]:
        """What is said of a network no channel was confirmed for: that it is better left where it is, and channel 26 when it is worth a look."""
        if network not in self.home_stuck or network.silent:
            return {}
        last = HomeNetwork("", LAST_CHANNEL)
        held = _reaches(self.then, last) or any(item.channel == LAST_CHANNEL for item in self.home)
        # A radio two protocols share follows the one that knows the fewest channels.
        return {"none": True, **({"check": LAST_CHANNEL} if network.may_check_last and not network.shared_radio and not held else {})}


def main_of(units: Sequence[Unit]) -> int:
    """The place of the main network among those of a band: the first of the highest rank."""
    return max(range(len(units)), key=lambda index: (units[index].rank, -index))


def _channels(band: float, stand: Stand) -> list[int]:
    """The channels of 20 MHz a place is made of; on 2.4 GHz the one it is centred on."""
    if band == 2.4:
        return [stand.channel]
    base = 5000 if band == 5 else 5950
    return sorted({channel for low, high in stand.spans for channel in range((low + 10 - base) // 5, (high - 10 - base) // 5 + 1, 4)})


def _second_halves(stand: Stand) -> list[int]:
    """The channels the second half of a 40 MHz channel of 2.4 GHz may be centred on."""
    middle = 2407 + 5 * stand.channel
    return [stand.channel + (4 if high > middle + 10 else -4) for low, high in stand.spans if high - low > 20]


def neighbours_in_reach(usage: Channels, stand: Stand) -> int | None:
    """The networks of others on the channels a 40 MHz place reaches, its own excepted, on the side where they are the fewest."""
    counts = []
    for second in _second_halves(stand):
        heard = [usage[2.4, step] for step in reached_24(stand.channel, second) if step != stand.channel and (2.4, step) in usage]
        if heard:
            counts.append(sum(item.networks for item in heard))
    return min(counts, default=None)


def _on_radar(band: float, stand: Stand) -> bool:
    return band == 5 and any(channel in RADAR for channel in _channels(band, stand))


def _less_seen(band: float, stand: Stand) -> bool:
    """Whether a place of 5 GHz holds a channel some devices do not see: one a radar can stop, or one above them."""
    return band == 5 and not _SEEN_BY_ALL.issuperset(_channels(band, stand))


def _covers(stands: Sequence[Stand], network: HomeNetwork) -> bool:
    """Whether a Wi-Fi network certainly stands over a Zigbee or Thread one, wherever its second half is."""
    return any(all(overlap(span, network.span) for span in stand.spans) for stand in stands)


def _reaches(stands: Sequence[Stand], network: HomeNetwork) -> bool:
    """Whether a Wi-Fi network may stand over a Zigbee or Thread one, on one side or the other."""
    return any(overlap(span, network.span) for stand in stands for span in stand.spans)


def others_on(usage: Channels, band: float, stand: Stand) -> int | None:
    """The share of the time the others take on the busiest channel of a place; None when no analysis listened there.

    The two halves of a 40 MHz channel of 2.4 GHz have to be free together: what the others take
    on the second one adds to the first, on the side where they take the least.
    """
    def taken(channels: Sequence[int]) -> int | None:
        return max((max(0, item.busy - item.own) for step in channels if (item := usage.get((band, step))) is not None), default=None)

    first = taken(_channels(band, stand))
    return first if first is None or band != 2.4 else first + _on_second_half(usage, stand)


def _measured(usage: Channels, band: float, stand: Stand) -> int | None:
    """The share of the time the others take on the busiest channel of a place, as the analyses measured it; None as long as a part of it was not listened to.

    A figure a reader is shown: nothing is added up, and nothing said of a 40 MHz channel whose side is not known.
    """
    if band == 2.4 and len(stand.spans) > 1:
        return None
    heard = [usage.get((band, step)) for step in (*_channels(band, stand), *(_second_halves(stand) if band == 2.4 else ()))]
    return max((max(0, item.busy - item.own) for item in heard if item is not None), default=None) if all(heard) else None


def _on_second_half(usage: Channels, stand: Stand) -> int:
    """The share of the time the others take on the second half of a 40 MHz channel of 2.4 GHz, on the side where they take the least."""
    return min((max((max(0, item.busy - item.own) for step in range(second - 3, second + 4) if (item := usage.get((2.4, step))) is not None), default=0)
                for second in _second_halves(stand)), default=0)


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


type _Alone = Callable[[int, Stand], float]
type _Pair = Callable[[int, Stand, int, Stand], float]


def _separate(units: Sequence[Unit]) -> _Pair:
    """In compatibility, what two networks on the same frequencies cost: enough for each to have its own place whenever one is left."""
    def cost(one: int, here: Stand, two: int, there: Stand) -> float:
        if not here.touches(there):
            return 0
        # A wide channel of 5 or 6 GHz is a fixed block: two of them always hear each other.
        return _ASTRIDE if units[one].radios[0].band == 2.4 and here.channel != there.channel else _TOGETHER
    return cost


def _crowding(found: Arrangement) -> tuple[int, float]:
    """What an arrangement of 2.4 GHz leaves crowded: the networks astride each other, then the share of the time taken on the channels the home fills."""
    own, together = _own_time(found.band, found.units, found.usage), Counter[int]()
    for stand, time in zip(found.then, own, strict=True):
        together[stand.channel] += round(time)
    sharing = Counter(stand.channel for stand in found.then)
    return (sum(astride for *_, astride in found.meetings(found.then)),
            sum(together[channel] for channel, count in sharing.items() if count > 1 and together[channel] >= _SHARED_WELL))


def _own_time(band: float, units: Sequence[Unit], usage: Channels) -> list[float]:
    """The share of the time each network takes: its part of what the home takes on its channel, else at most what its radios say of it."""
    there = Counter(unit.channel for unit in units)
    found = []
    for unit in units:
        measured = usage.get((band, unit.channel))
        told = [item.utilization for item in unit.radios if item.utilization is not None]
        found.append((measured.own if measured is not None else max(told, default=_USUAL)) / there[unit.channel])
    return found


def _taking_turns(band: float, units: Sequence[Unit], usage: Channels) -> _Pair:
    """In performance, what two networks on the same frequencies cost: the time each takes from the other, twice as much with the main one."""
    own, main = _own_time(band, units, usage), main_of(units)

    def cost(one: int, here: Stand, two: int, there: Stand) -> float:
        if not here.touches(there):
            return 0
        # Astride each other they do not hear when to wait: what is lost then is not the traffic alone.
        return _ASTRIDE if band == 2.4 and here.channel != there.channel else max(_TURNS, own[one] + own[two]) * (2 if main in (one, two) else 1)
    return cost


def _halvings(width: int, wider: int) -> list[int]:
    """The widths given up from one to another, half after half: 160 then 80 from 160 to 40."""
    found = []
    while wider > width:
        found.append(wider)
        wider //= 2
    return found


def _place_cost(band: float, mode: str, units: Sequence[Unit], now: Sequence[Stand], start: Sequence[Stand], choices: Sequence[Sequence[Stand]], usage: Channels) -> _Alone:
    """What a place costs by itself: the others there, the change it asks, its speed, and who sees it."""
    analysed, main = any(where == band for where, _ in usage), main_of(units)
    widest = [max(stand.width for stand in stands) for stands in choices]

    def width_cost(index: int, stand: Stand) -> float:
        if mode == COMPATIBILITY:
            return _NARROWER * len(_halvings(stand.width, start[index].width))
        if band == 2.4:
            return _HALF_24 * len(_halvings(stand.width, widest[index]))
        if units[index].modest:
            return _HALF_MODEST * len(_halvings(stand.width, widest[index]))
        # Every device knows 80 MHz; what is wider, and is not there yet, serves some of them only.
        return sum(_WIDER if width > max(_COMMON_WIDTH, now[index].width) else _HALF for width in _halvings(stand.width, widest[index]))

    def seen_cost(index: int, stand: Stand) -> float:
        if mode == COMPATIBILITY:
            return _LESS_SEEN + (_MAIN_LESS_SEEN if index == main else 0) if _less_seen(band, stand) else 0
        # A goal keeps a network off some places it would be sent to: it never asks for a change by itself.
        if stand.channel != now[index].channel and (units[index].every_device and _less_seen(band, stand)
                                                    or "stability" in units[index].goals and _on_radar(band, stand)):
            return _LESS_SEEN + _MAIN_LESS_SEEN
        return _RADAR_WAIT if _on_radar(band, stand) and not _on_radar(band, now[index]) else 0

    def cost(index: int, stand: Stand) -> float:
        others = others_on(usage, band, stand)
        price = float(others) if others is not None else float(_UNHEARD if analysed and stand.channel != start[index].channel else 0)
        price += _NEIGHBOUR * min(10, sum(usage[band, step].networks for step in _channels(band, stand) if (band, step) in usage))
        price += width_cost(index, stand) + seen_cost(index, stand)
        if band == 2.4 and stand.channel not in CLEAR_24:
            price += _OFF_GRID
        if stand.channel != start[index].channel:
            radios, clients = units[index].weight
            price += _MOVE + _MOVE_RADIO * min(5, radios) + _MOVE_CLIENT * min(40, clients)
        return price
    return cost


def _heard(unit: Unit) -> Stand:
    return Stand(unit.channel, unit.width, unit.spans)


def _at(band: float, channel: int, width: int) -> Stand:
    """A channel at a width, wherever its block is."""
    return Stand(channel, width, possible_spans(band, channel, width))


def _places_24(unit: Unit, stand: Stand) -> list[Stand]:
    """Where a network of 2.4 GHz may stand: its place first, then the three channels that do not touch each other.

    One at 40 MHz may keep them on channel 1 or 11, the ends of the band, where the second half has one place only.
    """
    wide = [_at(2.4, channel, 40) for channel in (CLEAR_24[0], CLEAR_24[2]) if channel != unit.channel] if stand.width == 40 else []
    slim = [_at(2.4, channel, 20) for channel in dict.fromkeys((unit.channel, *CLEAR_24))]
    return [stand, *wide, *(place for place in slim if place != stand)]


def _wide_places(band: float, unit: Unit, stand: Stand, wider: int) -> list[Stand]:
    """Where a network of 5 or 6 GHz may stand: its place first, then the others as wide, half as wide, and wider where it is.

    A block that holds the present channel keeps its number: the radio then only changes its width.
    """
    places = [stand]
    for width in (stand.width, stand.width // 2):
        if width < stand.width and (width < _COMMON_WIDTH or len(stand.spans) > 1):
            continue
        kept = _at(band, unit.channel, width)
        if width < stand.width:
            places.append(kept)
        places += [Stand(channel, width, (span,)) for channel, span in open_blocks(band, width) if not any(overlap(span, mine) for mine in kept.spans)]
    width = stand.width * 2
    while width <= wider:
        places.append(_at(band, unit.channel, width))
        width *= 2
    return [place for place in places if place.spans]


def _offered_width(band: float, unit: Unit, main: bool, usage: Channels) -> int:
    """The widest channel a network may be offered where it stands.

    Up to 80 MHz any network may be; beyond, the main one and one meant for speed, as far as every one
    of its radios announces a Wi-Fi generation that has it. One meant to stay up, or to take every
    device, never is. The channels it would add have to be quiet: a place no
    analysis listened to whole is not offered, who stands there is not known. Neither is a width
    that does not fit where the channel stands.
    """
    if unit.modest:
        return unit.width
    mine = set(_channels(band, _heard(unit)))
    known = [_WIDEST.get(int(band), {}).get(item.standard or "", _COMMON_WIDTH) for item in unit.radios]
    width = min(known) if main or "throughput" in unit.goals else _COMMON_WIDTH
    while width > unit.width:
        place = _at(band, unit.channel, width)
        added = [usage.get((band, step)) for step in _channels(band, place) if step not in mine]
        if place.spans and all(high - low == width for low, high in place.spans) and all(item is not None and item.busy < _QUIET for item in added):
            return width
        width //= 2
    return unit.width


def arrange(band: float, mode: str, units: list[Unit], usage: Channels, home: Sequence[HomeNetwork] = ()) -> Arrangement:
    """The best arrangement of a band for what it is for. ``home`` are the Zigbee and Thread networks, on 2.4 GHz only."""
    now, main = [_heard(unit) for unit in units], main_of(units)
    if mode == COMPATIBILITY:
        # The width comes first, and is not weighed: the one every device knows.
        limit = 20 if band == 2.4 else _COMMON_WIDTH if band == 5 else None
        start = [_at(band, unit.channel, limit) if limit and unit.width > limit else stand for unit, stand in zip(units, now, strict=True)]
    else:
        start = now
    if band == 2.4:
        choices = [_places_24(unit, stand) for unit, stand in zip(units, start, strict=True)]
    else:
        choices = [_wide_places(band, unit, stand, _offered_width(band, unit, index == main, usage) if mode != COMPATIBILITY else 0)
                   for index, (unit, stand) in enumerate(zip(units, start, strict=True))]

    def best(offered: Sequence[Sequence[Stand]]) -> Arrangement:
        pair = _separate(units) if mode == COMPATIBILITY else _taking_turns(band, units, usage)
        then = _search(offered, _place_cost(band, mode, units, now, start, offered, usage), pair,
                       lambda stands: _COVERED * sum(_covers(stands, network) for network in home))
        arranged = Arrangement(band, mode, units, now, then, usage, home)
        if mode != COMPATIBILITY:
            _move_home(arranged)
        return arranged

    if band == 2.4 and start[main].width == 40 and not units[main].modest:
        # Performance: the main network keeps its width where it stands, else at an end of the band, where its second half is quiet and nobody astride it.
        quiet = [stand for stand in choices[main] if stand.width == 40 and _on_second_half(usage, stand) < _QUIET_HALF]
        kept = next((item for stand in quiet if not (item := best([*choices[:main], [stand], *choices[main + 1:]])).main_astride()), None)
        found = best([*choices[:main], [stand for stand in choices[main] if stand.width == 20], *choices[main + 1:]])
        # Unless the others then fill a channel, or stand astride each other, while 20 MHz would spare them that; or
        # unless a Zigbee or Thread network then stays under the Wi-Fi with nowhere to go, which 20 MHz would free.
        if kept is not None and _crowding(kept) <= _crowding(found) and len(kept.home_stuck) <= len(found.home_stuck):
            found = kept
    else:
        found = best(choices)
    return found


def _move_home(found: Arrangement) -> None:
    """A channel for each Zigbee or Thread network that stays under the Wi-Fi: out of its reach, held by no other network of the home, and allowed by this one.

    Each network is on a radio of its own and moves alone, even when it shares its channel today;
    those one radio runs move together. Where no such channel is left nothing is proposed: an
    occupied one would only move the trouble. Those whose devices follow a change of channel by
    themselves go first, before those some devices of which may have to be paired again.
    """
    rooms = [span for stand in found.then for span in stand.spans]
    clear = [channel for channel in HOME_FIRST if not any(overlap(HomeNetwork("", channel).span, room) for room in rooms)]
    covered = [item for item in found.home if _covers(found.then, item)]
    together: dict[int, list[HomeNetwork]] = {}
    for item in covered:
        if item.shared_radio:
            together.setdefault(item.channel, []).append(item)
    groups = [*together.values(), *([item] for item in covered if not item.shared_radio)]
    for group in sorted(groups, key=lambda group: (not any(item.follows for item in group), group[0].channel)):
        held = {found.home_to.get(item, item.channel) for item in found.home if item not in group}
        free = next((channel for channel in clear if channel not in held and all(item.may_stand_on(channel) for item in group)), None)
        if free is None:
            found.home_stuck += group
        else:
            found.home_to.update(dict.fromkeys(group, free))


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
