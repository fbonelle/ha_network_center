"""The address sweep: who is asked, and who is told as there."""

from __future__ import annotations

import dataclasses
from ipaddress import IPv4Interface
from unittest import mock

from functions.bench import BOTH, NOWHERE, PHONE, PRINTER, Bench
from harness import HOST, until
from hnc_agent.core.host import Host, Neighbour
from hnc_agent.core.settings import Settings
from hnc_agent.functions import sweep
from hnc_agent.functions.sweep import Sweep


class TheSweep(Bench):
    def setUp(self) -> None:
        super().setUp()
        self.asked: list[list[str]] = []

        async def resolve(targets: list[str]) -> int:
            self.asked.append(targets)
            self.time[0] += 9
            return len(targets)

        for patch in (mock.patch.object(sweep, "resolve_addresses", resolve), mock.patch.object(sweep, "CONFIRMED_AFTER", 0.0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.sweep = Sweep(self.clock, self.changed, self.read_host, self.read_neighbours)
        self.sweep.tune(Settings(sweep_every=0.01))

    async def test_every_address_but_its_own_is_asked_and_who_answered_is_told(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 2.0), Neighbour(PHONE, "192.168.1.11", 400.0), Neighbour(PHONE, "172.30.0.2", 1.0)]
        await self.working(self.sweep)
        found = await self.finds(self.sweep, bool, "the first sweep")
        self.assertEqual(len(self.asked[0]), 253)
        self.assertNotIn("192.168.1.5", self.asked[0], "the host itself is not asked")
        self.assertEqual([(item["ip"], item["mac"]) for item in found], [("192.168.1.10", PRINTER)],
                         "neither one the kernel only remembers, nor one of another network")
        self.assertLessEqual({"every", "at", "count"}, set(self.sweep.report()))
        self.assertEqual(self.sweep.report()["count"], 1)
        await until(lambda: len(self.asked) > 2, "the next sweeps")

    async def test_a_device_the_host_spoke_with_just_before_is_there(self) -> None:
        # The kernel asks nobody it has just heard: what it confirmed before the sweep stands for the answer.
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 40.0), Neighbour(PHONE, "192.168.1.11", 90.0)]
        await self.working(self.sweep)
        self.assertEqual([item["ip"] for item in await self.finds(self.sweep, bool, "the first sweep")], ["192.168.1.10"])

    async def test_each_sweep_tells_when_it_saw_who_is_there(self) -> None:
        # Another function that has something to tell just before a sweep must not hold the new times back.
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 0.0)]
        await self.working(self.sweep)
        await self.finds(self.sweep, bool, "the first sweep")
        for _ in range(3):
            told = self.sweep.report()["at"]
            await until(lambda told=told: self.sweep.report()["at"] != told, "the next sweep")
            self.assertEqual(self.devices(self.sweep)[0]["at"], self.sweep.report()["at"])

    async def test_a_network_too_large_or_none_is_said(self) -> None:
        self.host = NOWHERE
        await self.refused(self.sweep, "no_network")
        self.host = dataclasses.replace(HOST, networks=(dataclasses.replace(HOST.networks[0], address=IPv4Interface("172.17.0.2/16")),))
        await self.refused(self.sweep, "too_large")
        self.host = BOTH
        await self.sweep.check()

    async def test_a_network_that_goes_away_ends_it_with_its_reason(self) -> None:
        run = await self.working(self.sweep)
        self.host = Host(None, None, (), frozenset())
        await until(run.done, "the end of the sweep")
        with self.assertRaisesRegex(sweep.Unavailable, "no_network"):
            run.result()

    async def test_a_device_erased_is_found_again_by_the_next_sweep(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 0.0)]
        await self.working(self.sweep)
        await self.finds(self.sweep, bool, "the printer")
        self.neighbours = []
        self.sweep.forget(frozenset({PRINTER}))
        self.assertEqual(self.devices(self.sweep), [])
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 0.0)]
        await self.finds(self.sweep, bool, "the printer again")
