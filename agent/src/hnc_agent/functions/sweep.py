"""The address sweep: who is on the networks of the host, with each device's IP and MAC address.

Every five minutes unless set otherwise, one empty packet goes to each address of the private networks the host is
attached to, 510 at most (``probes/sweep.py``). The kernel resolves each one, and its neighbour
table says who answered, and when.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from ipaddress import IPv4Network

from ..core.clock import Clock
from ..core.function import Function, Unavailable
from ..core.host import Host, Neighbour
from ..core.logs import span
from ..core.pace import Pace
from ..core.settings import Settings
from ..probes.sweep import resolve_addresses, whole_networks
from .finds import Finds

_LOGGER = logging.getLogger(__name__)
# A neighbour the kernel knew already is asked again five seconds after the packet (delay_first_probe_time),
# three times one second apart: the table says who is there once that has passed.
CONFIRMED_AFTER = 7.0
# One the kernel has just heard is not asked again: it holds it as reachable for 45 seconds at most
# (1.5 times base_reachable_time). Those the host speaks with all the time, its router first, are among them.
HELD_AS_REACHABLE = 45.0


class Sweep(Function):
    """The sweep, and the devices that answered."""

    key = "sweep"

    def __init__(self, clock: Clock, changed: Callable[[], None], read_host: Callable[[], Awaitable[Host]],
                 read_neighbours: Callable[[], Awaitable[list[Neighbour]]]) -> None:
        self._time = clock
        self._read_host = read_host
        self._read_neighbours = read_neighbours
        self._finds = Finds(clock, changed)
        self._pace = Pace(Settings().sweep_every)
        # When the last sweep ended, on the clock of the delays, and how many devices answered it.
        self._swept: float | None = None
        self._answered = 0

    async def _targets(self) -> tuple[list[str], Host]:
        host = await self._read_host()
        targets, state = whole_networks({network.address.network for network in host.networks}, {network.address.ip for network in host.networks})
        if state != "ok" or not targets:
            raise Unavailable(state if state != "ok" else "no_network")
        return targets, host

    async def check(self) -> None:
        """A sweep takes a private network, and networks small enough."""
        await self._targets()

    async def run(self, working: Callable[[], None]) -> None:
        """Sweep again and again."""
        working()
        while True:
            await self._sweep()
            await self._pace.wait()

    async def _sweep(self) -> None:
        """Ask every address once, and read who answered."""
        targets, host = await self._targets()
        started = self._time.now()
        sent = await resolve_addresses(targets)
        await asyncio.sleep(CONFIRMED_AFTER)
        now, answered = self._time.now(), 0
        for item in await self._read_neighbours():
            # Confirmed since the sweep began, or so shortly before that the kernel had no reason to ask: it is
            # there. Anything older is no news.
            if item.age <= now - started + HELD_AS_REACHABLE and host.holds(item.ip) is not None:
                answered += 1
                self._finds.see(item.ip, {}, item.age, mac=item.mac)
        self._swept, self._answered = now, answered
        # Who is there rests on these times: they are told with each sweep, whatever was told meanwhile.
        self._finds.say()
        _LOGGER.debug("Sweep done: asked=%d sent=%d answered=%d in %s", len(targets), sent, answered, span(now - started))

    def tune(self, settings: Settings) -> None:
        """How often to sweep."""
        self._pace.change(settings.sweep_every)

    def report(self) -> dict[str, object]:
        """How often it asks, and what the last sweep found."""
        done = {} if self._swept is None else {"at": round(self._time.wall(self._swept)), "count": self._answered}
        return {"every": round(self._pace.every), **done}

    def found(self) -> dict[str, object] | None:
        """Every device that answered a sweep, with when it last did."""
        return {"devices": self._finds.devices()}

    def forget(self, macs: frozenset[str]) -> None:
        """Erase devices: the next sweep finds those that are still there."""
        self._finds.forget(macs)

    def leave(self, kept: tuple[IPv4Network, ...]) -> None:
        """Erase what was found on a network the host left."""
        self._finds.leave(kept)
