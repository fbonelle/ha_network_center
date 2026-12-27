"""A wait between two rounds of work, whose length may change while it lasts."""

from __future__ import annotations

import asyncio
import contextlib


class Pace:
    """How often something is done again, in seconds."""

    def __init__(self, every: float) -> None:
        self.every = every
        self._changed = asyncio.Event()

    def change(self, every: float) -> None:
        """Another length from now on: the wait under way ends at the time the new one gives, at once when it is past."""
        if every != self.every:
            self.every = every
            self._changed.set()

    async def wait(self) -> None:
        """Wait until the next round."""
        ticking = asyncio.get_running_loop().time
        since = ticking()
        while (left := since + self.every - ticking()) > 0:
            self._changed.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._changed.wait(), left)
