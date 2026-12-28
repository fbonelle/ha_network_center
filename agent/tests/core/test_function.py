"""How a function is kept at work: when it is looked at, started, and started again."""

from __future__ import annotations

import asyncio
import contextlib
import unittest
from collections.abc import AsyncIterator, Callable

from harness import until
from hnc_agent.core.function import OFF, ON, UNAVAILABLE, Function, Runner, Unavailable


class _Slow(Function):
    """A function whose look at the host lasts as long as a test wants, and which counts what it is asked."""

    key = "slow"

    def __init__(self) -> None:
        self.looking, self.looked = asyncio.Event(), asyncio.Event()
        self.looked.set()
        self.looks = self.starts = self.stops = 0
        self.possible = True

    async def check(self) -> None:
        self.looks += 1
        self.looking.set()
        await self.looked.wait()
        if not self.possible:
            raise Unavailable("no_network")

    async def run(self, working: Callable[[], None]) -> None:
        self.starts += 1
        working()
        try:
            await asyncio.Event().wait()
        finally:
            self.stops += 1


class Kept(unittest.IsolatedAsyncioTestCase):
    """The runner of one function, whose waits are never reached."""

    def setUp(self) -> None:
        self.function = _Slow()
        self.runner = Runner(self.function, lambda: None)

    @contextlib.asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        """The runner at work, its function being looked at for as long as the test holds it."""
        self.function.looked.clear()
        work = asyncio.create_task(self.runner.run())
        try:
            await self.function.looking.wait()
            yield
        finally:
            work.cancel()
            await asyncio.gather(work, return_exceptions=True)

    async def test_a_function_asked_while_it_is_looked_at_starts_once(self) -> None:
        async with self.running():
            self.runner.turn(True)
            self.function.looked.set()
            await until(lambda: self.runner.state == ON, "the start")
            for _ in range(20):
                await asyncio.sleep(0)
            self.assertEqual((self.function.starts, self.function.stops), (1, 0), "neither stopped nor started again")

    async def test_a_function_given_up_while_it_is_looked_at_never_starts(self) -> None:
        self.runner.turn(True)
        async with self.running():
            self.runner.turn(False)
            self.function.looked.set()
            for _ in range(20):
                await asyncio.sleep(0)
            self.assertEqual((self.runner.state, self.function.starts), (OFF, 0))

    async def test_networks_that_change_while_it_is_looked_at_are_looked_at_before_it_starts(self) -> None:
        self.runner.turn(True)
        async with self.running():
            self.runner.networks_changed(None)
            self.function.possible = False
            self.function.looked.set()
            await until(lambda: self.runner.state == UNAVAILABLE, "the look at the new networks")
            self.assertEqual((self.runner.reason, self.function.starts), ("no_network", 0))


if __name__ == "__main__":
    unittest.main()
