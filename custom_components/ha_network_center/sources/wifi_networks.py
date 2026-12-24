"""What the declared radios of the access points say about their clients, and the reverse.

From an access point to its clients: a network name broadcast on a single band gives the
band of a client seen on that name, a name broadcast by a single access point gives the
access point, and a known BSSID gives the exact radio, hence the Wi-Fi standard and the
declared capacity of the link. Nothing is written on the client: these are read again at
every refresh.

From the clients to an access point: a BSSID a client reports for a declared name, that can
only belong to one access point, completes that access point's declaration. A new name, or
a BSSID several access points could own, is only proposed.

Pure functions of the declared topology and of the readings of one refresh.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any
from uuid import UUID

from ..model.attachment import access_point_candidates
from ..model.declared_radios import RADIO_NODES
from ..model.models import Node
from ..model.radios import MAX_NETWORKS, MAX_RADIOS, Radio, band_value, bands_of, link_declaration, names_of, radio_place, radios_of
from ..model.topology import Topology

# How far the last octet of a BSSID may be from an address of its equipment: vendors derive
# the BSSIDs of an equipment from its base address by small steps.
NEAR_STEPS = 8


def deduced_access_point(topology: Topology, node: Node, router: str | None, wifi: Mapping[str, Any],
                         memo: dict[tuple[str, str | None], dict[str, list[str]]] | None = None) -> str | None:
    """The only access point of the router's tree that can serve a client seen on a network name.

    Every other radio of the tree must declare names that exclude this one: a radio that
    declares nothing could broadcast it, and then nothing is deduced.
    """
    ssid = wifi.get("observed_ssid")
    if not ssid:
        return None
    candidates = access_point_candidates(topology, node, router, wifi, memo).get("access_point_candidates", [])
    if len(candidates) != 1:
        return None
    access_point = topology.nodes.get(UUID(candidates[0]))
    return candidates[0] if access_point and ssid in names_of(access_point.wifi_radios) else None


def _tree_radios(topology: Topology, router: str | None) -> list[Node]:
    try:
        router_id = UUID(router) if router else None
    except ValueError:
        return []
    if router_id is None:
        return []
    return [radio for radio in topology.nodes.values() if radio.node_type in RADIO_NODES
            and router_id in topology.path(radio.node_id, topology.roots[radio.node_id])]


def deduced_band(topology: Topology, ssid: str | None, access_point: str | None, router: str | None,
                 trees: dict[str | None, list[Node]] | None = None) -> float | None:
    """The band of a client seen on a network name that is broadcast on a single band.

    With a known access point only its radios count. Without one, every radio of the
    router's tree counts, and they must all declare their names. A name whose band is not
    declared on one of them leaves the band unknown.
    """
    if not ssid:
        return None
    if access_point:
        owner = topology.nodes.get(UUID(access_point))
        owners = [owner] if owner else []
    else:
        # `trees` keeps the radios of each router's tree for the caller, who reads them for every client.
        if trees is None:
            owners = _tree_radios(topology, router)
        else:
            if router not in trees:
                trees[router] = _tree_radios(topology, router)
            owners = trees[router]
        if any(not names_of(radio.wifi_radios) for radio in owners):
            return None
    bands: set[float | None] = set()
    for owner in owners:
        bands |= bands_of(owner.wifi_radios, ssid)
    if len(bands) != 1 or None in bands:
        return None
    return next(iter(bands))


def link_facts(topology: Topology, access_point: str | None, bssid: str | None,
               band: float | None) -> tuple[str | None, int | None]:
    """The Wi-Fi standard and the declared capacity of a client's link under its access point.

    Those of the radio its BSSID belongs to, else what the access point's radios of its band
    all declare alike (see ``link_declaration``).
    """
    owner = topology.nodes.get(UUID(access_point)) if access_point else None
    return link_declaration(owner.wifi_radios, bssid, band) if owner else (None, None)


def link_radio_place(topology: Topology, access_point: str | None, bssid: str | None) -> int | None:
    """The place of a client's radio among its access point's radios of that band (see ``radio_place``)."""
    owner = topology.nodes.get(UUID(access_point)) if access_point else None
    return radio_place(owner.wifi_radios, bssid) if owner else None


def network_issues(topology: Topology, access_point: str | None, ssid: str | None, measured_band: float | None) -> list[str]:
    """What a client reports that its access point does not declare: the network name, or its band."""
    owner = topology.nodes.get(UUID(access_point)) if access_point else None
    if owner is None or not ssid or not (names := names_of(owner.wifi_radios)):
        return []
    if ssid not in names:
        return ["network_undeclared"]
    bands = bands_of(owner.wifi_radios, ssid)
    if measured_band is not None and None not in bands and measured_band not in bands:
        return ["band_undeclared"]
    return []


def _near(first: str, second: str) -> bool:
    """Whether two addresses differ only by their first octet and a few steps of the last one."""
    return first[3:14] == second[3:14] and abs(int(first[15:], 16) - int(second[15:], 16)) <= NEAR_STEPS


def _owners(topology: Topology, bssid: str) -> list[str]:
    """The radio equipment whose addresses a BSSID is derived from."""
    owners = []
    for node in topology.nodes.values():
        if node.node_type not in RADIO_NODES:
            continue
        addresses = [*node.mac_addresses, *(network.bssid for radio in node.wifi_radios
                                            for network in radio.networks if network.bssid)]
        if any(_near(bssid, address) for address in addresses):
            owners.append(str(node.node_id))
    return owners


def _open_slots(radios: Sequence[Radio], ssid: str, band: float | None) -> list[int]:
    """The radios of an equipment that declare a name without its BSSID, on the client's band when it is known."""
    slots = [index for index, radio in enumerate(radios)
             if any(network.ssid == ssid and not network.bssid for network in radio.networks)]
    if band is None:
        return slots
    exact = [index for index in slots if radios[index].band_ghz == band]
    return exact or [index for index in slots if radios[index].band_ghz is None]


def radio_findings(topology: Topology, clients: Iterable[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """What the clients' readings add to the declared radios: certain completions, and proposals.

    Each client gives its `node_id`, the `ssid` and `bssid` it reports, the `band` when it is
    measured, the access point a router names for it (`access_point`) and the entity that
    reports the BSSID (`entity`). A BSSID already declared somewhere says nothing new.

    A completion is certain when the BSSID can only belong to one access point (the one the
    router names, else the only one whose addresses it derives from) and that access point
    declares the name on exactly one radio that still lacks its BSSID. Everything else that
    names an access point is a proposal.
    """
    known = topology.declared_radios.radios
    fills: dict[str, dict[str, Any]] = {}
    proposals: dict[tuple[str, str], dict[str, Any]] = {}
    for client in clients:
        ssid, bssid = client.get("ssid"), client.get("bssid")
        if not ssid or not bssid or bssid in known or bssid in fills:
            continue
        named = client.get("access_point")
        owners = [named] if named else _owners(topology, bssid)
        band = client.get("band")
        for owner in owners:
            node = topology.nodes.get(UUID(owner))
            if node is None or node.node_type not in RADIO_NODES or str(node.node_id) == client.get("node_id"):
                continue
            finding = {"node_id": owner, "ssid": ssid, "bssid": bssid, "client_id": client.get("node_id"),
                       "entity": client.get("entity"), **({"band_ghz": band_value(band)} if band is not None else {})}
            slots = _open_slots(node.wifi_radios, ssid, band)
            declared_band = node.wifi_radios[slots[0]].band_ghz if len(slots) == 1 else None
            if len(owners) == 1 and len(slots) == 1 and (band is None or declared_band in (band, None)):
                fills[bssid] = finding
            else:
                proposals.setdefault((owner, bssid), {**finding, "ambiguous": len(owners) > 1})
    return list(fills.values()), [item for (_, bssid), item in proposals.items() if bssid not in fills]


def completed_radios(record: Mapping[str, Any], ssid: str, bssid: str, band: float | None) -> list[dict[str, Any]] | None:
    """The radios of a record once a network name has its BSSID, or None when nothing fits.

    The BSSID goes to the radio of the client's band that declares the name without one. When
    the name's band was not declared and the client's band is measured, the name is written
    on a radio of that band, and stays listed without a band for the other bands it may be on.
    """
    radios = radios_of(record)
    if any(network.get("bssid") == bssid for radio in radios for network in radio["networks"]):
        return None

    def waiting(radio: Mapping[str, Any]) -> dict[str, Any] | None:
        return next((network for network in radio["networks"] if network.get("ssid") == ssid and "bssid" not in network), None)

    wanted = band_value(band) if band is not None else None
    if wanted is None:
        slots = [radio for radio in radios if waiting(radio)]
        if len(slots) != 1:
            return None
        slots[0]["networks"][slots[0]["networks"].index(waiting(slots[0]))]["bssid"] = bssid
        return radios
    exact = [radio for radio in radios if radio.get("band_ghz") == wanted and waiting(radio)]
    if len(exact) == 1:
        exact[0]["networks"][exact[0]["networks"].index(waiting(exact[0]))]["bssid"] = bssid
        return radios
    loose = [radio for radio in radios if "band_ghz" not in radio and waiting(radio)]
    if exact or len(loose) != 1:
        return None
    same_band = [radio for radio in radios if radio.get("band_ghz") == wanted]
    if len(same_band) > 1:
        return None
    if same_band:
        if len(same_band[0]["networks"]) >= MAX_NETWORKS or any(n.get("ssid") == ssid for n in same_band[0]["networks"]):
            return None
        same_band[0]["networks"].append({"ssid": ssid, "bssid": bssid})
    elif len(radios) >= MAX_RADIOS:
        return None
    else:
        # The radio without a band keeps the last place.
        radios.insert(radios.index(loose[0]), {"band_ghz": wanted, "networks": [{"ssid": ssid, "bssid": bssid}]})
    return radios
