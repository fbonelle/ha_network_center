"""What the networks declared on the access points are for, and which one a client may be put on.

A network is a name within the network of one router: the same name under another router is another
network. What it is for is what its declarations say, when they agree; two uses told for one name
say nothing. A client is only ever sent to a network when what is declared makes it certain that
it may use it: a name that merely happens to be broadcast nearby is never proposed.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from .impact import RADIO_NODES, ImpactMap

# The bands that reach less far than 2.4 GHz, and carry more.
FAST_BANDS = frozenset({5, 6})


@dataclass
class DeclaredNetwork:
    """A network name of one router: what its declarations say it is for, and which access points broadcast it on which band."""

    domain: str
    name: str
    purposes: set[str] = field(default_factory=set)
    broadcast: set[tuple[str, float | None]] = field(default_factory=set)

    @property
    def purpose(self) -> str | None:
        """What it is for; None when nobody says it, or when its declarations differ."""
        return next(iter(self.purposes)) if len(self.purposes) == 1 else None

    def bands(self, access_point: str | None = None) -> set[float | None]:
        """The bands it is broadcast on, by one access point or by all of them."""
        return {band for key, band in self.broadcast if access_point in (None, key)}


type NetworkUses = Mapping[tuple[str, str], DeclaredNetwork]


def domain_of(network: ImpactMap, key: str) -> str:
    """The router whose network an access point extends, else the access point itself: nothing then says that another one extends the same."""
    return network.owner(key) or key


def network_uses(network: ImpactMap) -> dict[tuple[str, str], DeclaredNetwork]:
    """Every declared network, by its router and its name."""
    found: dict[tuple[str, str], DeclaredNetwork] = {}
    for key, row in network.rows.items():
        if row.get("node_type") not in RADIO_NODES:
            continue
        domain = domain_of(network, key)
        for radio in row.get("wifi_radios") or ():
            for item in radio.get("networks") or ():
                if not (name := item.get("ssid")):
                    continue
                known = found.setdefault((domain, name), DeclaredNetwork(domain, name))
                known.broadcast.add((key, radio.get("band_ghz")))
                if item.get("purpose"):
                    known.purposes.add(item["purpose"])
    return found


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

    It has the use the client's own network has, as declared, on the access point that serves it,
    and is the only one. Under a name that access point broadcasts on 2.4 GHz too, the client
    chooses its band by itself: no network is then proposed.
    """
    row = network.rows[key]
    bands = (row.get("wifi_capabilities") or {}).get("bands")
    if row.get("wifi_band_ghz") not in FAST_BANDS or (bands and 2.4 not in bands) or (point := serving_access_point(network, key)) is None:
        return None
    domain = domain_of(network, point)
    used = uses.get((domain, row.get("observed_ssid") or row.get("usual_ssid") or ""))
    # A name on a radio whose band is not declared may be on 2.4 GHz too.
    if used is None or used.purpose is None or used.bands(point) & {2.4, None}:
        return None
    able = [item.name for item in uses.values() if item.domain == domain and item.purpose == used.purpose and item.bands(point) == {2.4}]
    return able[0] if len(able) == 1 else None


def faster_network(uses: NetworkUses, domain: str | None, names: Iterable[str]) -> bool:
    """Whether the devices of these networks of 2.4 GHz have one of 5 or 6 GHz to go to: the same name, or another one of the same declared use, of the same router."""
    used = [found for name in names if domain is not None and (found := uses.get((domain, name))) is not None]
    purposes = {item.purpose for item in used} - {None}
    return any(item.domain == domain and item.bands() & FAST_BANDS and (item in used or item.purpose in purposes) for item in uses.values())
