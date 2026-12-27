"""The agent as Network Center knows it: who it is, what it is asked, and what its functions found.

It is the ``Speaker`` of the link of the agent. What it is asked is kept at the other end of the
link: by the broker, so that an agent that restarts goes on while Home Assistant is away, or by
Network Center itself on a direct connection.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import time
from collections.abc import Awaitable, Callable, Coroutine, Iterable, Mapping
from typing import Any

from .core import logs
from .core.config import Config
from .core.function import UNAVAILABLE, Function, Runner
from .core.host import Host
from .core.networks import Networks
from .links.link import Identity, Link, Order, Session
from .links.messages import Asked, Topics, dump, info_message, read_asked, read_forgotten

ReadHost = Callable[[], Awaitable[Host]]
_LOGGER = logging.getLogger(__name__)
# How often the networks of the host are read again.
HOST_EVERY = 15.0
# Changes that come together make one message.
GATHER = 0.2
# The least time between two messages about what changes all the time: the first one leaves at once.
SPACED = 3.0


class Agent:
    """One agent: its functions, and what it says of them."""

    def __init__(self, config: Config, link: Link, functions: Callable[[ReadHost, Callable[[], None]], Iterable[Function]], read_host: ReadHost,
                 clock: Callable[[], float] = time.time) -> None:
        self._config = config
        self._link = link
        self._read_host = read_host
        self._clock = clock
        self._changed = asyncio.Event()
        self.runners = {function.key: Runner(function, self._changed.set) for function in functions(self.read_host, self._changed.set)}
        self.asked = Asked()
        # The level the log was last asked: another one chosen meanwhile in Home Assistant holds until the next restart.
        self._level = config.settings.log_level
        self.host = Host(None, None, (), frozenset())
        self._networks = Networks()
        # One reading after the other: an older one never comes after a newer one.
        self._reading = asyncio.Lock()
        # Whether what was found before is to be taken back before the networks are told: at the start, and once the host left one.
        self._moved = True
        self.topics: Topics | None = None
        self._restored = False
        # What each topic was last told, so that nothing is published twice.
        self._told: dict[str, str] = {}

    # Who it is -----------------------------------------------------------------------------

    async def introduce(self) -> Topics | None:
        """Name the agent after the interface that carries its network; None while the host has none."""
        await self.read_host()
        identifier = self._config.identifier or (self.host.uplink_mac or "").replace(":", "")
        if not identifier:
            return None
        self.topics = topics = Topics(identifier)
        self._link.introduce(Identity(f"hnc_agent_{identifier}", topics.status))
        return topics

    async def read_host(self) -> Host:
        """Read the networks of the host, whoever asks: nothing works on them before what was found elsewhere is erased."""
        async with self._reading:
            found = await self._read_host()
            change = self._networks.read(found)
            if found != self.host:
                self.host = found
                self._changed.set()
            if change.moved:
                _LOGGER.info("The networks of this host changed: networks=%d%s", len(found.networks),
                             "; what was found on the one it left is erased" if change.kept is not None else "")
                self._moved = self._moved or change.kept is not None
                for runner in self.runners.values():
                    runner.networks_changed(change.kept)
            return found

    def _require_topics(self) -> Topics:
        if self.topics is None:
            raise RuntimeError("the agent has no name yet")
        return self.topics

    # What it is asked ------------------------------------------------------------------------

    def apply(self) -> None:
        """Set the log and each function as they are asked."""
        settings = self._config.settings.asked(self.asked.settings)
        if settings.log_level != self._level:
            self._level = settings.log_level
            logs.change_level(settings.log_level)
        for key, runner in self.runners.items():
            runner.function.tune(settings)
            runner.function.follow(self.asked.followed)
            runner.turn(key in self.asked.functions)

    async def prepare(self, session: Session) -> None:
        """Take back, once, what was kept of what the agent was asked."""
        if self._restored:
            return
        kept, _cut = await session.read_kept([self._require_topics().config])
        self._restored = True
        if not kept:
            _LOGGER.info("Nothing was kept of what this agent was asked: functions=%s", _names(self.asked.functions))
        elif (asked := self._read(kept[-1][1].decode("utf-8", errors="replace"))) is None:
            _LOGGER.warning("What was kept of what this agent was asked could not be read; it is asked again by Network Center")
        else:
            self.asked = asked
            _LOGGER.info("Taken back from the last run: functions=%s followed=%d settings=%d", _names(asked.functions), len(asked.followed), len(asked.settings))
        self.apply()

    def _read(self, payload: str) -> Asked | None:
        """What an order asks of this agent."""
        return read_asked(payload, self.runners, self._config.settings.given())

    def orders(self) -> Mapping[str, Order]:
        """The orders Network Center may give, by topic."""
        topics = self._require_topics()
        return {topics.config_order: self.set_asked, topics.check_order: self.check_again, topics.forget_order: self.forget}

    async def set_asked(self, payload: str) -> None:
        """Run the functions named from now on, and only those."""
        asked = self._read(payload)
        if asked is None:
            _LOGGER.warning("An order was refused: it does not follow the form of what an agent is asked")
        else:
            self.asked = asked
            self.apply()
            # The figures of a function say its rhythm, whether or not it is on.
            self._changed.set()
            _LOGGER.info("Asked by Network Center: functions=%s followed=%d settings=%d%s", _names(asked.functions), len(asked.followed), len(asked.settings),
                         f" unknown_here={len(asked.unknown)}" if asked.unknown else "")
        await self._tell(self._require_topics().config, self.asked.message(), always=True)

    async def check_again(self, payload: str) -> None:
        """Look at once whether a function that was impossible is possible now."""
        runner = self.runners.get(payload.strip())
        if runner is None:
            _LOGGER.warning("An order to look again was refused: it names no function of this agent")
        elif runner.state == UNAVAILABLE:
            runner.check_again()

    async def forget(self, payload: str) -> None:
        """Erase devices removed from Network Center: one that is still there is found again."""
        macs = read_forgotten(payload)
        if macs is None:
            _LOGGER.warning("An order to forget devices was refused: it does not follow its form")
            return
        for runner in self.runners.values():
            runner.function.forget(macs)
        self._changed.set()
        _LOGGER.info("Forgot devices removed from Network Center: count=%d", len(macs))

    # What it says ------------------------------------------------------------------------------

    async def announce(self, *, first: bool) -> None:
        """Say everything: who the agent is, what it is asked, and what each function found."""
        self._told.clear()
        await self._tell(self._require_topics().config, self.asked.message())
        await self._tell_all()

    def answering(self) -> None:
        """The session is open both ways."""
        _LOGGER.info("Connected to Network Center: networks=%d functions=%s", len(self.host.networks), _names(self.asked.functions))

    def loops(self) -> list[Coroutine[Any, Any, None]]:
        """What runs for as long as the agent does: its functions, its networks, and what changed."""
        return [*(runner.run() for runner in self.runners.values()), self._follow_host(), self._follow_changes()]

    async def _follow_host(self) -> None:
        """Read the networks of the host again now and then: a cable moved, a router replaced."""
        while True:
            await asyncio.sleep(HOST_EVERY)
            await self.read_host()

    async def _follow_changes(self) -> None:
        """Say what changed, a moment after it did, so that changes that come together are one message.

        A message the link did not take while the session stays open (a broker that is slow to
        acknowledge) is said again a little later: nothing waits for the next change to be told.
        """
        while True:
            await self._changed.wait()
            await asyncio.sleep(GATHER)
            self._changed.clear()
            if self._link.connected and not await self._tell_all():
                _LOGGER.debug("A message was not received; what changed is said again")
                self._changed.set()
            await asyncio.sleep(SPACED)

    async def _tell_all(self) -> bool:
        """Say everything that is new; returns whether Network Center has all of it."""
        topics = self._require_topics()
        received = True
        if self._moved:
            # It is never read as standing on the networks told next.
            self._moved = not all([await self._tell(topics.found(key), "") for key in self.runners])
            received = not self._moved
        functions = {key: {"state": runner.state, **({"reason": runner.reason} if runner.reason else {}), **runner.function.report()}
                     for key, runner in self.runners.items()}
        info = info_message(self._config.name or socket.gethostname(), self._link.encrypted, self.host.networks, functions, self._config.settings.given())
        # The time goes with what is new, and is no news by itself.
        received = await self._tell(topics.info, dump({**info, "clock": round(self._clock())}), dump(info)) and received
        for key, runner in self.runners.items():
            found = runner.function.found() if runner.on else None
            # A function that is off leaves nothing behind it on the broker.
            received = await self._tell(topics.found(key), "" if found is None else dump(found)) and received
        return received

    async def _tell(self, topic: str, payload: str, news: str | None = None, *, always: bool = False) -> bool:
        """Publish a message that says something new (``news``, all of it by default); an empty one clears what the broker kept.

        Returns whether Network Center has it.
        """
        news = payload if news is None else news
        if not always and self._told.get(topic) == news:
            return True
        if await self._link.publish(topic, payload):
            self._told[topic] = news
            return True
        return False


def _names(functions: Iterable[str]) -> str:
    """Functions as the log writes them."""
    return ",".join(sorted(functions)) or "none"
