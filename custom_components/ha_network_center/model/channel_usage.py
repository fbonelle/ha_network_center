"""How busy each Wi-Fi channel is, as the analyses of the listeners found it, and what that allows.

An analysis gives, per channel, the share of the time it was taken, the part of it that the home
took, and how many networks that are not declared were heard there. The share is the highest of
what the frames heard took, what the card counted and what a radio of that channel announces:
each of them can only miss a part. Several listeners hear different places: the busiest one
tells a channel. Several analyses are averaged, the busiest one being kept beside.

What a wide channel may do on 2.4 GHz is for the standard to say: a 40 MHz network keeps its
width only while no other network stands on the channels it reaches (20/40 MHz coexistence,
IEEE 802.11-2020 §11.15.3.2); it goes back to 20 MHz otherwise.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .channel_plan import CLEAR_24, HeardRadio, HomeNetwork, Unit, overlap, possible_spans, room_24, units_of

# How far a 40 MHz network of 2.4 GHz reaches on each side of its middle, in channels of 5 MHz (25 MHz).
_REACH_24 = 5
# A channel taken less than this share of the time, without a neighbour, has room.
QUIET = 15


@dataclass(frozen=True)
class Usage:
    """One channel: how much of the time it was taken and by the home, on average, and the networks of others heard there."""

    busy: int
    own: int
    networks: int
    peak: int


type Channels = Mapping[tuple[float, int], Usage]


def combine(passes: Iterable[Iterable[Sequence[Any]]]) -> dict[tuple[float, int], Usage]:
    """The usage of each channel over several analyses, each a list of (band, channel, busy, own, networks)."""
    heard: dict[tuple[float, int], list[Sequence[Any]]] = {}
    for channels in passes:
        # Of the listeners of one analysis, the one that found a channel the busiest tells it.
        busiest: dict[tuple[float, int], Sequence[Any]] = {}
        for item in channels:
            key = (item[0], item[1])
            if key not in busiest or item[2] > busiest[key][2]:
                busiest[key] = item
        for key, item in busiest.items():
            heard.setdefault(key, []).append(item)
    return {key: Usage(round(sum(item[2] for item in items) / len(items)), round(sum(item[3] for item in items) / len(items)),
                       max(item[4] for item in items), max(item[2] for item in items)) for key, items in sorted(heard.items())}


def reached_24(channel: int, second: int) -> range:
    """The channels a 40 MHz network of 2.4 GHz reaches, its own included: no other network may stand on them."""
    middle = (channel + second) // 2
    return range(max(1, middle - _REACH_24), min(13, middle + _REACH_24) + 1)


def keep_wide(radios: Sequence[HeardRadio], home: Sequence[HomeNetwork], usage: Channels) -> dict[str, Any] | None:
    """Whether the main 40 MHz network of 2.4 GHz can keep its width, as it is, once others have moved, or not at all.

    ``answer`` is ``now``, ``moves`` with the channel of each network that has to move (``to``),
    or ``no`` with the networks of others that prevent it (``neighbours``, and the channels they
    stand on, ``on``): these cannot be moved. None without a 40 MHz network, or before an analysis
    that listened to every channel in reach. Channels 12 and 13 are not offered everywhere: a card
    that may not listen there says that nobody around may stand there either.
    """
    units = units_of(radios, 2.4)
    wide = max((unit for unit in units if any(item.width == 40 for item in unit.radios)), key=lambda unit: unit.weight, default=None)
    if wide is None or not any(band == 2.4 for band, _ in usage):
        return None
    others = [unit for unit in units if unit is not wide]
    # At one end of the band the second half has one place only, and leaves the other end to the others.
    places = []
    for channel, second, left in ((CLEAR_24[0], CLEAR_24[0] + 4, CLEAR_24[2]), (CLEAR_24[2], CLEAR_24[2] - 4, CLEAR_24[0])):
        reached = [item for item in reached_24(channel, second) if item != channel]
        on = [item for item in reached if (heard := usage.get((2.4, item))) is not None and heard.networks]
        if not on and any((2.4, item) not in usage for item in reached if item <= CLEAR_24[2]):
            # A channel the analysis could not listen to: nothing says that nobody stands there.
            continue
        places.append((sum(usage[2.4, item].networks for item in on), channel != wide.channel, channel, left, reached, on))
    if not places or (len(places) < 2 and places[0][0]):
        # An end of the band not wholly listened to might be free: nothing is said, rather than no.
        return None
    neighbours, elsewhere, channel, left, reached, on = min(places)
    found: dict[str, Any] = {"radios": [item.reference() for item in wide.radios], "channel": channel}
    if neighbours:
        return {**found, "answer": "no", "neighbours": neighbours, "on": on}
    moving = [unit for unit in others if unit.channel in reached]
    there = [unit for unit in others if unit.channel == left or unit in moving]
    now = not moving and not elsewhere
    rooms = [*possible_spans(2.4, channel, 40), *([room_24(left)] if there and not now else [])]
    under = [item.reference() for item in home if any(overlap(item.span, room) for room in rooms)]
    if now:
        return {**found, "answer": "now", **({"home": under} if under else {})}
    beside = usage.get((2.4, left))
    return {**found, "answer": "moves", "to": [*([_place(wide, channel, 40)] if elsewhere else []), *(_place(unit, left, 20) for unit in moving)],
            "left": left, "shared": len(there), **({"neighbours": beside.networks} if beside and beside.networks else {}), **({"home": under} if under else {})}


def _place(unit: Unit, channel: int, width: int) -> dict[str, Any]:
    return {"radios": [item.reference() for item in unit.radios], "channel": channel, "width": width}


def all_narrow(units: Sequence[Unit]) -> list[dict[str, Any]]:
    """Every network of 2.4 GHz at 20 MHz on the channel the advice gives it, and what each has to change."""
    return [{**_place(unit, unit.channel, 20), "moved": unit.channel != unit.radios[0].channel, "narrower": any(item.width == 40 for item in unit.radios)}
            for unit in units]


def quiet_rooms(usage: Channels) -> list[dict[str, Any]]:
    """The longest stretch of neighbouring channels of 5 and 6 GHz where nearly nothing is heard, 80 MHz wide at least."""
    found = []
    for band in (5, 6):
        stretches: list[list[int]] = []
        for (where, channel), item in sorted(usage.items()):
            if where != band or item.networks or item.peak >= QUIET:
                continue
            if stretches and channel - stretches[-1][-1] == 4:
                stretches[-1].append(channel)
            else:
                stretches.append([channel])
        longest = max(stretches, key=len, default=[])
        if len(longest) >= 4:
            found.append({"band_ghz": band, "first": longest[0], "last": longest[-1]})
    return found
