"""UPnP: boxes, televisions and loudspeakers, with the maker and the model they declare.

The function listens to their announcements (SSDP). Once a day, unless set otherwise, it also asks
who is there, twice, since one packet is easily lost on Wi-Fi, and reads the description each
device names, no more often. That page is read from the device that announced it only: at its own private address,
without following it anywhere else.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from ipaddress import IPv4Network
from typing import Any
from urllib.parse import urlsplit

from defusedxml import ElementTree
from aiohttp import ClientError, ClientSession, ClientTimeout, DummyCookieJar
from async_upnp_client.const import SsdpSource
from async_upnp_client.ssdp_listener import SsdpDevice, SsdpListener

from ..core.clock import Clock
from ..core.host import Host, Neighbour
from ..probes.announced import upnp_facts
from .finder import Announcements
from .finds import keep_named, said

_LOGGER = logging.getLogger(__name__)
# How many times it asks who is there, and how far apart: a device may take four seconds to answer (MX).
TIMES_ASKED, ASKED_AGAIN_AFTER = 2, 5.0
# How often the devices that announced themselves are given their MAC address.
LOOK_EVERY = 300.0
ROOT_DEVICES, ROUTER = "upnp:rootdevice", "InternetGatewayDevice"
# How long a device may take to give its description, how large it may be, and how many wait to be read.
DESCRIPTION_WAIT, DESCRIPTION_LIMIT, WAITING_LIMIT = 5.0, 262_144, 128
# How many descriptions one device may have.
PAGES_LIMIT = 16


class Upnp(Announcements):
    """What devices announce over UPnP."""

    key = "upnp"

    def __init__(self, clock: Clock, changed: Callable[[], None], read_host: Callable[[], Awaitable[Host]],
                 read_neighbours: Callable[[], Awaitable[list[Neighbour]]]) -> None:
        super().__init__(clock, changed, read_host, read_neighbours)
        # When each description was last asked for, and those that wait to be.
        self._read: dict[str, float] = {}
        self._waiting: asyncio.Queue[tuple[str, str]] = asyncio.Queue(WAITING_LIMIT)

    async def run(self, working: Callable[[], None]) -> None:
        """Listen on every private network, ask now and then, and read the descriptions one after the other."""
        self._asked = None
        listeners = [SsdpListener(callback=self._hear, source=(str(ip), 0), search_target=ROOT_DEVICES)
                     for ip in sorted({network.address.ip for network in self._host.networks})]
        started: list[SsdpListener] = []
        try:
            for listener in listeners:
                started.append(listener)
                await listener.async_start()
            working()
            async with asyncio.TaskGroup() as group:
                group.create_task(self._ask(listeners))
                group.create_task(self._describe())
                group.create_task(keep_named(self._finds, self._read_neighbours, LOOK_EVERY))
        finally:
            for listener in started:
                await listener.async_stop()

    async def _ask(self, listeners: list[SsdpListener]) -> None:
        while True:
            for _ in range(TIMES_ASKED):
                for listener in listeners:
                    await listener.async_search()
                await asyncio.sleep(ASKED_AGAIN_AFTER)
            await self._wait_to_ask_again()

    def _hear(self, device: SsdpDevice, kind: str, source: SsdpSource) -> None:
        """A device announced itself: its description is read, unless it was lately or names another host."""
        sender, location = device.combined_headers(kind).get("_host"), device.location
        if source is SsdpSource.ADVERTISEMENT_BYEBYE or not isinstance(sender, str) or self._host.holds(sender) is None:
            return
        self._finds.see(sender, {})
        now, every = self._time.now(), self._pace.every
        if not location or not _own_page(location, sender) or (location in self._read and now - self._read[location] < every):
            return
        if not self._waiting.full():
            self._read = {page: at for page, at in self._read.items() if now - at < every} | {location: now}
            self._waiting.put_nowait((sender, location))

    async def _describe(self) -> None:
        """Read each description that waits."""
        async with ClientSession(timeout=ClientTimeout(total=DESCRIPTION_WAIT), cookie_jar=DummyCookieJar(), trust_env=False) as session:
            while True:
                sender, location = await self._waiting.get()
                try:
                    facts = await _description(session, location)
                except (ClientError, OSError, TimeoutError, ValueError, SyntaxError, RecursionError) as err:
                    _LOGGER.debug("A UPnP description could not be read: error=%s", type(err).__name__)
                    continue
                # Named first: another device may have taken the address since the last page was read.
                self._finds.name_macs(await self._read_neighbours())
                self._finds.see(sender, {field: said(value) for field, value in self._whole(sender, location, facts).items()})

    def _whole(self, sender: str, location: str, facts: dict[str, str]) -> dict[str, str]:
        """What a device says of itself once a page of it was read: a box has several, one per service it offers.

        The same page speaks for it whatever the order they are read in: one that gives a model first,
        then the one of the router itself, then the first by its address. What that page leaves out is erased.
        """
        # A page it no longer names is given up.
        pages = self._finds.hear(sender, {location: facts}, 2 * self._pace.every, PAGES_LIMIT)
        chosen = min(pages, key=lambda page: ("model" not in pages[page], pages[page].get("type") != ROUTER, page))
        return {field: pages[chosen].get(field, "") for field in ("type", "name", "manufacturer", "model")}

    def leave(self, kept: tuple[IPv4Network, ...]) -> None:
        """The descriptions of a network the host left are read again."""
        super().leave(kept)
        self._read.clear()
        # The pages that wait are those of devices of that network.
        while not self._waiting.empty():
            self._waiting.get_nowait()


def _own_page(location: str, sender: str) -> bool:
    """Whether a page is one of the device that names it: a plain address of its own, and nothing else."""
    try:
        page = urlsplit(location)
        return page.scheme == "http" and page.hostname == sender and page.username is None and (page.port or 80) > 0
    except ValueError:
        return False


async def _description(session: ClientSession, location: str) -> dict[str, str]:
    """The facts of one description; ValueError when it is none, or is too large."""
    async with session.get(location, allow_redirects=False) as answer:
        if answer.status != 200:
            raise ValueError("no description")
        page = await answer.content.read(DESCRIPTION_LIMIT + 1)
        while len(page) <= DESCRIPTION_LIMIT and (more := await answer.content.read(DESCRIPTION_LIMIT + 1 - len(page))):
            page += more
    if len(page) > DESCRIPTION_LIMIT:
        raise ValueError("too large")
    device: Any = ElementTree.fromstring(page).find("{*}device")
    if device is None:
        raise ValueError("no device")
    return upnp_facts({field: device.findtext("{*}" + field) for field in ("deviceType", "manufacturer", "modelName", "friendlyName")})
