"""What the radios heard and the signals read suggest changing in the Wi-Fi, and what is fine as it is.

Pure functions on the published rows: the channel, the width and the load a Wi-Fi listener hears
for each declared radio, and the signal read for each client. Nothing is measured here, nothing
is asked of the network and nothing is changed on it. An overlap is told only when it is
certain; how much it slows the network is not known, and is never claimed.

The room a radio takes comes from its channel and its width. On 5 and 6 GHz a wide channel is a
fixed block of its band. On 2.4 GHz a 40 MHz channel adds 20 MHz four channels above or below the
one announced; near an end of the band one side only exists, elsewhere both are possible and only
what the two share is certain. So are the two places a 320 MHz channel may take on 6 GHz.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

from .impact import ImpactMap, Row, names_of_radio
from .thresholds import RADIO_LOADED_PERCENT, SIGNAL_FAIR_DBM

# The three channels of 2.4 GHz that do not touch each other at 20 MHz.
CLEAR_24 = (1, 6, 11)
# A radio whose channel is busy at least this share of the time while it serves nobody: the load is not its own.
BUSY_WITHOUT_CLIENT = 50
# How much quieter another channel has to be, in points, to be worth a change.
QUIETER_BY = 30
# How far under the fair level a signal has to be, in dBm, for dropouts to be likely.
FAR_BELOW = 10
# How many pieces of advice an administrator may set aside; the oldest leave first.
MAX_ASIDE = 128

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


def _overlap(left: Span, right: Span) -> bool:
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
        return self.band == other.band and all(_overlap(mine, theirs) for mine in self.spans for theirs in other.spans)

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


@dataclass
class Advice:
    """One thing to change, or to know: what it is about, and what it rests on."""

    kind: str
    level: str
    radios: list[HeardRadio] = field(default_factory=list)
    others: list[HeardRadio] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)

    def payload(self, aside: frozenset[str]) -> dict[str, Any]:
        # The same advice keeps its token while it says the same thing: a load that moves changes nothing.
        said = [self.kind, sorted([item.node_id, item.band, item.channel, item.width] for item in self.radios),
                sorted([item.node_id, item.channel] for item in self.others),
                sorted(item["node_id"] for item in self.facts.get("clients", ())), self.facts.get("network")]
        token = hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]
        return {"token": token, "kind": self.kind, "level": self.level, "aside": token in aside,
                **({"band_ghz": self.radios[0].band} if self.radios else {}),
                **({"radios": [item.reference() for item in self.radios]} if self.radios else {}),
                **({"others": [item.reference() for item in self.others]} if self.others else {}), **self.facts}


def _load(radios: Iterable[HeardRadio]) -> dict[str, Any]:
    """The lowest and the highest share of the time the channel of these radios is busy, when they tell it."""
    told = [item.utilization for item in radios if item.utilization is not None]
    return {"utilization": [min(told), max(told)]} if told else {}


def _wide_24(radios: list[HeardRadio]) -> list[Advice]:
    """40 MHz on 2.4 GHz: the room of two channels, over the radios that stand on another one.

    Where the side of the second half is not known, each side may meet a radio of its own: the
    overlap is then certain while the radio it meets is not (``either``).
    """
    band = [item for item in radios if item.band == 2.4]
    met: dict[bool, tuple[list[HeardRadio], list[HeardRadio]]] = {False: ([], []), True: ([], [])}
    for item in band:
        if item.width != 40:
            continue
        around = [other for other in band if other.channel != item.channel]
        touched = [other for other in around if item.touches(other)]
        if either := not touched:
            sides = [[other for other in around if all(_overlap(mine, theirs) for theirs in other.spans)] for mine in item.spans]
            touched = [other for other in around if any(other in side for side in sides)] if all(sides) else []
        if touched:
            met[either][0].append(item)
            met[either][1].extend(other for other in touched if other not in met[either][1])
    found = []
    for either, (wide, touched) in met.items():
        if wide:
            # The radios that keep to one channel are the ones that suffer; without any, the wide ones meet each other.
            narrow = [other for other in touched if other not in wide]
            found.append(Advice("wide", "act", wide, narrow or [other for other in touched if other is not wide[0]],
                                {"either": True} if either else {}))
    return found


def _between_24(radios: list[HeardRadio]) -> list[Advice]:
    """A 20 MHz radio of 2.4 GHz between two of the clear channels, over a part of its neighbours."""
    band = [item for item in radios if item.band == 2.4 and item.width != 40]
    between = [item for item in band if item.channel not in CLEAR_24
               and any(item.channel != other.channel and item.touches(other) for other in band)]
    if not between:
        return []
    touched = [other for other in band if other not in between and any(item.touches(other) for item in between)]
    return [Advice("between", "act", between, touched, {"channels": list(CLEAR_24)})]


def _first_channel(band: float, low: int) -> int:
    """The first channel of a room that starts at a frequency."""
    return (low + 10 - (5000 if band == 5 else 5950)) // 5


def _split(left: list[HeardRadio], right: list[HeardRadio]) -> dict[str, Any] | None:
    """How two networks that share a wide channel could each have half of it.

    Both take half the width, one per half; the one that already fits in a half stays as it is.
    """
    widest = max([*left, *right], key=lambda item: item.width)
    if widest.width < 40 or len(widest.spans) != 1:
        return None
    low, high = widest.spans[0]
    middle, width = (low + high) // 2, widest.width // 2
    halves = [(low, middle), (middle, high)]

    def half_of(group: list[HeardRadio]) -> Span | None:
        return next((half for half in halves if all(len(item.spans) == 1 and half[0] <= item.spans[0][0] and item.spans[0][1] <= half[1]
                                                    for item in group)), None)

    for staying, moving in ((left, right), (right, left)):
        if (kept := half_of(staying)) and not half_of(moving):
            free = next(half for half in halves if half != kept)
            return {"width": width, "channels": [_first_channel(widest.band, free[0])],
                    "moving": [item.reference() for item in moving]}
    return {"width": width, "channels": [_first_channel(widest.band, half[0]) for half in halves]}


def _shared(radios: list[HeardRadio], loaded: float) -> list[Advice]:
    """Two networks in the same room of 5 or 6 GHz: they take turns, which shows only when it is busy."""
    found: list[Advice] = []
    for band in (5, 6):
        groups: dict[tuple[str | None, tuple[str, ...]], list[HeardRadio]] = {}
        for item in radios:
            if item.band == band:
                groups.setdefault(item.group, []).append(item)
        # The radios of each network that meet those of another one, network by network.
        meeting: dict[frozenset[Any], list[HeardRadio]] = {}
        for (one, first), (two, second) in combinations(groups.items(), 2):
            both = [item for item in first if any(item.touches(other) for other in second)]
            both += [item for item in second if any(item.touches(other) for other in first)]
            if both:
                meeting[frozenset((one, two))] = both
        while meeting:
            names, met = meeting.popitem()
            # Networks that meet a common one are told together.
            while (others := next((item for item in meeting if item & names), None)) is not None:
                names, met = names | others, [*met, *(item for item in meeting.pop(others) if item not in met)]
            told = [item for item in radios if item in met]
            sides = [[item for item in told if item.group == name] for name in dict.fromkeys(item.group for item in told)]
            split = _split(*sides) if len(sides) == 2 else None
            busy = max((item.utilization or 0 for item in told), default=0) >= loaded
            found.append(Advice("shared", "act" if busy else "info", told, [],
                                {**_load(told), "networks": len(sides), **({"split": split} if split else {})}))
    return found


def _loads(radios: list[HeardRadio], loaded: float, told: list[HeardRadio]) -> list[Advice]:
    """A channel that is nearly always busy, and a radio whose channel is busy though it serves nobody."""
    found: list[Advice] = []
    for item in radios:
        if item.utilization is None or item in told:
            continue
        if item.utilization >= loaded:
            quiet = None
            if item.band == 2.4:
                # The other clear channels as the radios on them tell their load; one nobody stands on says nothing.
                loads = {channel: max(values) for channel in CLEAR_24 if channel != item.channel
                         and (values := [other.utilization for other in radios if other.band == 2.4 and other.channel == channel
                                         and other.utilization is not None])}
                best = min(loads, key=lambda channel: loads[channel], default=None)
                if best is not None and loads[best] <= item.utilization - QUIETER_BY:
                    quiet = {"channel": best, "utilization": loads[best]}
            found.append(Advice("loaded", "act", [item], [], {**_load([item]), "channel": item.channel, **({"quiet": quiet} if quiet else {})}))
        elif item.stations == 0 and item.utilization >= BUSY_WITHOUT_CLIENT:
            found.append(Advice("idle", "info", [item], [], {**_load([item]), "channel": item.channel}))
    return found


def _weak(network: ImpactMap, fair: float) -> list[Advice]:
    """The clients whose signal is weak now, with the 2.4 GHz network they could be put on when it has a name of its own."""
    sides: dict[str | None, list[dict[str, Any]]] = {}
    for key, row in network.rows.items():
        link = row.get("link_quality") or {}
        if link.get("signal_level") != "weak" or link.get("signal_stale") or row.get("effective_status") != "online":
            continue
        band, parent = row.get("wifi_band_ghz"), network.places[key].parent
        name = None
        if band in (5, 6) and parent is not None:
            names: dict[bool, set[str]] = {True: set(), False: set()}
            for radio in network.rows[parent].get("wifi_radios") or ():
                kept = {"networks": [item for item in radio.get("networks") or () if item.get("purpose") != "guest"]}
                names[radio.get("band_ghz") == 2.4].update(names_of_radio(kept))
            # Under a name both bands broadcast, the device chooses the band by itself.
            name = next(iter(sorted(names[True] - names[False])), None)
        sides.setdefault(name, []).append({"node_id": key, "signal_dbm": link["signal_dbm"], **({"band_ghz": band} if band else {})})
    return [Advice("weak", "act" if any(item["signal_dbm"] <= fair - FAR_BELOW for item in clients) else "info", facts={"clients": sorted(clients, key=lambda item: item["signal_dbm"]), **({"network": name} if name else {})})
            for name, clients in sorted(sides.items(), key=lambda item: item[0] or "")]


def wifi_advice(rows: Iterable[Row], thresholds: Mapping[str, float], aside: Iterable[str] = (),
                findings: Iterable[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """What to change in the Wi-Fi, the radios it was read from, and what is fine as it is.

    ``findings`` are those about the protection of the networks, told elsewhere: with one of
    them, or without any protection heard, nothing is said of the protection here.
    """
    network = ImpactMap.of(rows, None)
    radios = heard_radios(network)
    loaded = thresholds[RADIO_LOADED_PERCENT]
    shared = _shared(radios, loaded)
    advice = [*_wide_24(radios), *_between_24(radios), *shared, *_weak(network, thresholds[SIGNAL_FAIR_DBM]),
              *_loads(radios, loaded, [item for told in shared if told.level == "act" for item in told.radios])]
    advice.sort(key=lambda item: item.level != "act")
    marked = frozenset(aside)
    levels = [link["signal_level"] for row in network.rows.values()
              if (link := row.get("link_quality") or {}).get("signal_level") and not link.get("signal_stale") and row.get("effective_status") == "online"]
    # The radios of one network on one channel: a mesh keeps them together so that its links hold.
    together: dict[tuple[Any, float, int], set[str]] = {}
    for item in radios:
        together.setdefault((item.group, item.band, item.channel), set()).add(item.node_id)
    gathered = dict.fromkeys(frozenset(nodes) for nodes in together.values() if len(nodes) > 1)
    meshes = [nodes for nodes in gathered if not any(nodes < other for other in gathered)]
    heard = any(item.get("security") for row in network.rows.values() for item in row.get("heard_radios") or ())
    # The network each radio belongs to, numbered: the drawing gathers the radios of one network on one channel.
    numbers = {name: place for place, name in enumerate(dict.fromkeys(item.group for item in radios))}
    return {
        "advice": [item.payload(marked) for item in advice],
        "radios": [{**item.reference(), "band_ghz": item.band, "channel": item.channel, "width": item.width,
                    "low": item.certain[0], "high": item.certain[1], "network": numbers[item.group],
                    **({"utilization": item.utilization} if item.utilization is not None else {}),
                    **({"stations": item.stations} if item.stations is not None else {})} for item in radios],
        "fine": {"good": levels.count("good"), "fair": levels.count("fair"),
                 "protected": heard and not list(findings),
                 "together": [sorted(nodes, key=lambda key: str(network.rows[key].get("name", "")).casefold()) for nodes in meshes]},
    }
