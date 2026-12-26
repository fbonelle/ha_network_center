"""The networks the host is on, told apart from one reading to the next.

A host is moved: another cable, another room, another home. Two homes often use the same
addresses, so a network is known by its range and by the MAC address of its router. What was
found on a network the host left is not there any more, and is never told as standing on the next.
"""

from __future__ import annotations

from dataclasses import dataclass
from ipaddress import IPv4Network

from .host import Host


@dataclass(frozen=True, slots=True)
class Change:
    """What a reading of the host changed."""

    # Whether an address or an interface is no longer the same, or a network was left.
    moved: bool
    # The networks the host is still on, once it left another one; None when it left none.
    kept: tuple[IPv4Network, ...] | None = None


class Networks:
    """The networks the host was on at the last reading."""

    def __init__(self) -> None:
        self._addresses: set[tuple[str, str]] = set()
        # The networks of the last reading that had one, each with its router once it was heard. A host
        # without a network for a while, its cable out, has left none: the next reading that has one tells.
        self._routers: dict[IPv4Network, str | None] = {}

    def read(self, host: Host) -> Change:
        """Compare a reading with the one before it."""
        addresses = {(network.interface, str(network.address)) for network in host.networks}
        same_place, self._addresses = addresses == self._addresses, addresses
        if not host.networks:
            return Change(not same_place)
        heard: dict[IPv4Network, str | None] = {}
        for network in host.networks:
            heard[network.address.network] = heard.get(network.address.network) or network.router_mac
        kept = {held: router for held, router in self._routers.items() if held in heard and (None in (router, heard[held]) or router == heard[held])}
        left = len(kept) < len(self._routers)
        self._routers = {held: router or kept.get(held) for held, router in heard.items()}
        return Change(left or not same_place, tuple(kept) if left else None)
