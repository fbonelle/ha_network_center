"""What the networks of the home are for, as the Wi-Fi advice reads it, and which one a client may be put on.

The networks come as the snapshot publishes them (``wifi_networks``): one name within the network
of one router, or of one access point that says it is another network there, with the use its
administrator settled, else the one its access points agree on. A client is only ever sent to a
network when what is declared makes it certain that it may use it: a name that merely happens to be
broadcast nearby is never proposed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from .impact import RADIO_NODES, ImpactMap

# The bands that reach less far than 2.4 GHz, and carry more.
FAST_BANDS = frozenset({5, 6})

# What a network is for, with the word of its administrator for a custom one.
type Use = tuple[str, str | None]


@dataclass
class DeclaredNetwork:
    """One network: what it is for, the goal it was given, and which access points broadcast it on which band."""

    domain: str
    name: str
    use: Use | None = None
    goal: str | None = None
    # It is another network than the one its router has under that name.
    own: bool = False
    # The bands each access point broadcasts it on, None for one that is not declared.
    broadcast: dict[str, frozenset[float | None]] = field(default_factory=dict)

    @property
    def same_use(self) -> Use | None:
        """The use that makes another network eligible: a custom one without a word says nothing of what it is for."""
        return None if self.use is None or self.use == ("custom", None) else self.use

    def bands(self, access_point: str | None = None) -> set[float | None]:
        """The bands it is broadcast on, by one access point or by all of them."""
        return {band for key, bands in self.broadcast.items() if access_point in (None, key) for band in bands}


@dataclass
class NetworkUses:
    """Every network of the home, and the one each name of an access point is."""

    networks: list[DeclaredNetwork] = field(default_factory=list)
    by_point: dict[tuple[str, str], DeclaredNetwork] = field(default_factory=dict)

    @classmethod
    def of(cls, published: Iterable[Mapping[str, Any]]) -> NetworkUses:
        """Read the networks of a snapshot."""
        found = cls()
        for item in published:
            network = DeclaredNetwork(item["router_id"], item["ssid"], (item["purpose"], item.get("label")) if item.get("purpose") else None, item.get("goal"),
                                      bool(item.get("own")), {point["node_id"]: frozenset((*point["bands"], *((None,) if point.get("no_band") else ())))
                                                              for point in item["access_points"]})
            found.networks.append(network)
            found.by_point.update({(key, network.name): network for key in network.broadcast})
        return found

    def on(self, access_point: str, names: Iterable[str]) -> list[DeclaredNetwork]:
        """The networks the names of an access point are."""
        return [found for name in names if (found := self.by_point.get((access_point, name))) is not None]


def serving_access_point(network: ImpactMap, key: str) -> str | None:
    """The access point that serves a client now, as far as its networks can be spoken of.

    None for a client known by its router alone or by the last access point it was seen on, and
    for one seen or heard elsewhere than it is declared.
    """
    row, place = network.rows[key], network.places[key]
    declared, seen = row.get("parent_id"), row.get("observed_wifi_parent_id") or row.get("estimated_wifi_parent_id")
    if (place.parent is None or place.network_only or not (declared or seen) or (declared and seen and declared != seen)
            or row.get("heard_wifi_parent_id") or network.rows[place.parent].get("node_type") not in RADIO_NODES):
        return None
    return place.parent


def slower_network(network: ImpactMap, uses: NetworkUses, key: str) -> str | None:
    """The 2.4 GHz network a client of 5 or 6 GHz may be tried on, since it reaches further; None as soon as a doubt remains.

    It has the use of the client's own network, on the access point that serves it, and is the
    only one. Under a name that access point broadcasts on 2.4 GHz too, the client chooses its band
    by itself: no network is then proposed. Neither is one to a client whose network is meant for
    devices that move about: under another name it would no longer pass from one access point to the next.
    """
    row = network.rows[key]
    bands = (row.get("wifi_capabilities") or {}).get("bands")
    if row.get("wifi_band_ghz") not in FAST_BANDS or (bands and 2.4 not in bands) or (point := serving_access_point(network, key)) is None:
        return None
    used = uses.by_point.get((point, row.get("observed_ssid") or row.get("usual_ssid") or ""))
    # A name on a radio whose band is not declared may be on 2.4 GHz too.
    if used is None or used.same_use is None or used.goal == "mobility" or used.bands(point) & {2.4, None}:
        return None
    able = [item.name for item in uses.networks if item.same_use == used.same_use and item.bands(point) == {2.4}]
    return able[0] if len(able) == 1 else None


def faster_network(uses: NetworkUses, used: Iterable[DeclaredNetwork]) -> bool:
    """Whether the devices of these networks of 2.4 GHz have one of 5 or 6 GHz to go to: the same network, or another one of the same declared use, of the same router."""
    known = list(used)
    same = {(item.domain, item.same_use) for item in known if item.same_use is not None}
    return any(item.bands() & FAST_BANDS and (any(item is mine for mine in known) or (item.domain, item.same_use) in same) for item in uses.networks)
