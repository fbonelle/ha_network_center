"""Bonjour (mDNS): the names and the services devices announce to their network.

The function listens. Once a day, unless set otherwise, it also asks which kinds of service there
are, then who offers each; both questions are sent twice, since one packet is easily lost on
Wi-Fi. What a device announces is kept once the kernel says who holds its address, since an address
changes hands: a device heard at an address the kernel does not know gets one empty packet, so that
its MAC address is known. It announces nothing and answers nobody.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from ipaddress import IPv4Network
from typing import Any

from zeroconf import DNSAddress, DNSOutgoing, DNSPointer, DNSQuestion, DNSService, DNSText, IPVersion, RecordUpdate, RecordUpdateListener, Zeroconf
from zeroconf.asyncio import AsyncZeroconf

from ..core.clock import Clock
from ..core.function import Function, Unavailable
from ..core.host import Host, Neighbour
from ..core.pace import Pace
from ..core.settings import Settings
from ..probes.announced import announced_facts, announced_host
from .finds import SERVICES_LIMIT, Finds, holders, keep_named, said, text

_LOGGER = logging.getLogger(__name__)
TIMES_ASKED = 2
# How often the devices that announced themselves are given their MAC address.
LOOK_EVERY = 300.0
# How long the kinds of service are given to come before each is asked who offers it.
KINDS_AFTER = 5.0
KINDS_LIMIT = 64
# How many host names and services of one device are kept.
ANNOUNCED_LIMIT = 64
# How long the packets of one announcement are given to come before what they say is kept, in seconds: a device
# says it twice, a second apart, and the answers to one question come spread over that time.
HEARD_AFTER = 1.0
# The question every responder answers with the kinds of service it offers (RFC 6763, §9).
_KINDS = "_services._dns-sd._udp.local."
_QUERY, _PTR, _IN = 0x0000, 12, 1


class _Heard(RecordUpdateListener):
    """Tells which hosts said something, once what they said can be read."""

    def __init__(self, cache: Any, tell: Callable[[str], None]) -> None:
        self._cache = cache
        self._tell = tell
        self._hosts: set[str] = set()

    def async_update_records(self, zc: Zeroconf, now: float, records: list[RecordUpdate]) -> None:
        """Note the hosts a packet is about."""
        for update in records:
            record = update.new
            if isinstance(record, DNSAddress):
                self._hosts.add(record.name)
            elif isinstance(record, DNSService):
                self._hosts.add(record.server)
            elif isinstance(record, DNSText):
                self._hosts.update(entry.server for entry in self._cache.async_entries_with_name(record.name) if isinstance(entry, DNSService))

    def async_update_records_complete(self) -> None:
        """The packet is in the cache: read what it changed."""
        hosts, self._hosts = self._hosts, set()
        for host in hosts:
            self._tell(host)


class Bonjour(Function):
    """What devices announce over mDNS."""

    key = "mdns"

    def __init__(self, clock: Clock, changed: Callable[[], None], read_host: Callable[[], Awaitable[Host]],
                 read_neighbours: Callable[[], Awaitable[list[Neighbour]]]) -> None:
        self._time = clock
        self._read_host = read_host
        self._read_neighbours = read_neighbours
        self._finds = Finds(clock, changed)
        self._pace = Pace(Settings().ask_every)
        self._host = Host(None, None, (), frozenset())
        # When it last asked, on the clock of the delays.
        self._asked: float | None = None
        # The hosts that said something since what was heard was last kept.
        self._hosts: set[str] = set()
        self._heard = asyncio.Event()

    async def check(self) -> None:
        """Listening takes a private network."""
        self._host = await self._read_host()
        if not self._host.networks:
            raise Unavailable("no_network")

    async def run(self, working: Callable[[], None]) -> None:
        """Listen on every private network, and ask now and then."""
        self._asked = None
        self._hosts = set()
        self._heard.clear()
        joined = AsyncZeroconf(interfaces=sorted({str(network.address.ip) for network in self._host.networks}), ip_version=IPVersion.V4Only)
        try:
            await joined.zeroconf.async_wait_for_start()
            cache = joined.zeroconf.cache
            joined.zeroconf.async_add_listener(_Heard(cache, self._hear), None)
            working()
            async with asyncio.TaskGroup() as group:
                group.create_task(self._ask_again(joined.zeroconf))
                group.create_task(self._keep(cache))
                group.create_task(keep_named(self._finds, self._read_neighbours, LOOK_EVERY))
        finally:
            await joined.async_close()

    async def _ask_again(self, joined: Zeroconf) -> None:
        while True:
            for _ in range(TIMES_ASKED):
                await self._ask(joined)
            self._asked = self._time.now()
            self._finds.say()
            await self._pace.wait()

    async def _ask(self, joined: Zeroconf) -> None:
        """Ask which kinds of service there are, then who offers each one that was heard."""
        joined.async_send(_question([_KINDS]))
        await asyncio.sleep(KINDS_AFTER)
        kinds = sorted({record.alias for record in joined.cache.async_entries_with_name(_KINDS) if isinstance(record, DNSPointer)})[:KINDS_LIMIT]
        if kinds:
            joined.async_send(_question(kinds))
        _LOGGER.debug("Asked over mDNS: kinds=%d", len(kinds))

    def _hear(self, host: str) -> None:
        """A host said something: it is kept once the kernel says who holds its addresses."""
        self._hosts.add(host)
        self._heard.set()

    async def _keep(self, cache: Any) -> None:
        """Keep what is heard, the packets of one announcement being read together."""
        while True:
            await self._heard.wait()
            await asyncio.sleep(HEARD_AFTER)
            await self._keep_heard(cache)

    async def _keep_heard(self, cache: Any) -> None:
        """Keep what the hosts announced, at each address of a network of the agent they say is their own.

        What is announced comes from an address, and Network Center knows a device by its MAC address: the two
        are joined once the kernel says who holds the address now. Without that, what a newcomer announces at
        an address another device left would be told as that device's.
        """
        self._heard.clear()
        hosts, self._hosts = self._hosts, set()
        heard_at = self._time.now()
        heard: dict[str, list[dict[str, Any]]] = {}
        for host in sorted(hosts):
            addresses, announced = announced_host(cache, host)
            for ip in addresses:
                if self._host.holds(ip) is not None:
                    heard.setdefault(ip, []).append(announced)
        if not heard:
            return
        # The host has no neighbour at its own addresses: what it announces itself is kept as it was.
        own = {str(network.address.ip) for network in self._host.networks}
        held = await holders(set(heard) - own, self._read_neighbours)
        left = 0
        for ip, voices in heard.items():
            mac = held.get(ip)
            if mac is None and ip not in own and "mac" in (self._finds.known(ip) or {}):
                # Nobody answers at the address of a device known by its MAC address: nothing says that it still
                # holds it, and what was heard there is nobody's.
                left += 1
                continue
            age = self._time.now() - heard_at
            # Named first: nothing another device left at this address is its own.
            self._finds.see(ip, {}, age, mac=mac)
            facts: dict[str, Any] = {}
            for announced in voices:
                # An announcement holds for two minutes, and the programs of a device do not speak together: what one of
                # them said is kept until the device was asked twice without hearing it again.
                facts = announced_facts(self._finds.hear(ip, announced, 2 * self._pace.every, ANNOUNCED_LIMIT))
            self._finds.see(ip, {"name": text(facts.get("name")), "model": said(facts.get("model")), "manufacturer": text(facts.get("manufacturer")),
                                 "services": facts.get("services", [])[:SERVICES_LIMIT]}, age, mac=mac)
        if left:
            _LOGGER.debug("Heard at addresses nobody answers at, and left aside: count=%d", left)

    def tune(self, settings: Settings) -> None:
        """How often to ask."""
        self._pace.change(settings.ask_every)

    def report(self) -> dict[str, object]:
        """How often and when it asks, and how many devices announce themselves."""
        done = {} if self._asked is None else {"at": round(self._time.wall(self._asked))}
        return {"every": round(self._pace.every), **done, "count": len(self._finds)}

    def found(self) -> dict[str, object] | None:
        """Every device that announced itself, with its name and its services."""
        return {"devices": self._finds.devices()}

    def forget(self, macs: frozenset[str]) -> None:
        """Erase devices: one that announces itself again is heard again."""
        self._finds.forget(macs)

    def leave(self, kept: tuple[IPv4Network, ...]) -> None:
        """Erase what was found on a network the host left."""
        self._finds.leave(kept)


def _question(names: list[str]) -> DNSOutgoing:
    """One question for each name: who points to it."""
    packet = DNSOutgoing(_QUERY)
    for name in names:
        packet.add_question(DNSQuestion(name, _PTR, _IN))
    return packet
