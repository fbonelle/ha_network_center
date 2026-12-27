"""The ping: whether the equipment Network Center chose answers, once a minute unless set otherwise.

Only the addresses it was given are asked, and only those of a private network the host is
attached to. One that leaves a ping unanswered is asked again before it is said not to answer.
"""

from __future__ import annotations

import asyncio
import errno
import logging
import socket
from collections.abc import Awaitable, Callable
from ipaddress import IPv4Network

import ping3

from ..core.clock import Clock
from ..core.function import Function, Unavailable
from ..core.host import Host
from ..core.rights import NET_RAW, holds
from ..core.settings import Settings

_LOGGER = logging.getLogger(__name__)
# How long an answer is waited for, in seconds, how many times an address is asked, and how many at once.
PING_WAIT, TRIES, AT_ONCE = 2, 3, 8


def _may_ping() -> bool:
    """Whether this process may send an echo request: with the right to raw frames, or as Linux lets anyone when it is set to."""
    if holds(NET_RAW):
        return True
    try:
        socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP).close()
    except OSError as err:
        return err.errno not in (errno.EPERM, errno.EACCES)
    return True


def ping(address: str) -> float | None:
    """How long an address took to answer, in milliseconds; None when it did not. An OSError says that nothing was asked."""
    for _ in range(TRIES):
        try:
            answer = ping3.ping(address, timeout=PING_WAIT, unit="ms")
        except OSError as err:
            if err.errno != errno.EHOSTUNREACH:
                raise
            # The kernel found nobody at that address: that is no answer.
            continue
        if isinstance(answer, float):
            return answer
    return None


class Presence(Function):
    """The addresses Network Center follows, and which of them answer."""

    key = "ping"

    def __init__(self, clock: Clock, changed: Callable[[], None], read_host: Callable[[], Awaitable[Host]],
                 ask: Callable[[str], float | None] = ping) -> None:
        self._time = clock
        self._changed = changed
        self._read_host = read_host
        self._ask = ask
        self._followed: tuple[str, ...] = ()
        self._every: float = Settings().ping_every
        # Set when there is something to ask before the next round: a new address, or another rhythm.
        self._new = asyncio.Event()
        # By address: whether it answered, in how long, and when that was read.
        self._answers: dict[str, tuple[bool, float | None, float]] = {}
        # The addresses that lie on no network of this host, which are not asked.
        self._outside = 0

    def follow(self, addresses: tuple[str, ...]) -> None:
        """Follow these addresses from now on, the new ones at once."""
        if addresses != self._followed:
            self._followed = addresses
            self._answers = {ip: answer for ip, answer in self._answers.items() if ip in addresses}
            self._new.set()

    def tune(self, settings: Settings) -> None:
        """How often to ask: another rhythm starts with a round."""
        if settings.ping_every != self._every:
            self._every = settings.ping_every
            self._new.set()

    def leave(self, _kept: tuple[IPv4Network, ...]) -> None:
        """Erase every answer: the same address is another equipment elsewhere, and each one is asked again at once."""
        self._answers.clear()

    async def check(self) -> None:
        """A ping takes a private network, and the right to send one."""
        if not (await self._read_host()).networks:
            raise Unavailable("no_network")
        if not _may_ping():
            raise Unavailable("no_rights")

    async def run(self, working: Callable[[], None]) -> None:
        """Ask every address again and again, and new ones at once."""
        working()
        while True:
            self._new.clear()
            await self._round()
            try:
                await asyncio.wait_for(self._new.wait(), self._every)
            except TimeoutError:
                continue

    async def _round(self) -> None:
        """Ask each address, a few at a time."""
        host, limit = await self._read_host(), asyncio.Semaphore(AT_ONCE)
        within = [ip for ip in self._followed if host.holds(ip) is not None]
        self._outside = len(self._followed) - len(within)

        unsent = 0

        async def one(ip: str) -> None:
            nonlocal unsent
            async with limit:
                try:
                    took = await asyncio.to_thread(self._ask, ip)
                except OSError:
                    # The question did not leave this machine (a cable out, a network that goes
                    # away): that says nothing of the equipment, and the others are still asked.
                    unsent += 1
                    return
            if ip in self._followed:
                self._answers[ip] = (took is not None, took, self._time.now())

        await asyncio.gather(*map(one, within))
        self._changed()
        _LOGGER.debug("Pinged: asked=%d answered=%d outside=%d unsent=%d", len(within),
                      sum(1 for alive, _, _ in self._answers.values() if alive), self._outside, unsent)

    def report(self) -> dict[str, object]:
        """How many addresses are followed, how many answer, and how many are out of reach of this agent."""
        return {"every": round(self._every), "count": len(self._answers), "answering": sum(1 for alive, _, _ in self._answers.values() if alive),
                **({"outside": self._outside} if self._outside else {})}

    def found(self) -> dict[str, object] | None:
        """Each address followed: whether it answered, in how long, and when it was asked."""
        return {"devices": [{"ip": ip, "alive": alive, **({"ms": round(took, 1)} if took is not None else {}), "at": round(self._time.wall(at))}
                            for ip, (alive, took, at) in sorted(self._answers.items())]}
