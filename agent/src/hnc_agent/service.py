"""The agent, from its start to its stop: its link, its functions, and its health.

Logs carry counts, states and error types only: never an address, a network name, a host
name, a user name or a topic (``core/logs.py`` says how radios and clients are named).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable

from . import __version__
from .agent import Agent
from .core import health, logs
from .core.clock import Clock
from .core.config import Config
from .core.function import Function
from .core.host import Host, read_host, read_neighbours
from .functions.arrivals import Arrivals
from .functions.bonjour import Bonjour
from .functions.names import Names
from .functions.presence import Presence
from .functions.sweep import Sweep
from .functions.upnp import Upnp
from .links.direct import DirectServer
from .links.link import Identity, Link
from .links.messages import read_listener
from .links.mqtt import MqttLink, clear, read_kept
from .wifi import retained
from .wifi.function import WifiFunction
from .wifi.radio import Card

_LOGGER = logging.getLogger(__name__)
# How often the health file is written, and how long the broker may be away before the agent reads as unwell.
HEALTH_EVERY, LINK_GRACE = 10.0, 300.0
# How often a host without a network is looked at again.
NETWORK_EVERY = 10.0


class Service:
    """One agent, and what it runs."""

    def __init__(self, config: Config, card: Card | None = None, clock: Callable[[], float] = time.time,
                 elapsed: Callable[[], float] = time.monotonic, host: Callable[[], Awaitable[Host]] = read_host) -> None:
        self._config = config
        # ``clock`` dates what is published; ``elapsed`` measures every delay, and only moves forward.
        self._time = Clock(clock, elapsed)
        self._server = DirectServer(config.direct, self._time) if config.direct is not None else None
        self.link = self.new_link()
        self.wifi_function = WifiFunction(config.wifi, self.new_link, self._time, host, card)
        self.agent = Agent(config, self.link, self._functions, host, clock)

    def _functions(self, host: Callable[[], Awaitable[Host]], changed: Callable[[], None]) -> list[Function]:
        """Every function of the agent; ``host`` reads the networks it works on, ``changed`` is what it calls when it has something new to tell."""
        clock = self._time
        return [
            Sweep(clock, changed, host, read_neighbours),
            Arrivals(clock, changed, host),
            Bonjour(clock, changed, host, read_neighbours),
            Upnp(clock, changed, host, read_neighbours),
            Names(clock, changed, host, read_neighbours),
            Presence(clock, changed, host),
            self.wifi_function,
        ]

    def new_link(self) -> Link:
        """A link to Network Center: the agent has one, and the Wi-Fi listener has its own."""
        return self._server.new_link() if self._server is not None else self._broker_link()

    def _broker_link(self) -> MqttLink:
        if self._config.broker is None:
            raise RuntimeError("no broker was given")
        return MqttLink(self._config.broker, self._time)

    async def run(self, stop: asyncio.Event) -> None:
        """Work until ``stop`` is set, then leave the host as it was."""
        _LOGGER.info("Agent %s starting: language=%s wifi_card=%s level=%s", __version__, self._config.language,
                     "declared" if self._config.wifi is not None else "none", logs.current_level())
        try:
            async with asyncio.TaskGroup() as group:
                work = group.create_task(self._work())
                await stop.wait()
                work.cancel()
        finally:
            self._write_health(False)
            _LOGGER.info("Stopped")

    async def _work(self) -> None:
        """Wait for a network, then run the link, the functions and the health file together."""
        told = False
        while await self.agent.introduce() is None:
            self._write_health(False)
            if not told:
                told = True
                _LOGGER.warning("This host has no network interface with an address yet; the agent waits for one")
            await asyncio.sleep(NETWORK_EVERY)
        async with asyncio.TaskGroup() as group:
            for loop in (self.link.run(self.agent), *self.agent.loops(), self._watch(), *([self._server.run()] if self._server is not None else [])):
                group.create_task(loop)

    async def _watch(self) -> None:
        """Say in the health file how the agent and its functions are doing."""
        while True:
            functions = all(runner.healthy for runner in self.agent.runners.values())
            self._write_health(functions and self.link.reachable(LINK_GRACE))
            await asyncio.sleep(HEALTH_EVERY)

    async def withdraw(self) -> int:
        """Clear from the broker every message this agent and its Wi-Fi listener retained; returns how many topics were cleared.

        For an agent taken out of service, once it is stopped: its entities then leave Home
        Assistant, and Network Center no longer lists it. Nothing touches the card. A direct
        connection leaves nothing behind it.
        """
        if self._server is not None:
            _LOGGER.info("Nothing to withdraw: a direct connection leaves nothing on a broker")
            return 0
        topics = await self.agent.introduce()
        cleared, card = 0, self.wifi_function.card
        listeners = {card.mac().replace(":", "")} if card is not None and card.exists() else set()
        if topics is not None:
            link = self._broker_link()
            link.introduce(Identity(f"hnc_agent_{topics.agent_id}", topics.status))
            async with link.open() as client:
                kept, _cut = await read_kept(client, [f"{topics.base}/#"])
                # The card may be gone: what the agent last said of itself names its listener too.
                for topic, payload in kept:
                    if topic == topics.info:
                        listeners |= read_listener(payload)
                for listener in sorted(listeners):
                    cleared += await retained.withdraw(client, self.wifi_function.contract(listener))
                cleared += await clear(client, [topics.status, topics.info, topics.config, *(topic for topic, _ in kept)])
        _LOGGER.info("Withdrawn from the broker: %d topics cleared", cleared)
        return cleared

    def _write_health(self, healthy: bool) -> None:
        """Say in the health file whether the agent is well; a file that cannot be written is told by its absence."""
        with contextlib.suppress(OSError):
            health.write(self._config.health_file, healthy, round(self._time.wall()))
