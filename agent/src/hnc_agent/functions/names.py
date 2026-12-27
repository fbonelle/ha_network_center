"""The names of the devices, asked of each one once a day unless set otherwise: NetBIOS, SNMP and reverse DNS (``probes/``).

Only a device the kernel resolved on a private network of the host is asked, at the address it
answered from. As often, each address of these networks gets one empty packet, as in a sweep,
so that the kernel knows who is there whatever the other functions do. Reverse DNS is asked of
the router of that network, for what it knows itself.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from ipaddress import IPv4Network

from ..core.clock import Clock
from ..core.function import Function, Unavailable
from ..core.host import Host, Neighbour
from ..core.settings import Settings
from ..probes.asking import MAX_PER_READING, ask_all
from ..probes.dns_names import reverse_names
from ..probes.netbios import netbios_name
from ..probes.snmp import SnmpReader
from ..probes.sweep import resolve_addresses, whole_networks
from .finds import Finds, text

_LOGGER = logging.getLogger(__name__)
# How often the devices not asked lately are looked for, and how recently one must have answered to be there.
LOOK_EVERY, THERE_FOR = 300.0, 600.0


class Names(Function):
    """What devices answer when they are asked who they are."""

    key = "names"

    def __init__(self, clock: Clock, changed: Callable[[], None], read_host: Callable[[], Awaitable[Host]],
                 read_neighbours: Callable[[], Awaitable[list[Neighbour]]]) -> None:
        self._time = clock
        self._read_host = read_host
        self._read_neighbours = read_neighbours
        self._finds = Finds(clock, changed)
        self._every: float = Settings().ask_every
        # When each device was last asked, by its MAC address.
        self._asked: dict[str, float] = {}

    async def check(self) -> None:
        """Asking takes a private network."""
        if not (await self._read_host()).networks:
            raise Unavailable("no_network")

    async def run(self, working: Callable[[], None]) -> None:
        """Ask the devices not asked lately, fifty at most at a time."""
        snmp = SnmpReader()
        try:
            await snmp.ready(asyncio.to_thread)
            working()
            woken: float | None = None
            while True:
                if woken is None or self._time.now() - woken >= self._every:
                    woken = self._time.now()
                    await self._wake()
                await self._ask(snmp)
                await asyncio.sleep(LOOK_EVERY)
        finally:
            snmp.close()

    async def _wake(self) -> None:
        """Make the kernel resolve who is there; networks too large for a sweep are left as the kernel knows them."""
        networks = (await self._read_host()).networks
        await resolve_addresses(whole_networks({network.address.network for network in networks}, {network.address.ip for network in networks})[0])

    async def _ask(self, snmp: SnmpReader) -> None:
        """Ask each device that is there and was not asked lately, by each way at once."""
        host, now = await self._read_host(), self._time.now()
        own = {str(network.address.ip) for network in host.networks}
        self._asked = {mac: at for mac, at in self._asked.items() if now - at < self._every}
        there = {item.mac: item.ip for item in await self._read_neighbours()
                 if item.age <= THERE_FOR and item.ip not in own and host.holds(item.ip) is not None}
        due = [(mac, ip) for mac, ip in sorted(there.items()) if mac not in self._asked][:MAX_PER_READING]
        if not due:
            return
        self._asked |= {mac: now for mac, _ip in due}
        (netbios, _), (declared, _), dns = await asyncio.gather(ask_all(due, netbios_name), ask_all(due, snmp.identity), self._reverse(host, due))
        for mac, ip in due:
            told = declared.get(mac) or {}
            facts = {"netbios": text(netbios.get(mac)), "dns": text(dns.get(mac)), "snmp": text(told.get("name")),
                     "description": text(told.get("description")), "manufacturer": text(told.get("manufacturer")), "model": text(told.get("model"))}
            if any(facts.values()):
                self._finds.see(ip, facts, mac=mac)
        _LOGGER.debug("Devices asked who they are: asked=%d named=%d", len(due), sum(1 for _mac, ip in due if self._finds.known(ip)))

    async def _reverse(self, host: Host, due: list[tuple[str, str]]) -> dict[str, str | None]:
        """What the router of each network knows of the devices on it."""
        found: dict[str, str | None] = {}
        for network in host.networks:
            if network.router is not None:
                found |= (await reverse_names(network.router, [(mac, ip) for mac, ip in due if host.holds(ip) is network]))[0]
        return found

    def tune(self, settings: Settings) -> None:
        """How often each device is asked; one that is due is asked at the next look."""
        self._every = settings.ask_every

    def report(self) -> dict[str, object]:
        """How often each device is asked, and how many said something."""
        return {"every": round(self._every), "count": len(self._finds)}

    def found(self) -> dict[str, object] | None:
        """Every device that said something of itself."""
        return {"devices": self._finds.devices()}

    def forget(self, macs: frozenset[str]) -> None:
        """Erase devices: each is asked again as soon as it is seen."""
        self._finds.forget(macs)
        self._asked = {mac: at for mac, at in self._asked.items() if mac not in macs}

    def leave(self, kept: tuple[IPv4Network, ...]) -> None:
        """Erase what was found on a network the host left."""
        self._finds.leave(kept)
        self._asked.clear()
