"""What a function of the agent is, and how one is kept at work.

Every function has the same shape: it says whether this host allows it (``check``), works
until it is stopped (``run``), and tells what it found. It knows neither who asked for it nor
how what it finds leaves the agent. One that fails says so, is tried again less and less
often, and never stops another.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from abc import ABC, abstractmethod
from collections.abc import Callable
from ipaddress import IPv4Network

from .settings import Settings

_LOGGER = logging.getLogger(__name__)
# Where a function stands: not asked for, being started, at work, or impossible on this host.
OFF, STARTING, ON, UNAVAILABLE = "off", "starting", "on", "unavailable"
# The reason of a function that met something nobody foresaw.
FAILED = "failed"
# How long before a function that could not work is tried again: twice as long each time.
AGAIN_FIRST, AGAIN_LONGEST = 30.0, 3600.0


class Unavailable(Exception):
    """This host does not allow a function now; ``reason`` is one of the words the contract gives it."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class Function(ABC):
    """One thing the agent can do. A function says only what is its own: the rest has an answer here."""

    key: str
    # Whether it works on the networks of the host: it starts again when they change.
    networked = True

    async def check(self) -> None:  # noqa: B027 - most functions need nothing of the host
        """Look whether this host allows the function, without starting it; Unavailable when it does not."""

    @abstractmethod
    async def run(self, working: Callable[[], None]) -> None:
        """Work until cancelled, calling ``working`` once it does; Unavailable when it cannot go on."""

    def report(self) -> dict[str, object]:
        """What the function says of itself, beside where it stands."""
        return {}

    def found(self) -> dict[str, object] | None:
        """What it found, as the contract writes it; None for a function that tells it another way."""
        return None

    def forget(self, macs: frozenset[str]) -> None:  # noqa: B027 - a function that keeps nothing has nothing to erase
        """Erase devices: one that is still there is found again."""

    def leave(self, kept: tuple[IPv4Network, ...]) -> None:  # noqa: B027 - a function that keeps nothing has nothing to erase
        """The host left a network: erase what was found on another one than those it is still on."""

    def follow(self, addresses: tuple[str, ...]) -> None:  # noqa: B027 - one function follows addresses
        """The addresses Network Center wants followed."""

    def tune(self, settings: Settings) -> None:  # noqa: B027 - a function that never waits has no rhythm
        """How often to work from now on, whether the function is on or off."""

    @property
    def healthy(self) -> bool:
        """Whether a function at work does what it is there for."""
        return True


class Runner:
    """One function, turned on and off, and where it stands."""

    def __init__(self, function: Function, changed: Callable[[], None]) -> None:
        self.function = function
        self.state, self.reason = OFF, None  # type: tuple[str, str | None]
        self._changed = changed
        self._on = False
        self._told = asyncio.Event()
        # The networks kept when the host left another one, until the function has stopped working there.
        self._kept: tuple[IPv4Network, ...] | None = None

    @property
    def on(self) -> bool:
        """Whether the function is asked for."""
        return self._on

    @property
    def healthy(self) -> bool:
        """Whether the function does what it is asked; one that is off or impossible keeps nobody from being well."""
        return self.state != ON or self.function.healthy

    def turn(self, on: bool) -> None:
        """Ask for the function, or no longer."""
        if on != self._on:
            self._on = on
            self._told.set()

    def check_again(self) -> None:
        """Look at once whether the function is possible now, instead of waiting for the next time."""
        if self.state == UNAVAILABLE:
            self._told.set()

    def networks_changed(self, kept: tuple[IPv4Network, ...] | None) -> None:
        """The host has other networks: the function starts again on them, or looks again whether it can work.

        ``kept`` are those it is still on, once it left one: what was found elsewhere is erased.
        """
        if kept is not None:
            self._kept = kept
            self.function.leave(kept)
        if self.function.networked or self.state == UNAVAILABLE:
            self._told.set()

    async def run(self) -> None:
        """Keep the function where it was asked to be, for as long as the agent runs."""
        delay = AGAIN_FIRST
        while True:
            self._told.clear()
            if self._kept is not None:
                # What was still on its way when the host left is erased too, now that the function has stopped.
                self.function.leave(self._kept)
                self._kept = None
            try:
                await self.function.check()
                if self._told.is_set():
                    # Asked, given up or on other networks while it was looked at: it is looked at
                    # again, so that it starts once, on what holds now.
                    continue
                if not self._on:
                    self._say(OFF)
                    await self._told.wait()
                    delay = AGAIN_FIRST
                    continue
                self._say(STARTING)
                await self._work()
                delay = AGAIN_FIRST
                continue
            except Unavailable as err:
                self._say(UNAVAILABLE, err.reason)
            except Exception as err:  # noqa: BLE001 - whatever a function meets stops that function alone
                while isinstance(err, ExceptionGroup):
                    # A function that does several things at once: what ended the first of them.
                    err = err.exceptions[0]
                _LOGGER.error("A function failed: function=%s error=%s", self.function.key, type(err).__name__)
                self._say(UNAVAILABLE, FAILED)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._told.wait(), delay)
                # Somebody asked: the next wait is short again.
                delay = AGAIN_FIRST
                continue
            delay = min(delay * 2, AGAIN_LONGEST)

    async def _work(self) -> None:
        """Run the function until it is turned off; raises what ended it otherwise."""
        work = asyncio.create_task(self.function.run(lambda: self._say(ON)))
        told = asyncio.create_task(self._told.wait())
        try:
            await asyncio.wait({work, told}, return_when=asyncio.FIRST_COMPLETED)
            if work.done():
                work.result()
                raise RuntimeError("the function ended by itself")
        finally:
            for task in (work, told):
                task.cancel()
            await asyncio.gather(work, told, return_exceptions=True)

    def _say(self, state: str, reason: str | None = None) -> None:
        """Say where the function stands, when that changed."""
        if (state, reason) == (self.state, self.reason):
            return
        level = logging.WARNING if state == UNAVAILABLE and self._on else logging.INFO
        self.state, self.reason = state, reason
        _LOGGER.log(level, "Function %s: %s%s", self.function.key, state, f" ({reason})" if reason else "")
        self._changed()
