"""How busy each Wi-Fi channel is, as the analyses of the listeners found it.

An analysis gives, per channel, the share of the time it was taken, the part of it that the home
took, and how many networks that are not declared were heard there. The share is the highest of
what the frames heard took, what the card counted and what a radio of that channel announces:
each of them can only miss a part. Several listeners hear different places: the busiest one
tells a channel. Several analyses are averaged, the busiest one being kept beside.

The standard lets a 40 MHz network of 2.4 GHz keep its width only while no other network stands
on the channels it reaches (20/40 MHz coexistence, IEEE 802.11-2020 §11.15.3.2): an access point
that follows it goes back to 20 MHz by itself otherwise.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

# How far a 40 MHz network of 2.4 GHz reaches on each side of its middle, in channels of 5 MHz (25 MHz).
_REACH_24 = 5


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
