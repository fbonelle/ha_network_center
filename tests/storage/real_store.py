"""Home Assistant's own storage helper in a folder of its own, with a clock a test moves forward."""

from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from typing import Any

from homeassistant import core


class RealStoreTestCase(unittest.IsolatedAsyncioTestCase):
    """The delays of a store run on the loop of the test: ``advance`` makes them pass at once."""

    async def asyncSetUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.hass = core.HomeAssistant(folder.name)
        loop, clock, self.ahead = self.hass.loop, self.hass.loop.time, 0.0
        loop.time = lambda: clock() + self.ahead
        self.addCleanup(setattr, loop, "time", clock)
        self.addAsyncCleanup(self.hass.async_stop, force=True)

    async def advance(self, seconds: float) -> None:
        self.ahead += seconds
        for _ in range(3):
            await asyncio.sleep(0)
        await self.hass.async_block_till_done()

    def stored(self, key: str) -> Any:
        """What the file of a store holds now; None without a file."""
        path = self.folder / ".storage" / key
        return json.loads(path.read_text())["data"] if path.exists() else None
