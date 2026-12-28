"""What the radios heard and the signals read suggest changing in the Wi-Fi, and what is fine as it is.

Pure functions on the published rows: the channel, the width and the load a Wi-Fi listener hears
for each declared radio, and the signal read for each client. Nothing is measured here, nothing
is asked of the network and nothing is changed on it. An overlap is told only when it is
certain; how much it slows the network is not known, and is never claimed. How busy each channel
is, neighbours included, is known once a listener analysed the channels (``channel_usage``).

The room each radio takes comes from ``channel_plan`` and where each network would stand best from
``channel_arrangement``: one arrangement per band, told as one piece of advice that names every
network, the Zigbee and Thread ones included.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .channel_arrangement import Arrangement, arrange_24, arrange_wide, free_rooms
from .channel_plan import HeardRadio, HomeNetwork, Unit, heard_radios, overlap, room_24, units_of
from .channel_usage import Channels, keep_wide
from .impact import ImpactMap, Row, names_of_radio
from .thresholds import RADIO_LOADED_PERCENT, SIGNAL_FAIR_DBM

# A radio whose channel is busy at least this share of the time while it serves nobody: the load is not its own.
BUSY_WITHOUT_CLIENT = 50
# How far under the fair level a signal has to be, in dBm, for dropouts to be likely.
FAR_BELOW = 10
# How many pieces of advice an administrator may set aside; the oldest leave first.
MAX_ASIDE = 128

# Two networks of the home that share some frequencies, and whether they do so on two different channels.
Meeting = tuple[Unit, Unit, bool]


@dataclass
class Advice:
    """One thing to change, or to know: what it is about, and what it rests on."""

    kind: str
    level: str
    radios: list[HeardRadio] = field(default_factory=list)
    facts: dict[str, Any] = field(default_factory=dict)
    # The situation an arrangement answers, where every network of the band counts.
    about: list[Any] = field(default_factory=list)

    def payload(self, aside: frozenset[str]) -> dict[str, Any]:
        # The same advice keeps its token while it tells the same situation: a load that moves changes
        # nothing, nor the channel to take, which follows the loads. Set aside, it would otherwise
        # come back at each analysis that finds another channel a little quieter.
        said = [self.kind, sorted(self.about) or sorted([item.node_id, item.band, item.channel, item.width] for item in self.radios),
                self.facts.get("band_ghz"), sorted(item["node_id"] for item in self.facts.get("clients", ())), self.facts.get("network"),
                sorted([item["name"], item["channel"]] for item in self.facts.get("home", ()))]
        token = hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]
        return {"token": token, "kind": self.kind, "level": self.level, "aside": token in aside,
                **({"band_ghz": self.radios[0].band} if self.radios else {}),
                **({"radios": [item.reference() for item in self.radios]} if self.radios else {}), **self.facts}


def _load(radios: Iterable[HeardRadio]) -> dict[str, Any]:
    """The lowest and the highest share of the time the channel of these radios is busy, when they tell it."""
    told = [item.utilization for item in radios if item.utilization is not None]
    return {"utilization": [min(told), max(told)]} if told else {}


def _narrowed(radios: list[HeardRadio], units: list[Unit], home: Sequence[HomeNetwork], prevented: Sequence[dict[str, Any]]) -> list[Unit]:
    """The 40 MHz networks of 2.4 GHz that stand over another radio, or over a Zigbee or Thread network 20 MHz would leave free.

    Where the side of the second half is not known, each side may meet a radio of its own: the
    overlap is then certain while the radio it meets is not. ``prevented`` are the radios an
    analysis found another network in the way of, neighbours included: the standard asks 20 MHz
    of them where they stand now, whoever they meet.
    """
    band = [item for item in radios if item.band == 2.4]

    def meets(item: HeardRadio) -> bool:
        around = [other for other in band if other.channel != item.channel]
        return (any(item.touches(other) for other in around)
                or any(overlap(item.certain, network.span) and not overlap(room_24(item.channel), network.span) for network in home)
                or all(any(overlap(mine, theirs) for other in around for theirs in other.spans) for mine in item.spans)
                or item.reference() in prevented)

    return [unit for unit in units if any(item.width == 40 and meets(item) for item in unit.radios)]


def _radios_of(units: Iterable[Unit]) -> list[HeardRadio]:
    """Every radio of these networks, in their order."""
    return [item for unit in units for item in unit.radios]


def _why(found: Arrangement, before: Sequence[Meeting], solved: Sequence[Meeting], narrowed: Sequence[Unit]) -> str:
    """What makes an arrangement worth telling, the first reason that holds.

    ``wide`` for a 40 MHz channel in the way, ``shared`` for networks in one place of 5 or 6 GHz,
    ``overlap`` for channels astride each other, ``crowded`` for networks on one channel, ``near``
    for a Zigbee or Thread network the changes take out of the Wi-Fi, else ``load``: the others
    keep a channel busy.
    """
    if narrowed:
        return "wide"
    if found.band != 2.4 and before:
        return "shared"
    if any(astride for *_, astride in solved):
        return "overlap"
    if solved:
        return "crowded"
    return "near" if found.relieved() else "load"


def _to_do(found: Arrangement, why: str, busy: float, loaded: float) -> bool:
    """Whether an arrangement is to do, and not only to know.

    A wide channel in the way and channels astride each other always are. Any other change is
    once a channel concerned is busy enough: half of the time on 2.4 GHz, the loaded threshold
    on 5 and 6 GHz.
    """
    if why in ("wide", "overlap"):
        return True
    return bool(found.changes or found.home_to) and busy >= (loaded if found.band != 2.4 else BUSY_WITHOUT_CLIENT)


def _beyond_places(found: Arrangement, before: Sequence[Meeting], after: Sequence[Meeting]) -> dict[str, Any]:
    """What an arrangement tells beyond its places: Zigbee and Thread, the width some go down to, and networks parted at last."""
    told: dict[str, Any] = {}
    if home := found.home_places():
        told["home"] = home
    narrower = [then.width for now, then in zip(found.now, found.then, strict=True) if then.width < now.width]
    if narrower:
        told["width"] = narrower[0]
    if before and not after:
        told["apart"] = True
    return told


def _plan(found: Arrangement, loaded: float, narrowed: Sequence[Unit] = ()) -> Advice | None:
    """The one piece of advice about the channels of a band: every network, where it stands and where it would stand best.

    ``why`` says what makes it worth it, and ``apart`` that no two networks share a place any more. Networks of 5 or 6 GHz that share a place nothing can
    part are told as well, without a change; elsewhere an arrangement that changes nothing is none.
    """
    changing, before, after = found.changes, found.meetings(found.now), found.meetings(found.then)
    if not changing and not found.home_to and not (before and found.band != 2.4):
        return None
    why = _why(found, before, [meeting for meeting in before if meeting not in after], narrowed)
    everyone, radios = _radios_of(found.units), _radios_of(changing)
    meeting = _radios_of(unit for unit in found.units if any(unit in pair[:2] for pair in before))
    load = _load(meeting or radios or everyone)
    act = _to_do(found, why, load.get("utilization", (0, 0))[1], loaded)
    # Without a change, the advice is about the networks that share a place.
    return Advice("plan", "act" if act else "info", radios or meeting or everyone,
                  facts={**load, "band_ghz": found.band, "why": why, "places": found.places(), **_beyond_places(found, before, after)},
                  about=[[unit.channel, unit.width, sorted(item.node_id for item in unit.radios)] for unit in found.units])


def _loads(radios: list[HeardRadio], loaded: float, changing: Sequence[HeardRadio], usage: Channels, faster: bool) -> list[Advice]:
    """A channel that is nearly always busy although its band is arranged at best, and a radio whose channel is busy though it serves nobody.

    The radios of one network on one channel make one advice. ``own`` says that the traffic is
    mostly that of the home: another channel would carry it too. ``faster`` says that the home
    broadcasts on 5 or 6 GHz: the devices of 2.4 GHz that can are better there. Without an
    analysis, whose traffic it is stays unknown, and is said to be (``unknown``).
    """
    found: list[Advice] = []
    for band in (2.4, 5, 6):
        for unit in units_of(radios, band):
            staying = [item for item in unit.radios if item not in changing]
            busy = [item for item in staying if item.utilization is not None and item.utilization >= loaded]
            if busy:
                measured = usage.get((band, unit.channel))
                faster_here = faster and band == 2.4
                found.append(Advice("loaded", "act" if faster_here else "info", busy, facts={
                    **_load(busy), "channel": unit.channel, **({"faster": True} if faster_here else {}),
                    **({"unknown": True} if measured is None else {"own": True} if measured.own * 2 >= measured.busy else {})}))
            found += [Advice("idle", "info", [item], facts={**_load([item]), "channel": item.channel}) for item in staying
                      if item not in busy and item.stations == 0 and (item.utilization or 0) >= BUSY_WITHOUT_CLIENT]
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


def _wide_networks(radios: list[HeardRadio], slow: list[Unit], beside: Sequence[HomeNetwork], usage: Channels) -> tuple[dict[str, Any] | None, list[Unit]]:
    """Whether 40 MHz can stay on 2.4 GHz, and the networks the arrangement of that band places at 20 MHz.

    The answer is left out when the standard would let a wide network stay while the arrangement
    narrows it all the same, for a Zigbee or Thread network it covers or another wide one it
    meets: the arrangement then says so, and the two never contradict each other.
    """
    wide = keep_wide(radios, beside, usage)
    narrowed = _narrowed(radios, slow, beside, wide["radios"] if wide and wide["answer"] != "now" else ())
    if wide and wide["answer"] == "now" and any(wide["radios"] == [item.reference() for item in unit.radios] for unit in narrowed):
        return None, narrowed
    return wide, narrowed


def _arrangements(radios: list[HeardRadio], slow: list[Unit], narrowed: Sequence[Unit], beside: Sequence[HomeNetwork], usage: Channels) -> list[Arrangement]:
    """One arrangement per band heard: two pieces of advice never send a network to two places."""
    return [*([arrange_24(slow, narrowed, beside, usage)] if slow else []),
            *(arrange_wide(band, units, usage) for band in (5, 6) if (units := units_of(radios, band)))]


def _broadcasts_faster(network: ImpactMap) -> bool:
    """Whether the home declares a network on 5 or 6 GHz, where the devices of 2.4 GHz that can are better."""
    return any(radio.get("band_ghz") in (5, 6) and radio.get("networks") for row in network.rows.values() for radio in row.get("wifi_radios") or ())


def _signal_levels(network: ImpactMap) -> list[str]:
    """The level of each signal read lately for a client that is online."""
    return [link["signal_level"] for row in network.rows.values()
            if (link := row.get("link_quality") or {}).get("signal_level") and not link.get("signal_stale") and row.get("effective_status") == "online"]


def _meshes(radios: Iterable[HeardRadio]) -> list[frozenset[str]]:
    """The equipment that share a channel on purpose: the radios of one network on one channel, which a mesh keeps together so that its links hold.

    Equipment gathered on several bands are told once, by their largest gathering.
    """
    together: dict[tuple[Any, float, int], set[str]] = {}
    for item in radios:
        together.setdefault((item.group, item.band, item.channel), set()).add(item.node_id)
    gathered = dict.fromkeys(frozenset(nodes) for nodes in together.values() if len(nodes) > 1)
    return [nodes for nodes in gathered if not any(nodes < other for other in gathered)]


def _radio_rows(radios: Sequence[HeardRadio]) -> list[dict[str, Any]]:
    """Each radio heard: its channel, its width, the frequencies it takes for certain, its network, its load and its clients."""
    # The network each radio belongs to, numbered: the drawing gathers the radios of one network on one channel.
    numbers = {name: place for place, name in enumerate(dict.fromkeys(item.group for item in radios))}
    return [{**item.reference(), "band_ghz": item.band, "channel": item.channel, "width": item.width,
             "low": item.certain[0], "high": item.certain[1], "network": numbers[item.group],
             **({"utilization": item.utilization} if item.utilization is not None else {}),
             **({"stations": item.stations} if item.stations is not None else {})} for item in radios]


def _channel_rows(usage: Channels, arranged: Sequence[Arrangement]) -> dict[str, Any]:
    """What the analyses found on each channel, and the room left on 5 and 6 GHz."""
    # What the home takes now, and would take once arranged: neither is a room left.
    taken = {found.band: [span for stand in (*found.now, *found.then) for span in stand.spans] for found in arranged}
    return {"channels": [{"band_ghz": band, "channel": channel, "busy": item.busy, "own": item.own, "networks": item.networks, "peak": item.peak}
                         for (band, channel), item in usage.items()], "rooms": free_rooms(usage, taken)}


def _fine(network: ImpactMap, radios: Sequence[HeardRadio], slow: Sequence[Unit], plans: Sequence[Advice],
          beside: Sequence[HomeNetwork], findings: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """What is fine as it is: the signals, the protection, the channels of 2.4 GHz, Zigbee and Thread, and the meshes."""
    levels = _signal_levels(network)
    heard = any(item.get("security") for row in network.rows.values() for item in row.get("heard_radios") or ())
    wifi = [item for item in radios if item.band == 2.4]
    return {"good": levels.count("good"), "fair": levels.count("fair"),
            "protected": heard and not list(findings),
            # Several networks on 2.4 GHz, and no channel that would serve one of them better.
            "spread": len(slow) > 1 and not any(plan.facts["band_ghz"] == 2.4 for plan in plans),
            # Zigbee and Thread out of every place the Wi-Fi of the home may take.
            "clear": [item.reference() for item in beside if wifi and not any(overlap(item.span, room) for radio in wifi for room in radio.spans)],
            "together": [sorted(nodes, key=lambda key: str(network.rows[key].get("name", "")).casefold()) for nodes in _meshes(radios)]}


def wifi_advice(rows: Iterable[Row], thresholds: Mapping[str, float], aside: Iterable[str] = (),
                findings: Iterable[Mapping[str, Any]] = (), home: Iterable[HomeNetwork] = (), usage: Channels | None = None,
                loads: Mapping[str, int] | None = None) -> dict[str, Any]:
    """What to change in the Wi-Fi, the radios it was read from, and what is fine as it is.

    ``findings`` are those about the protection of the networks, told elsewhere: with one of
    them, or without any protection heard, nothing is said of the protection here. ``home`` are
    the Zigbee and Thread networks of the home, which share 2.4 GHz with the Wi-Fi. ``usage`` is
    how busy each channel was found by the analyses of the last day, neighbours included.
    ``loads`` is how busy the channel of each radio was on average over the last minutes.
    """
    usage = usage or {}
    network = ImpactMap.of(rows, None)
    radios = heard_radios(network, loads)
    loaded = thresholds[RADIO_LOADED_PERCENT]
    beside = sorted(home, key=lambda item: (item.name.casefold(), item.channel))
    slow = units_of(radios, 2.4)
    wide, narrowed = _wide_networks(radios, slow, beside, usage)
    arranged = _arrangements(radios, slow, narrowed, beside, usage)
    plans = [plan for found in arranged if (plan := _plan(found, loaded, narrowed if found.band == 2.4 else ())) is not None]
    changing = _radios_of(unit for found in arranged for unit in found.changes)
    advice = [*plans, *_weak(network, thresholds[SIGNAL_FAIR_DBM]), *_loads(radios, loaded, changing, usage, _broadcasts_faster(network))]
    advice.sort(key=lambda item: item.level != "act")
    marked = frozenset(aside)
    return {
        "advice": [item.payload(marked) for item in advice],
        "home": [{**item.reference(), "low": item.span[0], "high": item.span[1]} for item in beside],
        "radios": _radio_rows(radios),
        **(_channel_rows(usage, arranged) if usage else {}),
        # Whether 40 MHz can stay on 2.4 GHz.
        **({"wide": wide} if wide else {}),
        "fine": _fine(network, radios, slow, plans, beside, findings),
    }
