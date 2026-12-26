"""What the radios heard and the signals read suggest changing in the Wi-Fi, and what is fine as it is.

Pure functions on the published rows: the channel, the width and the load a Wi-Fi listener hears
for each declared radio, and the signal read for each client. Nothing is measured here, nothing
is asked of the network and nothing is changed on it. An overlap is told only when it is
certain; how much it slows the network is not known, and is never claimed. How busy each channel
is, neighbours included, is known once a listener analysed the channels (``channel_usage``).

The room each radio takes, and the channel that would serve it better, come from ``channel_plan``.
A piece of advice about a channel names the one to take whenever what is heard allows it.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import combinations
from typing import Any

from .channel_plan import (
    CLEAR_24,
    QUIETER_BY,
    RADAR,
    HeardRadio,
    HomeNetwork,
    Plan24,
    elsewhere,
    heard_radios,
    moved,
    overlap,
    room_24,
    units_of,
)
from .channel_usage import Channels, all_narrow, keep_wide, quiet_rooms
from .impact import ImpactMap, Row, names_of_radio
from .thresholds import RADIO_LOADED_PERCENT, SIGNAL_FAIR_DBM

# A radio whose channel is busy at least this share of the time while it serves nobody: the load is not its own.
BUSY_WITHOUT_CLIENT = 50
# How far under the fair level a signal has to be, in dBm, for dropouts to be likely.
FAR_BELOW = 10
# How many pieces of advice an administrator may set aside; the oldest leave first.
MAX_ASIDE = 128


@dataclass
class Advice:
    """One thing to change, or to know: what it is about, and what it rests on."""

    kind: str
    level: str
    radios: list[HeardRadio] = field(default_factory=list)
    others: list[HeardRadio] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)

    def payload(self, aside: frozenset[str]) -> dict[str, Any]:
        # The same advice keeps its token while it tells the same situation: a load that moves changes
        # nothing, nor the channel to take, which follows the loads. Set aside, it would otherwise
        # come back at each analysis that finds another channel a little quieter.
        said = [self.kind, sorted([item.node_id, item.band, item.channel, item.width] for item in self.radios),
                sorted([item.node_id, item.channel] for item in self.others),
                sorted(item["node_id"] for item in self.facts.get("clients", ())), self.facts.get("network"),
                sorted([item["name"], item["channel"]] for item in self.facts.get("home", ()))]
        token = hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]
        return {"token": token, "kind": self.kind, "level": self.level, "aside": token in aside,
                **({"band_ghz": self.radios[0].band} if self.radios else {}),
                **({"radios": [item.reference() for item in self.radios]} if self.radios else {}),
                **({"others": [item.reference() for item in self.others]} if self.others else {}), **self.facts}


def _load(radios: Iterable[HeardRadio]) -> dict[str, Any]:
    """The lowest and the highest share of the time the channel of these radios is busy, when they tell it."""
    told = [item.utilization for item in radios if item.utilization is not None]
    return {"utilization": [min(told), max(told)]} if told else {}


def _wide_24(radios: list[HeardRadio], plan: Plan24, prevented: Sequence[dict[str, Any]] = ()) -> list[Advice]:
    """40 MHz on 2.4 GHz: the room of two channels, over the radios, or the Zigbee and Thread networks, that stand on another one.

    Where the side of the second half is not known, each side may meet a radio of its own: the
    overlap is then certain while the radio it meets is not (``either``). At 20 MHz a channel that
    stands astride two of the clear ones is still to change: the one to take is named.
    ``prevented`` are the radios an analysis found another network in the way of, neighbours
    included: the standard asks 20 MHz of them where they stand now, whoever they meet.
    """
    band = [item for item in radios if item.band == 2.4]
    met: dict[bool, tuple[list[HeardRadio], list[HeardRadio], list[HomeNetwork]]] = {False: ([], [], []), True: ([], [], [])}
    for item in band:
        if item.width != 40:
            continue
        around = [other for other in band if other.channel != item.channel]
        touched = [other for other in around if item.touches(other)]
        near = [network for network in plan.home if overlap(item.certain, network.span) and not overlap(room_24(item.channel), network.span)]
        if either := not touched and not near:
            sides = [[other for other in around if all(overlap(mine, theirs) for theirs in other.spans)] for mine in item.spans]
            touched = [other for other in around if any(other in side for side in sides)] if all(sides) else []
            either = bool(touched)
        if touched or near or item.reference() in prevented:
            met[either][0].append(item)
            met[either][1].extend(other for other in touched if other not in met[either][1])
            met[either][2].extend(network for network in near if network not in met[either][2])
    found = []
    for either, (wide, touched, near) in met.items():
        if wide:
            # The radios that keep to one channel are the ones that suffer; without any, the wide ones meet each other.
            narrow = [other for other in touched if other not in wide]
            astride = [unit for unit in plan.units if unit.channel not in CLEAR_24 and any(item in unit.radios for item in wide)]
            found.append(Advice("wide", "act", wide, narrow or [other for other in touched if other is not wide[0]], {
                **({"either": True} if either else {}), **({"home": [item.reference() for item in near]} if near else {}),
                **({"to": [plan.take(unit).move(unit) for unit in astride]} if astride else {})}))
    return found


def _between_24(radios: list[HeardRadio], plan: Plan24) -> list[Advice]:
    """A 20 MHz radio of 2.4 GHz between two of the clear channels, over a part of its neighbours: the channel each one should take."""
    band = [item for item in radios if item.band == 2.4 and item.width != 40]
    between = [item for item in band if item.channel not in CLEAR_24
               and any(item.channel != other.channel and item.touches(other) for other in band)]
    if not between:
        return []
    touched = [other for other in band if other not in between and any(item.touches(other) for item in between)]
    moving = [unit for unit in plan.units if any(item in unit.radios for item in between)]
    return [Advice("between", "act", between, touched, {"to": [plan.take(unit).move(unit) for unit in moving]})]


def _crowded_24(plan: Plan24) -> list[Advice]:
    """Networks that share a 2.4 GHz channel while a clearly better one exists: the lightest ones to move are told where."""
    found: dict[int, tuple[list[dict[str, Any]], list[HeardRadio], list[HeardRadio]]] = {}
    for unit in sorted(plan.units, key=lambda unit: unit.weight):
        channel, met = unit.channel, plan.met(unit, unit.channel)
        # A network already told where to go is not told again, nor one it only meets there.
        if not met or any(item.radios[0].channel != item.channel for item in (unit, *met)) or (place := plan.better(unit)) is None:
            continue
        moves, moving, staying = found.setdefault(channel, ([], [], []))
        moves.append(place.move(unit))
        moving += unit.radios
        staying += [item for other in met for item in other.radios if item not in staying]
        unit.channel = place.channel
    advice = []
    for channel, (moves, moving, staying) in found.items():
        load = _load([*moving, *staying])
        busy = load.get("utilization", (0, 0))[1] >= BUSY_WITHOUT_CLIENT
        advice.append(Advice("crowded", "act" if busy else "info", moving, staying, {**load, "channel": channel, "to": moves}))
    return advice


def _near_home(plan: Plan24) -> list[Advice]:
    """A Zigbee or Thread network under a Wi-Fi channel at 20 MHz: the Wi-Fi moves when it costs nothing, else the other network."""
    found = []
    for channel in sorted({item.channel for item in plan.home}):
        home = [item for item in plan.home if item.channel == channel]
        over = [unit for unit in plan.units if overlap(room_24(unit.channel), home[0].span)]
        if not over:
            continue
        radios = [item for unit in over for item in unit.radios]
        facts: dict[str, Any] = {**_load(radios), "home": [item.reference() for item in home], "channel": over[0].channel}
        if len(over) == 1 and (place := plan.away_from_home(over[0])) is not None:
            facts["to"] = [place.move(over[0])]
            over[0].channel = place.channel
        elif (free := plan.home_channel(home)) is not None:
            facts["home_channel"] = free
        busy = facts.get("utilization", (0, 0))[1] >= BUSY_WITHOUT_CLIENT
        found.append(Advice("near", "act" if busy else "info", radios, [], facts))
    return found


def _first_channel(band: float, low: int) -> int:
    """The first channel of a room that starts at a frequency."""
    return (low + 10 - (5000 if band == 5 else 5950)) // 5


def _split(left: list[HeardRadio], right: list[HeardRadio]) -> dict[str, Any] | None:
    """How two networks that share a wide channel, and have nowhere else to go, could each have half of it."""
    widest = max([*left, *right], key=lambda item: item.width)
    if widest.width < 40 or len(widest.spans) != 1:
        return None
    low, high = widest.spans[0]
    return {"width": widest.width // 2, "channels": [_first_channel(widest.band, start) for start in (low, (low + high) // 2)]}


def _move(side: Sequence[HeardRadio], others: Sequence[HeardRadio], usage: Channels, halved: bool = False) -> dict[str, Any] | None:
    """Where the radios of one network of 5 or 6 GHz would meet none of the others, when such a place is left."""
    if (place := elsewhere(side, others, halved, {key: item.busy for key, item in usage.items()})) is None:
        return None
    channel, width = place
    # On these channels an access point listens for radars before it starts; the end of a wide one may reach them.
    radar = side[0].band == 5 and channel + width // 5 - 4 in RADAR
    analysed = [usage[side[0].band, channel + step] for step in range(0, width // 5, 4) if (side[0].band, channel + step) in usage]
    return {"radios": [item.reference() for item in side], "channel": channel, "width": width, "free": True, **({"radar": True} if radar else {}),
            **({"utilization": max(item.busy for item in analysed), "neighbours": sum(item.networks for item in analysed)} if analysed else {})}


def _spread(sides: list[list[HeardRadio]], radios: list[HeardRadio], usage: Channels) -> list[dict[str, Any]]:
    """Networks in one place of 5 or 6 GHz, moved one by one where no radio of the home is heard until none meets another.

    The one that meets the most others goes first, then the lightest one. It keeps its width when
    such a place is left, else takes half of it.
    """
    moves: list[dict[str, Any]] = []
    standing, waiting = list(radios), list(sides)
    while True:
        meets = {id(side): sum(any(item.touches(other) for item in side for other in theirs) for theirs in waiting if theirs is not side) for side in waiting}
        order = sorted((side for side in waiting if meets[id(side)]),
                       key=lambda side: (-meets[id(side)], len(side), sum(item.stations or 0 for item in side)))
        found = next(((side, move) for halved in (False, True) for side in order
                      if (move := _move(side, [item for item in standing if item not in side], usage, halved))), None)
        if found is None:
            return moves
        side, move = found
        moves.append(move)
        standing = [item for item in standing if item not in side] + moved(side, move["channel"], move["width"])
        waiting = [item for item in waiting if item is not side]


def _shared(radios: list[HeardRadio], loaded: float, usage: Channels) -> list[Advice]:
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
            # Another place first; without one, two networks share the room they have.
            moves = _spread(sides, radios, usage)
            split = _split(*sides) if not moves and len(sides) == 2 else None
            busy = max((item.utilization or 0 for item in told), default=0) >= loaded
            found.append(Advice("shared", "act" if busy else "info", told, [],
                                {**_load(told), "networks": len(sides), **({"to": moves} if moves else {}), **({"split": split} if split else {})}))
    return found


def _loads(radios: list[HeardRadio], loaded: float, told: list[HeardRadio], usage: Channels, faster: bool) -> list[Advice]:
    """A channel that is nearly always busy, and a radio whose channel is busy though it serves nobody.

    The radios of one network on one channel make one advice. The channel to take is named: on
    2.4 GHz the clear one that is announced as much quieter, else those left to try; on 5 and 6 GHz
    one where no radio of the home is heard. ``faster`` says that the home broadcasts on these
    bands: without a better channel on 2.4 GHz, the devices that can are better there.
    """
    found: list[Advice] = []
    for band in (2.4, 5, 6):
        for unit in units_of(radios, band):
            busy = [item for item in unit.radios if item not in told and item.utilization is not None and item.utilization >= loaded]
            if busy:
                facts: dict[str, Any] = {**_load(busy), "channel": unit.channel}
                if band == 2.4:
                    # The other clear channels as an analysis found them, else as the radios on them tell their load; one nobody stands on says nothing.
                    loads = {channel: usage[2.4, channel].busy if (2.4, channel) in usage else max(values) for channel in CLEAR_24 if channel != unit.channel
                             and (values := [other.utilization for other in radios if other.band == 2.4 and other.channel == channel
                                             and other.utilization is not None] or ([0] if (2.4, channel) in usage else []))}
                    best = min(loads, key=lambda channel: loads[channel], default=None)
                    if best is not None and loads[best] <= max(item.utilization or 0 for item in busy) - QUIETER_BY:
                        facts["quiet"] = {"channel": best, "utilization": loads[best]}
                    elif left := [channel for channel in CLEAR_24 if channel not in loads and channel != unit.channel]:
                        # No load is known there: they are to try, nothing more.
                        facts["channels"] = left
                    elif faster:
                        facts["faster"] = True
                elif move := _move(unit.radios, radios, usage):
                    facts["to"] = [move]
                found.append(Advice("loaded", "act", busy, [], facts))
            found += [Advice("idle", "info", [item], [], {**_load([item]), "channel": item.channel}) for item in unit.radios
                      if item not in busy and item not in told and item.stations == 0 and (item.utilization or 0) >= BUSY_WITHOUT_CLIENT]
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
                findings: Iterable[Mapping[str, Any]] = (), home: Iterable[HomeNetwork] = (), usage: Channels | None = None) -> dict[str, Any]:
    """What to change in the Wi-Fi, the radios it was read from, and what is fine as it is.

    ``findings`` are those about the protection of the networks, told elsewhere: with one of
    them, or without any protection heard, nothing is said of the protection here. ``home`` are
    the Zigbee and Thread networks of the home, which share 2.4 GHz with the Wi-Fi. ``usage`` is
    how busy each channel was found by the analyses of the last day, neighbours included.
    """
    usage = usage or {}
    network = ImpactMap.of(rows, None)
    radios = heard_radios(network)
    loaded = thresholds[RADIO_LOADED_PERCENT]
    # Each change proposed on 2.4 GHz counts for the next one: the order of these is the order of the plan.
    plan = Plan24(radios, sorted(home, key=lambda item: (item.name.casefold(), item.channel)),
                  {channel: (item.busy, item.networks) for (band, channel), item in usage.items() if band == 2.4})
    wide = keep_wide(radios, plan.home, usage)
    changes = [*_wide_24(radios, plan, wide["radios"] if wide and wide["answer"] != "now" else ()), *_between_24(radios, plan), *_crowded_24(plan), *_near_home(plan)]
    shared = _shared(radios, loaded, usage)
    told = [item for advice in (*shared, *changes) if advice.kind == "crowded" or advice.kind == "shared" and advice.level == "act"
            for item in (*advice.radios, *advice.others)]
    faster = any(radio.get("band_ghz") in (5, 6) and radio.get("networks") for row in network.rows.values() for radio in row.get("wifi_radios") or ())
    loads = _loads(radios, loaded, told, usage, faster)
    advice = [*changes, *shared, *_weak(network, thresholds[SIGNAL_FAIR_DBM]), *loads]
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
    wifi = [item for item in radios if item.band == 2.4]
    better = any(item.radios and item.radios[0].band == 2.4 and item.facts.keys() & {"to", "quiet", "channels"} for item in advice)
    return {
        "advice": [item.payload(marked) for item in advice],
        "home": [{**item.reference(), "low": item.span[0], "high": item.span[1]} for item in plan.home],
        "radios": [{**item.reference(), "band_ghz": item.band, "channel": item.channel, "width": item.width,
                    "low": item.certain[0], "high": item.certain[1], "network": numbers[item.group],
                    **({"utilization": item.utilization} if item.utilization is not None else {}),
                    **({"stations": item.stations} if item.stations is not None else {})} for item in radios],
        **({"channels": [{"band_ghz": band, "channel": channel, "busy": item.busy, "own": item.own, "networks": item.networks, "peak": item.peak}
                         for (band, channel), item in usage.items()], "rooms": quiet_rooms(usage)} if usage else {}),
        # Whether 40 MHz can stay, and every network at 20 MHz on the channel advised, the other way.
        **({"wide": wide, "narrow": all_narrow(plan.units)} if wide else {}),
        "fine": {"good": levels.count("good"), "fair": levels.count("fair"),
                 "protected": heard and not list(findings),
                 # Several networks on 2.4 GHz, and no channel that would serve one of them better.
                 "spread": len(plan.units) > 1 and not better,
                 # Zigbee and Thread out of every place the Wi-Fi of the home may take.
                 "clear": [item.reference() for item in plan.home if wifi and not any(overlap(item.span, room) for radio in wifi for room in radio.spans)],
                 "together": [sorted(nodes, key=lambda key: str(network.rows[key].get("name", "")).casefold()) for nodes in meshes]},
    }
