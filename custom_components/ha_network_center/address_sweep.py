"""The address sweep: which addresses one sweep asks, the datagrams it sends and what it found.

The sweep makes equipment that no source reports resolvable: one empty datagram to each
address of the host's own private IPv4 networks makes the host's network stack resolve that
address (ARP). The answers are read from the ARP table by the address monitor. Nothing is
sent outside those networks, and no port is opened.
"""

from __future__ import annotations

import asyncio
import re
import socket
from collections.abc import Iterable, Mapping, Sequence
from ipaddress import IPv4Interface, IPv4Network
from typing import Any

from .network_inventory import NETWORK

# Addresses resolved by one sweep at most: beyond a /23 the host's neighbour table could
# overflow, so a larger network is left to the passive sources.
SWEEP_LIMIT = 510
# The discard service: the datagram only has to leave the host for the address to be resolved.
SWEEP_PORT = 9
# The private address blocks of RFC 1918: a sweep never leaves them.
_PRIVATE_BLOCKS = tuple(IPv4Network(block) for block in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_CONTAINER_ADAPTER = re.compile(r"(?:lo|hassio|docker[0-9]+|br-[a-fA-F0-9]{12}|veth[a-fA-F0-9]+)")


def host_interfaces(adapters: Iterable[Mapping[str, Any]]) -> list[IPv4Interface]:
    """The IPv4 addresses of the host's enabled adapters, container networks left out."""
    interfaces = []
    for adapter in adapters:
        if not adapter.get("enabled") or _CONTAINER_ADAPTER.fullmatch(str(adapter.get("name", ""))):
            continue
        for address in adapter.get("ipv4") or ():
            try:
                interfaces.append(IPv4Interface(f"{address['address']}/{address['network_prefix']}"))
            except (KeyError, ValueError):
                continue
    return interfaces


def _private(address: Any) -> bool:
    """Whether an address lies in one of the private blocks of RFC 1918."""
    return any(address in block for block in _PRIVATE_BLOCKS)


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
    private = [interface for interface in host_interfaces(adapters) if _private(interface.ip)]
    own = {interface.ip for interface in private}
    networks = {interface.network for interface in private}
    if not networks:
        return [], "no_network", False
    limited = scope or {}
    whole = sum(max(network.num_addresses - 2, 0) for network in networks)
    bounded = whole > SWEEP_LIMIT and any(network in limited for network in networks)
    if bounded:
        asked = sum((found if isinstance(found := limited[network], int) else len(found)) if network in limited
                    else max(network.num_addresses - 2, 0) for network in networks)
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
        hosts.update(host for host in candidates if host not in own and host in network and _private(host))
    return sorted((str(host) for host in hosts), key=lambda value: tuple(map(int, value.split(".")))), "ok", bounded


def sweep_targets(adapters: Iterable[Mapping[str, Any]],
                  scope: Mapping[IPv4Network, Sequence[Any] | int] | None = None) -> tuple[list[str], str]:
    """The addresses a sweep resolves, and why there are none when the list is empty."""
    targets, state, _ = sweep_plan(adapters, scope)
    return targets, state


async def resolve_addresses(targets: Sequence[str]) -> int:
    """Make the host resolve each address: one empty datagram, sent in small bursts.

    Returns how many datagrams the network stack accepted. The answers are not read here:
    they land in the host's ARP table, which the inventory already reads.
    """
    sent = 0
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setblocking(False)
        for index, target in enumerate(targets):
            try:
                sock.sendto(b"", (target, SWEEP_PORT))
                sent += 1
            except OSError:
                # A full queue or an unreachable network: the next sweep tries again.
                pass
            if index % 32 == 31:
                await asyncio.sleep(0.05)
    # Leave the neighbours time to answer before the table is read.
    await asyncio.sleep(1.5)
    return sent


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
                found.append({"ip": str(address), "name": str(row.get("name") or "")})
    return sorted(found, key=lambda item: item["ip"])
