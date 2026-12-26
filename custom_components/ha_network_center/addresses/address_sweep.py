"""The address sweep of Home Assistant's own networks: which addresses it asks, and what it found.

The sweep makes equipment that no source reports resolvable (``probes/sweep.py`` says how).
The answers are read from the ARP table by the address monitor. Nothing is sent outside the
private networks the host is directly attached to.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from ipaddress import IPv4Interface, IPv4Network
from typing import Any

from ..inventory.network_inventory import NETWORK
from ..probes.networks import is_container_interface, is_private
from ..probes.sweep import SWEEP_LIMIT, host_count, in_order

def host_interfaces(adapters: Iterable[Mapping[str, Any]]) -> list[IPv4Interface]:
    """The IPv4 addresses of the host's enabled adapters, container networks left out."""
    interfaces = []
    for adapter in adapters:
        if not adapter.get("enabled") or is_container_interface(str(adapter.get("name", ""))):
            continue
        for address in adapter.get("ipv4") or ():
            try:
                interfaces.append(IPv4Interface(f"{address['address']}/{address['network_prefix']}"))
            except (KeyError, ValueError):
                continue
    return interfaces


def sweep_plan(adapters: Iterable[Mapping[str, Any]],
               scope: Mapping[IPv4Network, Sequence[Any] | int] | None = None) -> tuple[list[str], str, bool]:
    """The addresses a sweep resolves, why there are none when the list is empty, and whether declared ranges bound it.

    Only the private IPv4 networks an enabled adapter of the host is directly attached to
    count; container networks and the host's own addresses are left out. While those
    networks together hold no more addresses than the limit, every address is asked: a
    device nobody knows is then found wherever it sits. Beyond the limit, a network whose
    address ranges are declared (`scope`) is asked only those ranges and the addresses
    already known outside them, and the limit applies to what is asked; without declared
    ranges the networks are too large to sweep.
    """
    private = [interface for interface in host_interfaces(adapters) if is_private(interface.ip)]
    own = {interface.ip for interface in private}
    networks = {interface.network for interface in private}
    if not networks:
        return [], "no_network", False
    limited = scope or {}
    whole = host_count(networks)
    bounded = whole > SWEEP_LIMIT and any(network in limited for network in networks)
    if bounded:
        asked = sum((found if isinstance(found := limited[network], int) else len(found)) if network in limited
                    else host_count([network]) for network in networks)
    else:
        asked = whole
    if asked > SWEEP_LIMIT:
        return [], "too_large", False
    hosts: set[Any] = set()
    for network in networks:
        listed = limited.get(network) if bounded else None
        # A count alone is more than any sweep may ask: it was refused above.
        candidates = network.hosts() if listed is None else () if isinstance(listed, int) else listed
        # Every address is checked against the private blocks, not only the adapter's own: an
        # interface whose prefix reaches beyond them never takes the sweep outside them.
        hosts.update(host for host in candidates if host not in own and host in network and is_private(host))
    return in_order(hosts), "ok", bounded


def sweep_status(state: str, targets: Sequence[str], neighbors: Iterable[Any] | None,
                 rows: Iterable[Mapping[str, Any]], limited: bool = False) -> dict[str, Any]:
    """What one sweep covered: the addresses asked, those that answered, and the unknown devices among them.

    An address answered when the host's neighbour table holds it after the sweep. A device is
    unknown when its inventory record is neither configured nor ignored.
    """
    if state != "ok":
        return {"state": state, "addresses": 0}
    asked = set(targets)
    answered = {ip for _, ip in neighbors or () if ip in asked}
    unknown = sum(1 for row in rows if not row.get("node") and row["policy"] != "ignore" and answered & set(row["ips"]))
    # `limited`: declared address ranges bound what was asked.
    return {"state": "ok", "addresses": len(asked), "answered": len(answered), "unknown": unknown,
            **({"limited": True} if limited else {})}


def unknown_devices(rows: Iterable[Mapping[str, Any]]) -> list[dict[str, str]]:
    """The devices the inventory sees at an address without a record of their own, configured or ignored.

    Only an address a network reading gives counts (a router's client list, a lease, a
    neighbour): what a device once stated about itself places nobody on the network now.
    """
    found = []
    for row in rows:
        if row.get("node") or row.get("policy") == "ignore":
            continue
        ranks = row.get("ip_rank", {})
        for address in row.get("ips", ()):
            if ranks.get(address, NETWORK) == NETWORK:
                # On another network than Home Assistant's, the router whose network it is, when one is known.
                site = row.get("ip_sites", {}).get(address)
                found.append({"ip": str(address), "name": str(row.get("name") or ""), **({"site": str(row.get("network_router") or site)} if site else {})})
    return sorted(found, key=lambda item: item["ip"])
