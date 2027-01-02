"""The Wi-Fi networks of the home, and what each is for: said once per network, not once per access point.

A network is a name within the network of one router, exactly as it is written: the same name under
another router, or written with another case, is another network, and a BSSID without a name is in
none. Which router an access point extends is what the tree declares, never a reading. What a
network is for is kept on the record of that router (``wifi_networks``), as its address ranges are;
an access point may say on its own record that the name is another network there.

The uses declared on the radios of each access point, the older way, are still read. They hold as
long as nobody settled the network, and are told as they stand: agreed, said by some access points
only, or different from one to another, in which case nothing is chosen for the administrator.

Everything here is a pure function of the records.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

import probatio as vol

from .impact import NETWORK_OWNERS, RADIO_NODES
from .radios import MAX_NETWORKS, MAX_RADIOS, network_name, radios_of
from .radios import PURPOSES as RADIO_PURPOSES

# What a network may be for. The radios of a record, which pages and documents of an earlier
# version read and write, only know the first ones (``RADIO_PURPOSES``).
PURPOSES = ("main", "secondary", "iot", "guest", "custom")
GOALS = ("stability", "mobility", "throughput", "compatibility")
MAX_LABEL = 40
# The networks one record may hold: as many as the radios of one could broadcast.
MAX_PROFILES = MAX_RADIOS * MAX_NETWORKS
_PROFILE_KEYS = frozenset({"ssid", "purpose", "label", "goal"})


def profile(raw: Any) -> dict[str, str]:
    """One network of a record: its name, what it is for, a word of the administrator's own for a custom use, and a goal."""
    if not isinstance(raw, dict) or set(raw) - _PROFILE_KEYS or "ssid" not in raw:
        raise vol.Invalid("Invalid Wi-Fi network")
    found = {"ssid": network_name(raw["ssid"])}
    if "purpose" in raw:
        if raw["purpose"] not in PURPOSES:
            raise vol.Invalid("Invalid network purpose")
        found["purpose"] = raw["purpose"]
    if "label" in raw:
        label = raw["label"].strip() if isinstance(raw["label"], str) else ""
        if found.get("purpose") != "custom" or not 1 <= len(label) <= MAX_LABEL or any(ord(char) < 32 or ord(char) == 127 for char in label):
            raise vol.Invalid("Invalid network label")
        found["label"] = label
    if "goal" in raw:
        if raw["goal"] not in GOALS:
            raise vol.Invalid("Invalid network goal")
        found["goal"] = raw["goal"]
    return found


def validated_profiles(value: Any) -> list[dict[str, str]]:
    """Check and normalise the networks a record holds: each name once."""
    if not isinstance(value, list) or len(value) > MAX_PROFILES:
        raise vol.Invalid("Invalid Wi-Fi networks")
    found = [profile(item) for item in value]
    if len({item["ssid"] for item in found}) != len(found):
        raise vol.Invalid("A Wi-Fi network appears twice")
    return found


@dataclass
class Broadcaster:
    """An access point that broadcasts a network: on which bands, and the uses its radios declare, None for a radio that declares none."""

    bands: set[float | None] = field(default_factory=set)
    said: set[str | None] = field(default_factory=set)


@dataclass
class WifiNetwork:
    """One network: who holds it, its name, and the access points that broadcast it."""

    router_id: str
    ssid: str
    # An access point says that this name is a network of its own there.
    own: bool = False
    profile: Mapping[str, str] | None = None
    points: dict[str, Broadcaster] = field(default_factory=dict)

    @property
    def said(self) -> set[str]:
        """The uses the radios declare, the older way."""
        return {item for point in self.points.values() for item in point.said if item}

    @property
    def state(self) -> str:
        """``set`` once settled, ``differs`` when a radio still says something else, as after an import; else what the radios say together."""
        if self.profile is not None:
            return "differs" if self.said - {self.profile.get("purpose")} else "set"
        if len(self.said) > 1:
            return "conflict"
        if not self.said:
            return "unset"
        return "partial" if any(None in point.said for point in self.points.values()) else "agreed"

    def use(self) -> dict[str, str]:
        """What is known of it now: what was settled, else the one use its radios declare."""
        if self.profile is not None:
            return {key: value for key, value in self.profile.items() if key != "ssid"}
        return {"purpose": next(iter(self.said))} if len(self.said) == 1 else {}

    def payload(self) -> dict[str, Any]:
        """The network as the panel reads it. ``token`` names what it says now: an answer about something else is refused."""
        points = [{"node_id": key, "bands": sorted(band for band in point.bands if band is not None),
                   # A radio whose band is not declared broadcasts it too.
                   **({"no_band": True} if None in point.bands else {}),
                   **({"said": said} if self.state != "set" and (said := sorted(item for item in point.said if item)) else {}),
                   **({"silent": True} if self.state == "partial" and None in point.said else {})} for key, point in self.points.items()]
        found = {"router_id": self.router_id, "ssid": self.ssid, "state": self.state, **self.use(), **({"own": True} if self.own else {}), "access_points": points}
        held = [self.profile and sorted(self.profile.items()), self.own, [[key, sorted(item or "" for item in point.said)] for key, point in sorted(self.points.items())]]
        return {**found, "token": hashlib.sha256(json.dumps([self.router_id, self.ssid, held]).encode()).hexdigest()[:16]}


def head_of(records: Mapping[str, Mapping[str, Any]], key: str) -> str:
    """The router whose network an access point extends, as the tree declares it: the nearest one above, else the one that reports it, else itself."""
    seen: set[str] = set()
    place: str | None = key
    while place is not None and place in records and place not in seen:
        if records[place].get("node_type") in NETWORK_OWNERS:
            return place
        seen.add(place)
        place = records[place].get("parent_id")
    reported = str(records[key].get("tracker_router_id") or "")
    return reported if records.get(reported, {}).get("node_type") in NETWORK_OWNERS else key


def profiles_of(record: Mapping[str, Any]) -> dict[str, Mapping[str, str]]:
    """The networks a record holds, by their name."""
    return {item["ssid"]: item for item in record.get("wifi_networks") or ()}


def wifi_networks(records: Iterable[Mapping[str, Any]]) -> list[WifiNetwork]:
    """Every network the tree declares, in the order of its records; one that is held but no longer broadcast has no access point."""
    known = {record["node_id"]: record for record in records}
    found: dict[tuple[str, str], WifiNetwork] = {}
    for key, record in known.items():
        if record.get("node_type") not in RADIO_NODES:
            continue
        head, mine = head_of(known, key), profiles_of(record)
        held = mine if head == key else profiles_of(known[head])
        for radio in radios_of(record):
            for network in radio.get("networks", ()):
                if not (name := network.get("ssid")):
                    continue
                own = head != key and name in mine
                place = (key if own else head, name)
                if place not in found:
                    found[place] = WifiNetwork(*place, own=own, profile=(mine if own else held).get(name))
                point = found[place].points.setdefault(key, Broadcaster())
                point.bands.add(radio.get("band_ghz"))
                point.said.add(network.get("purpose"))
        for name, item in mine.items():
            found.setdefault((key, name), WifiNetwork(key, name, own=head != key, profile=item))
    return list(found.values())


def settled_for(networks: Iterable[WifiNetwork], head: str, key: str) -> dict[str, WifiNetwork]:
    """The settled networks an access point broadcasts, or would under their name: its own first, else those of its router."""
    found: dict[str, WifiNetwork] = {}
    for network in networks:
        if network.profile is not None and network.router_id in (key, head) and (network.router_id == key or network.ssid not in found):
            found[network.ssid] = network
    return found


def published_radios(networks: Iterable[WifiNetwork], radios: Mapping[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    """The radios of each access point as its row gives them: each network with the use in force, as far as the radios have a word for it.

    A page of an earlier version reads a use there and nowhere else; *secondary* and *custom*, which
    it has no word for, are left out.
    """
    settled = {(key, network.ssid): network.profile for network in networks if network.profile is not None for key in network.points}

    def shown(key: str, item: dict[str, Any]) -> dict[str, Any]:
        if (held := settled.get((key, item.get("ssid", "")))) is None:
            return item
        purpose = held.get("purpose")
        return {**{name: value for name, value in item.items() if name != "purpose"}, **({"purpose": purpose} if purpose in RADIO_PURPOSES else {})}
    return {key: [{**radio, "networks": [shown(key, item) for item in radio["networks"]]} for radio in found] for key, found in radios.items()}


type Radios = list[dict[str, Any]]


def uses_of(radios: Iterable[Mapping[str, Any]]) -> dict[str, set[str | None]]:
    """What the radios of one access point say each of their networks is for."""
    found: dict[str, set[str | None]] = {}
    for radio in radios:
        for item in radio.get("networks", ()):
            if name := item.get("ssid"):
                found.setdefault(name, set()).add(item.get("purpose"))
    return found


def without_uses(radios: Iterable[Mapping[str, Any]]) -> Radios:
    """The radios alone: what their networks are for is told elsewhere."""
    return [{**radio, "networks": [{key: value for key, value in item.items() if key != "purpose"} for item in radio["networks"]]} for radio in radios]


def edited_uses(radios: Iterable[Mapping[str, Any]], opened: Iterable[Mapping[str, Any]]) -> dict[str, str | None]:
    """The uses a window of the radios changed, by network name.

    The window of this version gives the uses back as it was opened with them and changes none.
    One of an earlier version has a use to choose per name, for all its radios: a use it was not
    opened with is a change. A name ticked on one more radio, or two radios that disagree told as
    one of the two, is none.
    """
    before = uses_of(opened)
    return {name: next(iter(said - {None}), None) for name, said in uses_of(radios).items()
            if not said <= (told := before.get(name, {None})) and said - {None} != told - {None}}


def declared_by(radios: Radios, edited: Mapping[str, str | None], stored: Iterable[Mapping[str, Any]], settled: Collection[str]) -> Radios:
    """The radios to store: a use is only kept there for a network nobody settled, as it is stored unless it was changed."""
    kept = {(radio.get("band_ghz"), item["ssid"]): item.get("purpose") for radio in stored for item in radio.get("networks", ()) if item.get("ssid")}

    def use(radio: Mapping[str, Any], item: Mapping[str, Any]) -> str | None:
        name = item.get("ssid")
        if name is None or name in settled:
            return None
        return edited[name] if name in edited else kept.get((radio.get("band_ghz"), name), item.get("purpose"))
    return [{**radio, "networks": [{**item, **({"purpose": said} if (said := use(source, mine)) else {})}
                                   for item, mine in zip(radio["networks"], source["networks"], strict=True)]}
            for radio, source in zip(without_uses(radios), radios, strict=True)]
