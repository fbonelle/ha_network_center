"""Listening to the Wi-Fi, as one of the functions of the agent.

The function looks at the card, runs the listener on it, and gives the card back once it is
turned off. The listener keeps a session of its own with the broker: its topics, its entities
and its last will are those of the listener contract, whether or not an agent runs it.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Awaitable, Callable
from dataclasses import replace

from ..core.clock import Clock
from ..core.config import WifiConfig
from ..core.function import Function, Unavailable
from ..core.host import Host
from ..core.settings import Settings
from ..links.link import Link
from . import delays
from .capture import CaptureError
from .check import NO_CARD, NO_RIGHTS, REFUSED, check_card
from .contract import Contract
from .listener import MODEL, WifiListener
from .radio import Card, RadioError


class WifiFunction(Function):
    """The Wi-Fi listener, started and stopped like any other function."""

    key = "wifi"
    # It listens to the air, whatever the networks of the host.
    networked = False

    def __init__(self, config: WifiConfig | None, new_link: Callable[[], Link], clock: Clock,
                 read_host: Callable[[], Awaitable[Host]], card: Card | None = None) -> None:
        self._config = config
        self.card = card or (Card(config.interface) if config is not None else None)
        self._new_link = new_link
        self._time = clock
        self._read_host = read_host
        # The listener, once the function was turned on; whether it is at work now, and whether it hears.
        self.listener: WifiListener | None = None
        self._working = self._hears = False

    def contract(self, listener_id: str) -> Contract:
        """The topics of a listener of this agent, by its identifier."""
        config = self._config
        return Contract(listener_id, config.name, config.language, MODEL, config.discovery_prefix) if config is not None else Contract(
            listener_id, "", "en", MODEL)

    async def check(self) -> None:
        """Look at the card, unless the listener is using it."""
        if self.card is None:
            raise Unavailable(NO_CARD)
        await check_card(self.card, await self._read_host())

    async def run(self, working: Callable[[], None]) -> None:
        """Listen until cancelled, then give the card back in station mode."""
        if self._config is None or self.card is None:
            raise Unavailable(NO_CARD)
        listener = WifiListener(self._config, self._new_link(), self._time, self.card)
        try:
            await listener.start()
        except RadioError:
            raise Unavailable(REFUSED) from None
        self.listener = listener
        try:
            try:
                listener.open()
            except CaptureError:
                raise Unavailable(NO_RIGHTS) from None
            self._working = True
            working()
            async with asyncio.TaskGroup() as group:
                for loop in (listener.link.run(listener), *listener.loops(), self._watch(listener)):
                    group.create_task(loop)
        finally:
            self._working = self._hears = False
            await listener.close()

    async def _watch(self, listener: WifiListener) -> None:
        """Follow how the listener is doing: whether it hears, and what it measures of itself."""
        while True:
            now = self._time.now()
            self._hears = await listener.check(now)
            await listener.measure(now)
            await asyncio.sleep(delays.HEALTH_EVERY)

    def tune(self, settings: Settings) -> None:
        """How long to stay on each channel, and after which silence a client is away."""
        if self._config is None or settings.wifi_dwell_ms is None or settings.wifi_away_after is None:
            return
        config = replace(self._config, dwell=settings.wifi_dwell_ms / 1000, away_after=float(settings.wifi_away_after))
        if config != self._config:
            self._config = config
            if self.listener is not None:
                self.listener.tune(config)

    @property
    def healthy(self) -> bool:
        """Whether the listener hears, and has been without its broker for a moment at most."""
        listener = self.listener
        return listener is not None and self._working and self._hears and listener.link.reachable(delays.MQTT_GRACE)

    def report(self) -> dict[str, object]:
        """The card, and the name its listener goes by; the listener tells what it hears on its own topics."""
        if self._config is None or self.card is None:
            return {}
        found: dict[str, object] = {"interface": self._config.interface}
        with contextlib.suppress(RadioError):
            found["listener"] = self.card.mac().replace(":", "")
        return found
