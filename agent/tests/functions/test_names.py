"""The names: who is asked, how often, and what is kept of the answers."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest import mock

from functions.bench import BOTH, NOWHERE, PHONE, PRINTER, Bench
from harness import HOST, until
from hnc_agent.core.host import Neighbour
from hnc_agent.functions import names
from hnc_agent.core.settings import Settings
from hnc_agent.functions.names import Names


class Snmp:
    """The SNMP reader: what each address declares."""

    declared: dict[str, dict[str, str]] = {}
    closed = 0

    async def ready(self, in_thread: Any) -> None:
        return None

    async def identity(self, address: str) -> tuple[dict[str, str] | None, bool]:
        found = self.declared.get(address)
        return found, found is not None

    def close(self) -> None:
        Snmp.closed += 1


class Asked(Bench):
    def setUp(self) -> None:
        super().setUp()
        self.netbios: list[str] = []
        self.dns: list[tuple[str, list[tuple[str, str]]]] = []
        Snmp.closed, Snmp.declared = 0, {"192.168.1.10": {"name": "printer", "description": "Demo OS 1", "manufacturer": "Acme", "model": "P1"}}

        async def netbios(address: str) -> tuple[str | None, bool]:
            self.netbios.append(address)
            return ("LAPTOP", True) if address == "192.168.1.11" else (None, False)

        async def reverse(resolver: str, addresses: list[tuple[str, str]]) -> tuple[dict[str, str | None], int]:
            self.dns.append((resolver, addresses))
            return {mac: "printer.lan" if mac == PRINTER else None for mac, _ip in addresses}, len(addresses)

        self.woken: list[list[str]] = []

        async def resolve(targets: list[str]) -> int:
            self.woken.append(targets)
            return len(targets)

        for patch in (mock.patch.object(names, "netbios_name", netbios), mock.patch.object(names, "resolve_addresses", resolve), mock.patch.object(names, "reverse_names", reverse),
                      mock.patch.object(names, "SnmpReader", Snmp), mock.patch.object(names, "LOOK_EVERY", 0.01)):
            patch.start()
            self.addCleanup(patch.stop)
        self.names = Names(self.clock, self.changed, self.read_host, self.read_neighbours)

    async def test_each_device_is_asked_once_a_day_and_what_it_says_is_kept_by_way(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 5.0), Neighbour(PHONE, "192.168.1.11", 5.0)]
        await self.working(self.names)
        found = await self.finds(self.names, lambda devices: len(devices) == 2, "both devices")
        self.assertEqual(found, [
            {"ip": "192.168.1.10", "mac": PRINTER, "dns": "printer.lan", "snmp": "printer", "description": "Demo OS 1", "manufacturer": "Acme", "model": "P1",
             "at": 1_700_001_000},
            {"ip": "192.168.1.11", "mac": PHONE, "netbios": "LAPTOP", "at": 1_700_001_000}])
        self.assertEqual((self.netbios, [resolver for resolver, _ in self.dns]), (["192.168.1.10", "192.168.1.11"], ["192.168.1.1"]))
        self.neighbours.append(Neighbour("02:00:5e:00:00:12", "192.168.1.12", 1.0))
        await until(lambda: len(self.netbios) == 3, "the one that arrived")
        self.assertEqual(self.netbios[-1], "192.168.1.12", "the others were asked today")
        self.time[0] += 86_401
        await until(lambda: len(self.netbios) == 6, "the next day")
        self.assertEqual(self.names.report(), {"every": 86400, "count": 2}, "one that says nothing is not listed")

    async def test_the_kernel_learns_who_is_there_once_a_day_without_the_sweep(self) -> None:
        await self.working(self.names)
        await until(lambda: bool(self.woken), "the addresses resolved")
        own = str(HOST.networks[0].address.ip)
        self.assertEqual((len(self.woken[0]), own in self.woken[0]), (HOST.networks[0].address.network.num_addresses - 3, False))
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.woken), 1)
        self.time[0] += 86_400
        await until(lambda: len(self.woken) == 2, "the next day")

    async def test_a_shorter_rhythm_asks_again_the_devices_that_are_due(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 5.0)]
        await self.working(self.names)
        await until(lambda: len(self.netbios) == 1, "the first question")
        self.time[0] += 3_700
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.netbios), 1, "asked an hour ago, once a day")
        self.names.tune(Settings(ask_every=3_600))
        await until(lambda: len(self.netbios) == 2, "due every hour")
        self.assertEqual(self.names.report()["every"], 3_600)

    async def test_only_a_device_that_is_there_on_a_network_of_the_host_is_asked(self) -> None:
        self.host = BOTH
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 5000.0), Neighbour(PHONE, "172.17.0.3", 1.0), Neighbour("02:00:5e:00:aa:01", "192.168.1.5", 0.0),
                           Neighbour("02:00:5e:00:00:13", "10.0.0.3", 1.0)]
        await self.working(self.names)
        await until(lambda: self.netbios, "the question")
        self.assertEqual(self.netbios, ["10.0.0.3"])
        self.assertEqual([(resolver, len(asked)) for resolver, asked in self.dns], [("192.168.1.1", 0), ("10.0.0.1", 1)], "each network has its own router")

    async def test_fifty_at_a_time(self) -> None:
        self.neighbours = [Neighbour(f"02:00:5e:00:01:{index:02x}", f"192.168.1.{100 + index}", 1.0) for index in range(60)]
        with mock.patch.object(names, "LOOK_EVERY", 3600.0):
            await self.working(self.names)
            await until(lambda: len(self.netbios) == 50, "the first fifty")
        self.assertEqual(len(self.netbios), 50)

    async def test_the_reader_is_given_back_and_a_network_is_needed(self) -> None:
        run = await self.working(self.names)
        run.cancel()
        await until(run.done, "the end")
        self.assertEqual(Snmp.closed, 1)
        self.host = NOWHERE
        await self.refused(self.names, "no_network")

    async def test_a_host_that_left_a_network_asks_again_whoever_is_on_the_next(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 5.0)]
        await self.working(self.names)
        await self.finds(self.names, lambda devices: devices, "the printer")
        self.names.leave(())
        self.assertEqual(self.devices(self.names), [])
        await self.finds(self.names, lambda devices: devices, "the same machine, asked again")

    async def test_a_device_erased_is_asked_again_at_once(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 5.0)]
        await self.working(self.names)
        await self.finds(self.names, bool, "the printer")
        self.names.forget(frozenset({PRINTER}))
        await until(lambda: len(self.netbios) == 2, "the printer asked again")
        await self.finds(self.names, bool, "the printer found again")
