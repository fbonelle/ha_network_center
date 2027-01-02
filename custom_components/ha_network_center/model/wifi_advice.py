"""What the radios heard and the signals read suggest changing in the Wi-Fi, and what is fine as it is.

Pure functions on the published rows: the channel, the width and the load a Wi-Fi listener hears
for each declared radio, and the signal read for each client. Nothing is measured here, nothing
is asked of the network and nothing is changed on it. An overlap is told only when it is
certain; how much it slows the network is not known, and is never claimed. How busy each channel
is, neighbours included, is known once a listener analysed the channels (``channel_usage``).

The room each radio takes comes from ``channel_plan`` and where each network would stand best from
``channel_arrangement``: one arrangement per band, for what the administrator expects of that band
(``wifi_modes``), told as one piece of advice that names every network, the Zigbee and Thread ones
included.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

from .channel_arrangement import Arrangement, arrange, free_rooms, neighbours_in_reach
from .channel_plan import HeardRadio, HomeNetwork, Unit, heard_radios, overlap, room_24, units_of
from .channel_usage import Channels
from .impact import ImpactMap, Row, names_of_radio
from .network_uses import NetworkUses, faster_network, slower_network
from .thresholds import RADIO_LOADED_PERCENT, SIGNAL_FAIR_DBM
from .wifi_modes import COMPATIBILITY, DEFAULT_MODES, band_key

# A radio whose channel is busy at least this share of the time while it serves nobody: the load is not its own.
BUSY_WITHOUT_CLIENT = 50
# How far under the fair level a signal has to be, in dBm, for dropouts to be likely.
FAR_BELOW = 10
# How many pieces of advice an administrator may set aside, one per device for a weak signal; the oldest leave first.
MAX_ASIDE = 512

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
        # come back at each analysis that finds another channel a little quieter. What a band is for
        # makes another advice once it is not the default, and names count for the advice that tells
        # them: any other keeps the token it had before these existed, and what was set aside with it.
        mode, networks = self.facts.get("mode"), self.facts.get("networks")
        said = [self.kind, sorted(self.about) or sorted([item.node_id, item.band, item.channel, item.width] for item in self.radios),
                self.facts.get("band_ghz"), [], None,
                sorted([item["name"], item["channel"]] for item in self.facts.get("home", ())),
                *([{"mode": mode}] if mode is not None and mode != DEFAULT_MODES[band_key(self.facts["band_ghz"])] else ()),
                *([{"networks": networks}] if networks else ())]
        token = _digest(said)
        return {"token": token, "kind": self.kind, "level": self.level, "aside": token in aside,
                **({"band_ghz": self.radios[0].band} if self.radios else {}),
                **({"radios": [item.reference() for item in self.radios]} if self.radios else {}), **self.facts}


def _load(radios: Iterable[HeardRadio]) -> dict[str, Any]:
    """The lowest and the highest share of the time the channel of these radios is busy, when they tell it."""
    told = [item.utilization for item in radios if item.utilization is not None]
    return {"utilization": [min(told), max(told)]} if told else {}


def _in_the_way(found: Arrangement, radios: Iterable[HeardRadio]) -> bool:
    """Whether a 40 MHz network of 2.4 GHz asked to give up its half stands over somebody now.

    That is another radio of the home, a Zigbee or Thread network 20 MHz would leave free, or the
    networks of others an analysis heard on the channels it reaches. Where the side of the second
    half is not known, each side may meet a radio of its own: the overlap is then certain while
    the radio it meets is not.
    """
    band = [item for item in radios if item.band == 2.4]

    def meets(item: HeardRadio) -> bool:
        around = [other for other in band if other.channel != item.channel]
        return (any(item.touches(other) for other in around)
                or any(overlap(item.certain, network.span) and not overlap(room_24(item.channel), network.span) for network in found.home)
                or all(any(overlap(mine, theirs) for other in around for theirs in other.spans) for mine in item.spans))

    narrowed = found.narrowed()
    return (any(meets(item) for unit in narrowed for item in unit.radios if item.width == 40)
            or any(neighbours_in_reach(found.usage, now) for unit, now in zip(found.units, found.now, strict=True) if unit in narrowed))


def _radios_of(units: Iterable[Unit]) -> list[HeardRadio]:
    """Every radio of these networks, in their order."""
    return [item for unit in units for item in unit.radios]


def _why(found: Arrangement, before: Sequence[Meeting], solved: Sequence[Meeting]) -> str:
    """What makes an arrangement worth telling, the first reason that holds.

    On 2.4 GHz ``keep`` for a main network that can stay at 40 MHz because the others move, and
    ``wide`` for a 40 MHz channel brought down to 20 MHz; then ``overlap`` for channels astride each
    other, ``crowded`` for networks on one channel and ``near`` for a Zigbee or Thread network the
    changes take out of the Wi-Fi. On 5 and 6 GHz ``narrow`` for the width every device knows,
    ``shared`` for networks in one place, ``room`` for a wider channel where there is room, and
    ``radar`` for a main network that leaves the channels a radar can stop, ``seen`` for one that
    leaves another channel some devices do not see. Else ``load``: the others keep a channel busy.
    """
    if found.band == 2.4:
        main = found.units[found.main]
        if main in found.kept_wide() and any(main in (one, two) for one, two, _ in solved):
            return "keep"
        # In performance a half may be given up for a network that moves, or for Zigbee and Thread: the 40 MHz itself is then no trouble.
        if (narrowed := found.narrowed()) and (found.mode == COMPATIBILITY or found.wide_busy() or any(unit in pair[:2] for unit in narrowed for pair in before)):
            return "wide"
        if any(astride for *_, astride in solved):
            return "overlap"
        if solved:
            return "crowded"
        return "near" if found.relieved() else "load"
    if found.band == 5 and found.mode == COMPATIBILITY and found.narrowed():
        return "narrow"
    if before and solved:
        return "shared"
    if any(then.width > now.width for now, then in zip(found.now, found.then, strict=True)):
        return "room"
    if found.mode == COMPATIBILITY and found.main_leaves_radar():
        return "radar"
    if found.mode == COMPATIBILITY and found.main_leaves_less_seen():
        return "seen"
    return "load"


def _solved(band: float, before: Iterable[Meeting], after: Iterable[Meeting]) -> list[Meeting]:
    """The networks that no longer get in each other's way.

    Two networks that share a place in both arrangements are not parted; on 2.4 GHz, two that were
    astride each other and now share a channel at least hear when to wait.
    """
    still = {(id(one), id(two)): astride for one, two, astride in after}
    return [meeting for meeting in before if (left := still.get((id(meeting[0]), id(meeting[1])))) is None or (band == 2.4 and meeting[2] and not left)]


def _to_do(why: str, crowding: bool, busy: float, limit: float) -> bool:
    """Whether an arrangement is to do, and not only to know.

    A wide channel in the way and channels astride each other always are; more speed, or a better
    place that nothing presses for, never is. Any other change is once a channel concerned is busy
    enough: half of the time on 2.4 GHz, the loaded threshold on 5 and 6 GHz.
    """
    if why in ("overlap", "keep"):
        return True
    return crowding or (why not in ("room", "radar", "seen") and busy >= limit)


def _beyond_places(found: Arrangement, before: Sequence[Meeting], after: Sequence[Meeting]) -> dict[str, Any]:
    """What an arrangement tells beyond its places: Zigbee and Thread, the width some go down or up to, networks parted at last, and the radars."""
    told: dict[str, Any] = {}
    if home := found.home_places():
        told["home"] = home
    # Two networks that go down to two widths have none in common to tell.
    if len(narrower := {then.width for now, then in zip(found.now, found.then, strict=True) if then.width < now.width}) == 1:
        told["width"] = narrower.pop()
    if wider := [then.width for now, then in zip(found.now, found.then, strict=True) if then.width > now.width]:
        told["wider"] = max(wider)
    if not after and len(found.units) > 1:
        told["each"] = True
        if before:
            told["apart"] = True
    if found.mode == COMPATIBILITY and found.main_seen() and found.units[found.main] not in found.changes:
        told["no_radar"] = True
    if found.mode == COMPATIBILITY and found.main_leaves_radar():
        told["off_radar"] = True
    if found.mode == COMPATIBILITY and (left := found.main_leaves_less_seen()):
        told["less_seen"] = left
    return told


def _named_places(found: Arrangement, uses: NetworkUses) -> list[dict[str, Any]]:
    """The places of an arrangement, each with every network its radios broadcast and what it is for: a radio changes channel with all of them."""
    places = found.places()
    for place, unit in zip(places, found.units, strict=True):
        networks: dict[str, dict[str, Any]] = {}
        for radio in unit.radios:
            said = {item.name: item for item in uses.on(radio.node_id, radio.names)}
            for name in sorted(radio.names):
                use = said[name].use if name in said else None
                networks.setdefault(name, {"ssid": name, **({"purpose": use[0]} if use else {}), **({"label": use[1]} if use and use[1] else {})})
        if networks:
            place["networks"] = list(networks.values())
    return places


def _plan(found: Arrangement, loaded: float, radios: Sequence[HeardRadio], uses: NetworkUses) -> Advice | None:
    """The one piece of advice about the channels of a band: every network, where it stands and where it would stand best.

    ``why`` says what makes it worth it, for the ``mode`` of the band. An arrangement that changes nothing is no advice.
    """
    changing, before, after = found.changes, found.meetings(found.now), found.meetings(found.then)
    if not changing and not any(found.sent(item) for item in found.home):
        return None
    why = _why(found, before, _solved(found.band, before, after))
    everyone, moving = _radios_of(found.units), _radios_of(changing)
    meeting = _radios_of(unit for unit in found.units if any(unit in pair[:2] for pair in before))
    load = _load(meeting or moving or everyone)
    act = _to_do(why, why == "wide" and _in_the_way(found, radios), load.get("utilization", (0, 0))[1], loaded if found.band != 2.4 else BUSY_WITHOUT_CLIENT)
    return Advice("plan", "act" if act else "info", moving or everyone,
                  facts={**load, "band_ghz": found.band, "mode": found.mode, "why": why, "places": _named_places(found, uses), **_beyond_places(found, before, after)},
                  about=_situation(found))


def _sharing(found: Arrangement) -> Advice | None:
    """The networks of 5 or 6 GHz that share a place, as a piece of advice without a change: the pages that do not know the modes read them there."""
    before = found.meetings(found.now)
    if found.band == 2.4 or not before:
        return None
    meeting = _radios_of(unit for unit in found.units if any(unit in pair[:2] for pair in before))
    return Advice("plan", "info", meeting, facts={**_load(meeting), "band_ghz": found.band, "mode": found.mode, "why": "shared", "places": replace(found, then=found.now).places()},
                  about=_situation(found))


def _situation(found: Arrangement) -> list[Any]:
    """What the token of an arrangement holds to: every network of the band where it stands."""
    return [[unit.channel, unit.width, sorted(item.node_id for item in unit.radios)] for unit in found.units]


def _unseen(network: ImpactMap, radios: Iterable[HeardRadio]) -> list[Advice]:
    """The networks broadcast on 6 GHz alone: in compatibility, most devices do not see them."""
    names: dict[tuple[str | None, bool], set[str]] = {}
    for key, row in network.rows.items():
        for radio in row.get("wifi_radios") or ():
            names.setdefault((network.owner(key), radio.get("band_ghz") == 6), set()).update(names_of_radio(radio))
    alone = {owner: found - names.get((owner, False), set()) for (owner, fast), found in names.items() if fast}
    only = [item for item in radios if item.band == 6 and alone.get(item.group[0], set()) & item.names]
    if not only:
        return []
    return [Advice("unseen", "info", only, facts={"networks": sorted({name for item in only for name in alone[item.group[0]] & item.names})})]


def _loads(radios: list[HeardRadio], loaded: float, changing: Sequence[HeardRadio], usage: Channels, uses: NetworkUses) -> list[Advice]:
    """A channel that is nearly always busy although its band is arranged at best, and a radio whose channel is busy though it serves nobody.

    The radios of one network on one channel make one advice. ``own`` says that the traffic is
    mostly that of the home: another channel would carry it too. ``faster`` says that these
    networks are broadcast on 5 or 6 GHz too, or that one of the same declared use is, by the
    same router: the devices of 2.4 GHz that can are better there. Without an analysis, whose
    traffic it is stays unknown, and is said to be (``unknown``).
    """
    found: list[Advice] = []
    for band in (2.4, 5, 6):
        for unit in units_of(radios, band):
            staying = [item for item in unit.radios if item not in changing]
            busy = [item for item in staying if item.utilization is not None and item.utilization >= loaded]
            if busy:
                measured = usage.get((band, unit.channel))
                faster_here = band == 2.4 and faster_network(uses, [network for item in unit.radios for network in uses.on(item.node_id, item.names)])
                found.append(Advice("loaded", "act" if faster_here else "info", busy, facts={
                    **_load(busy), "channel": unit.channel, **({"faster": True} if faster_here else {}),
                    **({"unknown": True} if measured is None else {"own": True} if measured.own * 2 >= measured.busy else {})}))
            found += [Advice("idle", "info", [item], facts={**_load([item]), "channel": item.channel}) for item in staying
                      if item not in busy and item.stations == 0 and (item.utilization or 0) >= BUSY_WITHOUT_CLIENT]
    return found


@dataclass
class WeakAdvice(Advice):
    """Clients whose signal is weak, that one thing could help: of one router, as gravely, with the same network to try, or none."""

    domain: str = ""

    def payload(self, aside: frozenset[str]) -> dict[str, Any]:
        """Each client has a token of its own, so that one can be set aside without the others; the token of the card stands for all of them."""
        network = self.facts.get("network")
        clients = [{**item, "token": weak_token(self.domain, item["node_id"], network, self.level)} for item in self.facts["clients"]]
        return {"token": _digest(["weak", *sorted(item["token"] for item in clients)]), "kind": self.kind, "level": self.level,
                "aside": bool(self.facts["aside"]), "router_id": self.domain,
                **{key: value for key, value in self.facts.items() if key != "aside"}, "clients": clients}


def _digest(said: Any) -> str:
    return hashlib.sha256(json.dumps(said).encode()).hexdigest()[:16]


def weak_token(domain: str, client: str, network: str | None, level: str) -> str:
    """What is set aside for one client: its weak signal, that grave, with that network to try."""
    return _digest(["weak", domain, client, network, level])


def _weak(network: ImpactMap, uses: NetworkUses, fair: float, aside: frozenset[str]) -> list[Advice]:
    """The clients whose signal is weak now, with the 2.4 GHz network each may be tried on when one is certain.

    One piece of advice per router, network to try and gravity. What was set aside for a client
    holds while its signal is no worse: a severe case set aside says nothing more once it is
    mild, a mild one comes back once it is severe.
    """
    sides: dict[tuple[str, str | None, str, bool], list[dict[str, Any]]] = {}
    for key, row in network.rows.items():
        link = row.get("link_quality") or {}
        if link.get("signal_level") != "weak" or link.get("signal_stale") or row.get("effective_status") != "online":
            continue
        band, name, domain = row.get("wifi_band_ghz"), slower_network(network, uses, key), network.owner(key) or key
        level = "act" if link["signal_dbm"] <= fair - FAR_BELOW else "info"
        put = any(weak_token(domain, key, name, grave) in aside for grave in {"act", level})
        sides.setdefault((domain, name, level, put), []).append({"node_id": key, "signal_dbm": link["signal_dbm"], **({"band_ghz": band} if band else {})})
    return [WeakAdvice("weak", level, domain=domain, facts={"clients": sorted(clients, key=lambda item: item["signal_dbm"]), "aside": put, **({"network": name} if name else {})})
            for (domain, name, level, put), clients in sorted(sides.items(), key=lambda item: (item[1][0]["signal_dbm"], item[0][0], item[0][1] or ""))]


def set_aside(answer: Mapping[str, Any], stored: Sequence[str], token: str, aside: bool) -> list[str] | None:
    """The tokens set aside once an answer is given; None to set aside what the advice does not hold.

    The token of a card about weak signals stands for each of its clients. Taking one back also
    gives up what was set aside for it when its signal was worse, which would go on hiding it.
    """
    clients = [(item, client) for item in answer["advice"] if item["kind"] == "weak" for client in item["clients"] if token in (item["token"], client["token"])]
    if aside and not clients and not any(item["token"] == token for item in answer["advice"]):
        return None
    gone = {token, *(weak_token(item["router_id"], client["node_id"], item.get("network"), level) for item, client in clients for level in ("act", "info"))}
    kept = [item for item in stored if item not in gone]
    return [*kept, *([client["token"] for _, client in clients] or [token])][-MAX_ASIDE:] if aside else kept


def _arrangements(radios: list[HeardRadio], modes: Mapping[str, str], beside: Sequence[HomeNetwork], usage: Channels) -> list[Arrangement]:
    """One arrangement per band heard: two pieces of advice never send a network to two places."""
    return [arrange(band, modes[band_key(band)], units, usage, beside if band == 2.4 else ()) for band in (2.4, 5, 6) if (units := units_of(radios, band))]


def _main_unsaid(found: Arrangement, uses: NetworkUses) -> list[dict[str, Any]]:
    """The radios of the network taken for the main one of a band while nobody declared any: only where that choice weighs on the advice."""
    weighs = len(found.units) > 1 and (found.mode != COMPATIBILITY or found.band == 5)
    declared = any(network.use is not None and network.use[0] == "main" for network in uses.networks)
    return [item.reference() for item in found.units[found.main].radios] if weighs and not declared else []


def _sharing_groups(found: Arrangement) -> list[dict[str, Any]]:
    """The networks that go on sharing some frequencies once a band is arranged, those that meet together: their radios, network by network, and the channels they take."""
    meets = [{index, *(other for other, stand in enumerate(found.then) if other != index and found.then[index].touches(stand))} for index in range(len(found.units))]
    groups: list[set[int]] = []
    for index, near in enumerate(meets):
        if len(near) > 1 and not any(index in group for group in groups):
            group, waiting = set[int](), [index]
            while waiting:
                if (one := waiting.pop()) not in group:
                    group.add(one)
                    waiting += meets[one]
            groups.append(group)
    rows = []
    for group in groups:
        stands = [found.then[index].told(found.band) for index in sorted(group)]
        channels = sorted({channel for stand in stands for channel in stand.get("block", (stand["channel"],))})
        rows.append({"networks": [[radio.reference() for radio in found.units[index].radios] for index in sorted(group)], "channels": [channels[0], channels[-1]],
                     # On two channels of 2.4 GHz that overlap, they do not hear when to wait.
                     **({"astride": True} if found.band == 2.4 and len(channels) > 1 else {})})
    return rows


def _unheard(network: ImpactMap, radios: Iterable[HeardRadio], listened: frozenset[float] | None) -> list[dict[str, Any]]:
    """The declared radios no listener hears: their channel is not known, and no advice counts them.

    ``width`` is the declared one. ``reason`` is told when something declared explains it:
    ``bssid`` for a radio without any, which cannot be recognised, ``band`` when no listener
    that listens now hears that band (``listened``, None when that is not known).
    """
    heard, rows = {(item.node_id, item.band, item.index) for item in radios}, []
    for key, row in network.rows.items():
        bands = [radio.get("band_ghz") for radio in row.get("wifi_radios") or ()]
        for place, radio in enumerate(row.get("wifi_radios") or ()):
            if (band := bands[place]) is None:
                continue
            index = bands[:place].count(band) + 1 if bands.count(band) > 1 else None
            if (key, band, index) in heard:
                continue
            reason = "bssid" if not any(item.get("bssid") for item in radio.get("networks") or ()) else "band" if listened is not None and band not in listened else None
            rows.append({"node_id": key, **({"index": index} if index else {}), "band_ghz": band,
                         **({"width": radio["channel_width_mhz"]} if radio.get("channel_width_mhz") else {}), **({"reason": reason} if reason else {})})
    return rows


def _band_rows(arranged: Iterable[Arrangement], uses: NetworkUses) -> list[dict[str, Any]]:
    """What each band is for, and what is left there once it is arranged: networks that go on sharing a place (``shared``, with who meets whom), and what stays under the Wi-Fi.

    ``wide`` says that a network of 2.4 GHz stays at 40 MHz, and ``reach`` how many networks of
    others were heard on the channels it reaches, once these were analysed: the standard has it go
    back to 20 MHz because of a single one. ``radar`` says that the main network of a band meant for
    every device ends on a channel a radar can stop, and ``less_seen`` on which other channel some
    of them do not see. A Zigbee or Thread network that stays under the Wi-Fi because no channel
    was confirmed for it says so (``none``). ``main_unsaid`` is the network taken for the main one
    while nobody said which one it is.
    """
    found = []
    for item in arranged:
        sharing = _radios_of(unit for unit in item.units if any(unit in pair[:2] for pair in item.meetings(item.then)))
        under = [{**network.reference(), **item.no_channel(network)} for network in item.home if not item.sent(network) and item.covers(network)]
        reach = item.in_reach()
        found.append({"band_ghz": item.band, "mode": item.mode,
                      **({"shared": {"radios": [radio.reference() for radio in sharing], "groups": _sharing_groups(item), **_load(sharing)}} if sharing else {}),
                      **({"under": under} if under else {}),
                      **({"main_unsaid": taken} if (taken := _main_unsaid(item, uses)) else {}),
                      **({"radar": True} if item.mode == COMPATIBILITY and item.main_on_radar() else {}),
                      **({"less_seen": channel} if item.mode == COMPATIBILITY and (channel := item.main_less_seen()) else {}),
                      **({"wide": True} if item.kept_wide() else {}), **({"reach": reach} if reach is not None else {})})
    return found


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


def _fine(network: ImpactMap, radios: Sequence[HeardRadio], beside: Sequence[HomeNetwork], findings: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """What is fine as it is: the signals, the protection, Zigbee and Thread, and the meshes."""
    levels = _signal_levels(network)
    heard = any(item.get("security") for row in network.rows.values() for item in row.get("heard_radios") or ())
    wifi = [item for item in radios if item.band == 2.4]
    return {"good": levels.count("good"), "fair": levels.count("fair"),
            "protected": heard and not list(findings),
            # Zigbee and Thread out of every place the Wi-Fi of the home may take.
            "clear": [item.reference() for item in beside if wifi and not any(overlap(item.span, room) for radio in wifi for room in radio.spans)],
            "together": [sorted(nodes, key=lambda key: str(network.rows[key].get("name", "")).casefold()) for nodes in _meshes(radios)]}


def wifi_advice(rows: Iterable[Row], networks: Iterable[Mapping[str, Any]], thresholds: Mapping[str, float], aside: Iterable[str] = (),
                findings: Iterable[Mapping[str, Any]] = (), home: Iterable[HomeNetwork] = (), usage: Channels | None = None,
                loads: Mapping[str, int] | None = None, modes: Mapping[str, str] | None = None, sharing: bool = False,
                listened: frozenset[float] | None = None) -> dict[str, Any]:
    """What to change in the Wi-Fi, the radios it was read from, and what is fine as it is.

    ``networks`` are the Wi-Fi networks of the home with what each is for, as the snapshot gives
    them. ``findings`` are those about the protection of the networks, told elsewhere: with one of
    them, or without any protection heard, nothing is said of the protection here. ``home`` are
    the Zigbee and Thread networks of the home, which share 2.4 GHz with the Wi-Fi. ``usage`` is
    how busy each channel was found by the analyses of the last day, neighbours included.
    ``loads`` is how busy the channel of each radio was on average over the last minutes.
    ``modes`` is what each band is for, by its name (``wifi_modes``). ``sharing`` adds a piece of
    advice for the networks that share a place, beside what the band says of them (``told_without_modes``).
    ``listened`` are the bands the listeners that listen now can hear.
    """
    usage = usage or {}
    network = ImpactMap.of(rows, None)
    uses = NetworkUses.of(networks)
    radios = heard_radios(network, uses, loads)
    loaded = thresholds[RADIO_LOADED_PERCENT]
    beside = sorted(home, key=lambda item: (item.name.casefold(), item.channel))
    arranged = _arrangements(radios, modes or DEFAULT_MODES, beside, usage)
    plans = [plan for found in arranged if (plan := _plan(found, loaded, radios, uses)) is not None]
    changing = _radios_of(unit for found in arranged for unit in found.changes)
    fast = next((found for found in arranged if found.band == 6 and found.mode == COMPATIBILITY), None)
    shared = [item for found in arranged if (item := _sharing(found)) is not None] if sharing else []
    marked = frozenset(aside)
    advice = [*plans, *shared, *(_unseen(network, radios) if fast else []), *_weak(network, uses, thresholds[SIGNAL_FAIR_DBM], marked),
              *_loads(radios, loaded, changing, usage, uses)]
    advice.sort(key=lambda item: item.level != "act")
    return {
        "advice": [item.payload(marked) for item in advice],
        "home": [{**item.reference(), "low": item.span[0], "high": item.span[1]} for item in beside],
        "radios": _radio_rows(radios),
        **(_channel_rows(usage, arranged) if usage else {}),
        "bands": _band_rows(arranged, uses),
        # Without any radio heard, nothing is known of any of them: the panel says it once.
        "unheard": _unheard(network, radios, listened) if radios else [],
        "fine": _fine(network, radios, beside, findings),
    }
