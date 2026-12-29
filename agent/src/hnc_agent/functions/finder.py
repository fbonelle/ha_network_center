"""What the functions that find devices do alike; each of them says only what is its own.

A ``Finder`` works on the private networks of the host and holds what it finds in a ``Finds``: it
tells it, erases it and leaves a network the same way whatever it looks for. An ``Announcements``
is one that listens to what devices announce, and asks them now and then to say it again.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from ipaddress import IPv4Network

from ..core.clock import Clock
from ..core.function import Function, Unavailable
from ..core.host import Host, Neighbour
from ..core.pace import Pace
from ..core.settings import Settings
from .finds import Finds


class Finder(Function):
    """A function that finds devices on the networks of the host."""

    def __init__(self, clock: Clock, changed: Callable[[], None], read_host: Callable[[], Awaitable[Host]]) -> None:
        self._time = clock
        self._read_host = read_host
        # The networks it works on: those the host had when it was last looked at.
        self._host = Host(None, None, (), frozenset())
        self._finds = Finds(clock, changed)

    async def check(self) -> None:
        """Finding devices takes a private network."""
        self._host = await self._read_host()
        if not self._host.networks:
            raise Unavailable("no_network")

    def found(self) -> dict[str, object] | None:
        """Every device it found, with what it knows of each."""
        return {"devices": self._finds.devices()}

    def forget(self, macs: frozenset[str]) -> None:
        """Erase devices: one that is still there is found again."""
        self._finds.forget(macs)

    def leave(self, kept: tuple[IPv4Network, ...]) -> None:
        """Erase what was found on a network the host left."""
        self._finds.leave(kept)


class Announcements(Finder):
    """A function that listens to what devices announce, and asks now and then who is there."""

    def __init__(self, clock: Clock, changed: Callable[[], None], read_host: Callable[[], Awaitable[Host]],
                 read_neighbours: Callable[[], Awaitable[list[Neighbour]]]) -> None:
        super().__init__(clock, changed, read_host)
        self._read_neighbours = read_neighbours
        self._pace = Pace(Settings().ask_every)
        # When it last asked, on the clock of the delays.
        self._asked: float | None = None

    async def _wait_to_ask_again(self) -> None:
        """The question was asked: say so, then wait for the next time."""
        self._asked = self._time.now()
        self._finds.say()
        await self._pace.wait()

    def tune(self, settings: Settings) -> None:
        """How often to ask."""
        self._pace.change(settings.ask_every)

    def report(self) -> dict[str, object]:
        """How often and when it asks, and how many devices announce themselves."""
        done = {} if self._asked is None else {"at": round(self._time.wall(self._asked))}
        return {"every": round(self._pace.every), **done, "count": len(self._finds)}
