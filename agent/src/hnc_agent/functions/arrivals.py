"""The arrivals: a device that joins the network asks for an address (DHCP), and is seen at once.

The function only listens, on the port of the DHCP servers (67), to the requests every device
sends to the whole network. It answers none and hands out nothing.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from ipaddress import IPv4Network
from typing import Any

from pyroute2.dhcp.dhcp4socket import AsyncDHCP4Socket

from ..core.clock import Clock
from ..core.function import Function, Unavailable
from ..core.host import Host
from ..core.rights import NET_RAW, holds
from .finds import Finds, text

_LOGGER = logging.getLogger(__name__)
SERVER_PORT = 67
# The two messages of a device that wants an address: what it looks for, and what it takes.
_LOOKING, _TAKING = "DISCOVER", "REQUEST"
# After this many messages in a row that cannot be read, the socket is opened again.
UNREADABLE_LIMIT = 100


class Arrivals(Function):
    """The devices that asked for an address."""

    key = "dhcp"

    def __init__(self, clock: Clock, changed: Callable[[], None], read_host: Callable[[], Awaitable[Host]],
                 open_socket: Callable[[str], Any] = lambda interface: AsyncDHCP4Socket(interface, port=SERVER_PORT)) -> None:
        self._read_host = read_host
        self._host = Host(None, None, (), frozenset())
        self._open = open_socket
        self._finds = Finds(clock, changed)

    async def check(self) -> None:
        """Listening takes a private network, and the right to read what goes by on it."""
        self._host = await self._read_host()
        if not self._host.networks:
            raise Unavailable("no_network")
        if not holds(NET_RAW):
            raise Unavailable("no_rights")

    async def run(self, working: Callable[[], None]) -> None:
        """Listen on each interface of the host that has a private network."""
        interfaces = sorted({network.interface for network in self._host.networks})
        async with asyncio.TaskGroup() as group:
            for interface in interfaces:
                group.create_task(self._listen(interface))
            working()

    async def _listen(self, interface: str) -> None:
        """Read the requests of one network, one after the other."""
        unreadable = 0
        async with self._open(interface) as sock:
            while unreadable < UNREADABLE_LIMIT:
                try:
                    self._hear(await sock.get())
                    unreadable = 0
                except (ValueError, KeyError, TypeError, IndexError, AttributeError) as err:
                    # Whatever a device sends on this port: one message that cannot be read is left aside.
                    unreadable += 1
                    _LOGGER.debug("A DHCP message could not be read: error=%s", type(err).__name__)
                    await asyncio.sleep(0)
        raise RuntimeError("too many DHCP messages that cannot be read")

    def _hear(self, message: Any) -> None:
        """Keep what a device said of itself when it asked for an address."""
        if (kind := message.message_type.name) not in (_LOOKING, _TAKING):
            return
        options, mac = message.dhcp["options"], str(message.dhcp["chaddr"]).lower()[:17]
        if len(mac) != 17 or int(mac[:2], 16) & 1:
            return
        # A device that looks for an address names the one it would like, and one that comes from
        # another network asks for the one it had there: neither is its own. It is then told by its
        # MAC address alone.
        ip = str(options.get("requested_ip") or message.dhcp["ciaddr"] or "") if kind == _TAKING else ""
        held = ip if self._host.holds(ip) is not None else mac
        self._finds.see(held, {
            "hostname": text(_decoded(options.get("host_name"))), "vendor": text(_decoded(options.get("vendor_id")))}, mac=mac)
        self._finds.only_at(held, mac)

    def report(self) -> dict[str, object]:
        """How many devices asked for an address lately."""
        return {"count": len(self._finds)}

    def found(self) -> dict[str, object] | None:
        """Every device that asked for an address, with the name it gave."""
        return {"devices": self._finds.devices()}

    def forget(self, macs: frozenset[str]) -> None:
        """Erase devices: one that asks for an address again is seen again."""
        self._finds.forget(macs)

    def leave(self, kept: tuple[IPv4Network, ...]) -> None:
        """Erase what was found on a network the host left."""
        self._finds.leave(kept)


def _decoded(value: Any) -> str | None:
    """A text option, whatever the library gives it as."""
    return value.decode("utf-8", "replace") if isinstance(value, (bytes, bytearray)) else value if isinstance(value, str) else None
