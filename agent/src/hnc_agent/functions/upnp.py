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
from ..core.function import Function, Unavailable
from ..core.host import Host, Neighbour
from ..core.pace import Pace
from ..core.settings import Settings
from ..probes.announced import upnp_facts
from .finds import Finds, keep_named, said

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


class Upnp(Function):
    """What devices announce over UPnP."""

    key = "upnp"

    def __init__(self, clock: Clock, changed: Callable[[], None], read_host: Callable[[], Awaitable[Host]],
                 read_neighbours: Callable[[], Awaitable[list[Neighbour]]]) -> None:
        self._time = clock
        self._read_host = read_host
        self._read_neighbours = read_neighbours
        self._finds = Finds(clock, changed)
        self._pace = Pace(Settings().ask_every)
        self._host = Host(None, None, (), frozenset())
        # When each description was last asked for, and those that wait to be.
        self._read: dict[str, float] = {}
        # What each page of a device said, and when it was read, by the address of the device; its MAC address says that it is still that one.
        self._pages: dict[str, tuple[str | None, dict[str, tuple[dict[str, str], float]]]] = {}
        # When it last asked, on the clock of the delays.
        self._asked: float | None = None
        self._waiting: asyncio.Queue[tuple[str, str]] = asyncio.Queue(WAITING_LIMIT)

    async def check(self) -> None:
        """Listening takes a private network."""
        self._host = await self._read_host()
        if not self._host.networks:
            raise Unavailable("no_network")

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
            self._asked = self._time.now()
            self._finds.say()
            await self._pace.wait()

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
        now, mac = self._time.now(), (self._finds.known(sender) or {}).get("mac")
        held, pages = self._pages.get(sender, (mac, {}))
        if held is not None and held != mac:
            pages = {}
        self._pages = {ip: kept for ip, kept in self._pages.items() if self._finds.known(ip) is not None} | {sender: (mac, pages)}
        pages[location] = (facts, now)
        # A page it no longer names is given up; the oldest one leaves beyond the limit.
        for page in [page for page, (_facts, at) in pages.items() if now - at > 2 * self._pace.every]:
            del pages[page]
        while len(pages) > PAGES_LIMIT:
            del pages[min(pages, key=lambda page: pages[page][1])]
        chosen = min(pages, key=lambda page: ("model" not in pages[page][0], pages[page][0].get("type") != ROUTER, page))
        return {field: pages[chosen][0].get(field, "") for field in ("type", "name", "manufacturer", "model")}

    def tune(self, settings: Settings) -> None:
        """How often to ask, and to read a description again."""
        self._pace.change(settings.ask_every)

    def report(self) -> dict[str, object]:
        """How often and when it asks, and how many devices announce themselves."""
        done = {} if self._asked is None else {"at": round(self._time.wall(self._asked))}
        return {"every": round(self._pace.every), **done, "count": len(self._finds)}

    def found(self) -> dict[str, object] | None:
        """Every device that announced itself, with its maker and its model."""
        return {"devices": self._finds.devices()}

    def forget(self, macs: frozenset[str]) -> None:
        """Erase devices: one that announces itself again is heard again."""
        self._finds.forget(macs)
        self._pages = {sender: pages for sender, pages in self._pages.items() if self._finds.known(sender) is not None}

    def leave(self, kept: tuple[IPv4Network, ...]) -> None:
        """Erase what was found on a network the host left."""
        self._finds.leave(kept)
        self._read.clear()
        self._pages.clear()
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
