"""The host the agent runs on, as its kernel describes it: its interfaces, its networks, its routers.

Read through netlink (pyroute2), which asks the kernel and nobody on the network. Only the
private IPv4 networks the host is attached to count, container networks left out.
"""

from __future__ import annotations

import asyncio
import re
import socket
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from ipaddress import IPv4Address, IPv4Interface
from typing import Any

from pyroute2 import IPRoute

from ..probes.networks import is_container_interface, is_private

_MAC = re.compile(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}")
NOBODY = "00:00:00:00:00:00"
# A neighbour the kernel resolved: it is there, or was a moment ago (REACHABLE, STALE, DELAY, PROBE).
_RESOLVED = 0x02 | 0x04 | 0x08 | 0x10
# The kernel counts the age of a neighbour in hundredths of a second (USER_HZ).
_TICKS = 100


@dataclass(frozen=True, slots=True)
class Network:
    """One private IPv4 network the host is attached to."""

    interface: str
    mac: str
    address: IPv4Interface
    # The router of this network, and its MAC address once the host spoke to it.
    router: str | None = None
    router_mac: str | None = None


@dataclass(frozen=True, slots=True)
class Host:
    """What the kernel says of the host at one moment."""

    # The interface that carries the default route, else the first one that has an address.
    uplink: str | None
    uplink_mac: str | None
    networks: tuple[Network, ...]
    # The interfaces that hold an address, private or not: none of them can be taken for the Wi-Fi listener.
    addressed: frozenset[str]

    def holds(self, address: str) -> Network | None:
        """The network of the host an address belongs to; None when it belongs to none of them, or is not private.

        A network set too wide reaches beyond the private blocks: nothing there is asked nor read.
        """
        try:
            wanted = IPv4Address(address)
        except ValueError:
            return None
        if not is_private(wanted):
            return None
        return next((network for network in self.networks if wanted in network.address.network), None)


@dataclass(frozen=True, slots=True)
class Neighbour:
    """An address the kernel resolved, and how long ago the device last confirmed it, in seconds."""

    mac: str
    ip: str
    age: float


def describe(links: Iterable[Mapping[str, Any]], addresses: Iterable[Mapping[str, Any]], routes: Iterable[Mapping[str, Any]],
             neighbours: Iterable[Mapping[str, Any]]) -> Host:
    """Read the answers of the kernel; what it does not say is left out."""
    names = {int(link["index"]): (str(link.get("ifname") or ""), str(link.get("address") or "").lower()) for link in links}
    routers = {int(route["oif"]): str(route["gateway"]) for route in routes if route.get("gateway") and route.get("oif") is not None}
    resolved = {str(item["dst"]): str(item["lladdr"]).lower() for item in neighbours if item.get("dst") and item.get("lladdr")}
    networks, addressed, uplink = [], set(), next(iter(routers), None)
    for item in addresses:
        name, mac = names.get(int(item["index"]), ("", ""))
        if not name or is_container_interface(name):
            continue
        addressed.add(name)
        try:
            found = IPv4Interface(f"{item['address']}/{item['prefixlen']}")
        except (KeyError, ValueError):
            continue
        if uplink is None and _MAC.fullmatch(mac) and mac != NOBODY:
            uplink = int(item["index"])
        if is_private(found.ip) and _MAC.fullmatch(mac):
            router = routers.get(int(item["index"]))
            # A router outside the network is reached through a tunnel or a point to point link; one that is not private is asked nothing.
            if router is not None and (IPv4Address(router) not in found.network or not is_private(router)):
                router = None
            networks.append(Network(name, mac, found, router, resolved.get(router) if router else None))
    name, mac = names.get(uplink, ("", "")) if uplink is not None else ("", "")
    return Host(name or None, mac if _MAC.fullmatch(mac) and mac != NOBODY else None, tuple(networks), frozenset(addressed))


def _flat(message: Any) -> dict[str, Any]:
    """A netlink message as a plain mapping: its fields, then its attributes under short names."""
    found = {key: message[key] for key in ("index", "prefixlen", "state") if key in message}
    for attribute, name in (("IFLA_IFNAME", "ifname"), ("IFLA_ADDRESS", "address"), ("IFA_ADDRESS", "address"), ("IFA_LOCAL", "address"),
                            ("RTA_GATEWAY", "gateway"), ("RTA_OIF", "oif"), ("NDA_DST", "dst"), ("NDA_LLADDR", "lladdr"), ("NDA_CACHEINFO", "cacheinfo")):
        if (value := message.get_attr(attribute)) is not None:
            found[name] = value
    if "ifindex" in message:
        found["index"] = message["ifindex"]
    return found


def neighbours(messages: Iterable[Mapping[str, Any]]) -> list[Neighbour]:
    """The neighbours the kernel resolved, on the interfaces of the home; those it failed to reach are left out."""
    found = []
    for item in messages:
        mac = str(item.get("lladdr") or "").lower()
        if int(item.get("state") or 0) & _RESOLVED and _MAC.fullmatch(mac) and mac != NOBODY and not int(mac[:2], 16) & 1 and item.get("dst"):
            confirmed = (item.get("cacheinfo") or {}).get("ndm_confirmed")
            found.append(Neighbour(mac, str(item["dst"]), confirmed / _TICKS if isinstance(confirmed, int) else 0.0))
    return found


def _read() -> Host:
    with IPRoute() as kernel:
        resolved = [item for item in map(_flat, kernel.get_neighbours(family=socket.AF_INET)) if int(item.get("state") or 0) & _RESOLVED]
        return describe(map(_flat, kernel.get_links()), map(_flat, kernel.get_addr(family=socket.AF_INET)),
                        map(_flat, kernel.get_default_routes(family=socket.AF_INET)), resolved)


def _read_neighbours() -> list[Neighbour]:
    with IPRoute() as kernel:
        return neighbours(map(_flat, kernel.get_neighbours(family=socket.AF_INET)))


async def read_host() -> Host:
    """Ask the kernel, in a thread: netlink answers at once, and never holds the loop."""
    return await asyncio.to_thread(_read)


async def read_neighbours() -> list[Neighbour]:
    """Ask the kernel which addresses it resolved around the host, in a thread."""
    return await asyncio.to_thread(_read_neighbours)
