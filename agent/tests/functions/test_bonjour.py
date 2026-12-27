"""Bonjour: what devices announce, read from a real cache fed by hand, and by a real responder on the loopback."""

from __future__ import annotations

import asyncio
from ipaddress import ip_address
from typing import Any
from unittest import mock

from functions.bench import NOWHERE, PRINTER, Bench
from harness import until
from hnc_agent.core.host import Neighbour
from hnc_agent.functions import bonjour
from hnc_agent.functions.bonjour import Bonjour
from zeroconf import DNSAddress, DNSCache, DNSOutgoing, DNSPointer, DNSRecord, DNSService, DNSText, IPVersion, RecordUpdate, ServiceInfo
from zeroconf.asyncio import AsyncZeroconf

KIND, HOSTNAME = "_ipp._tcp.local.", "Printer.local."


def announced(address: str = "192.168.1.10", text: bytes = b"\x07ty=Demo\x0busb_MFG=Acm") -> list[DNSRecord]:
    """What a printer announces: its address, its service, the kind of that service, and what it says of it."""
    name = "Demo printer." + KIND
    return [DNSAddress(HOSTNAME, 1, 1, 120, ip_address(address).packed), DNSService(name, 33, 1, 120, 0, 0, 631, HOSTNAME),
            DNSPointer(KIND, 12, 1, 120, name), DNSText(name, 16, 1, 120, text)]


class Joined:
    """The network as zeroconf gives it, where the test puts what is announced."""

    def __init__(self) -> None:
        self.cache = DNSCache()
        self.listeners: list[Any] = []
        self.sent: list[list[str]] = []
        self.closed = False
        self.zeroconf = self

    async def async_wait_for_start(self) -> None:
        return None

    def async_add_listener(self, listener: Any, question: None) -> None:
        self.listeners.append(listener)

    def async_send(self, out: DNSOutgoing) -> None:
        self.sent.append([question.name for question in out.questions])

    async def async_close(self) -> None:
        self.closed = True

    def expire(self) -> None:
        """Time passes: what was announced holds no more."""
        self.cache.async_remove_records([record for name in self.cache.names() for record in self.cache.async_entries_with_name(name)])

    def hear(self, records: list[DNSRecord]) -> None:
        """One packet: its records reach the listeners, then the cache."""
        for listener in self.listeners:
            listener.async_update_records(self, 0.0, [RecordUpdate(record, None) for record in records])
        self.cache.async_add_records(records)
        for listener in self.listeners:
            listener.async_update_records_complete()


class Heard(Bench):
    def setUp(self) -> None:
        super().setUp()
        self.joined, self.opened = Joined(), []

        def join(**given: Any) -> Joined:
            self.opened.append(given)
            return self.joined

        for patch in (mock.patch.object(bonjour, "AsyncZeroconf", join), mock.patch.object(bonjour, "KINDS_AFTER", 0.01)):
            patch.start()
            self.addCleanup(patch.stop)
        self.bonjour = Bonjour(self.clock, self.changed, self.read_host, self.read_neighbours)

    async def test_a_device_that_announces_itself_is_told_with_what_it_says(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 1.0)]
        run = await self.working(self.bonjour)
        self.assertEqual(self.opened, [{"interfaces": ["192.168.1.5"], "ip_version": IPVersion.V4Only}])
        self.joined.hear([DNSPointer(bonjour._KINDS, 12, 1, 120, KIND)])
        self.joined.hear(announced())
        found = await self.finds(self.bonjour, lambda devices: devices and "mac" in devices[0], "the printer and its MAC address")
        self.assertEqual(found, [{"ip": "192.168.1.10", "name": "Printer", "model": "Demo", "manufacturer": "Acm", "services": ["_ipp._tcp · 631"],
                                  "mac": PRINTER, "at": 1_700_001_000}])
        await until(lambda: len(self.joined.sent) >= 4, "the questions of the day")
        await asyncio.sleep(0.05)
        self.assertEqual(self.joined.sent, [[bonjour._KINDS], [KIND]] * 2, "two questions, each sent twice")
        self.assertEqual(self.bonjour.report(), {"every": 86400, "at": 1_700_001_000, "count": 1})
        run.cancel()
        await asyncio.gather(run, return_exceptions=True)
        self.assertTrue(self.joined.closed)

    async def test_what_is_announced_piece_by_piece_ends_up_whole(self) -> None:
        await self.working(self.bonjour)
        for record in announced():
            self.joined.hear([record])
        found = self.devices(self.bonjour)
        self.assertEqual((found[0]["name"], found[0]["services"], found[0]["model"]), ("Printer", ["_ipp._tcp · 631"], "Demo"))

    async def test_what_a_bridge_offers_is_not_the_host(self) -> None:
        def service(kind: str, name: str, text: bytes, port: int = 5000) -> list[DNSRecord]:
            name, kind = f"{name}.{kind}.local.", kind + ".local."
            return [DNSService(name, 33, 1, 120, 0, 0, port, HOSTNAME), DNSPointer(kind, 12, 1, 120, name), DNSText(name, 16, 1, 120, text)]

        def said(*parts: str) -> bytes:
            return b"".join(bytes([len(part)]) + part.encode() for part in parts)

        host = DNSAddress(HOSTNAME, 1, 1, 120, ip_address("192.168.1.10").packed)
        await self.working(self.bonjour)
        # One accessory is the device itself, several are what a bridge offers.
        self.joined.hear([host, *service("_hap._tcp", "One", said("md=Demo lamp", "ci=5"))])
        self.assertEqual(self.devices(self.bonjour)[0]["model"], "Demo lamp")
        self.joined.hear(service("_hap._tcp", "Two", said("md=Demo plug", "ci=7")))
        self.assertNotIn("model", self.devices(self.bonjour)[0], "what was read before several were heard is given up")

    async def test_programs_that_announce_one_device_do_not_speak_in_turn(self) -> None:
        # The scanner of the printer is announced by another program, under a host name of its own.
        kind, host = "_scanner._tcp.local.", "2CCF67E6C33E0000.local."
        scanner = [DNSAddress(host, 1, 1, 120, ip_address("192.168.1.10").packed), DNSService("Scan." + kind, 33, 1, 120, 0, 0, 632, host),
                   DNSPointer(kind, 12, 1, 120, "Scan." + kind), DNSText("Scan." + kind, 16, 1, 120, b"\x07ty=Scan\x0busb_MFG=Oth")]
        for first, second in ((announced(), scanner), (scanner, announced())):
            self.joined.cache = DNSCache()
            self.bonjour = Bonjour(self.clock, self.changed, self.read_host, self.read_neighbours)
            run = await self.working(self.bonjour)
            for records in (first, second):
                self.joined.hear(records)
            whole = self.devices(self.bonjour)
            self.assertEqual(whole, [{"ip": "192.168.1.10", "name": "Printer", "model": "Demo", "manufacturer": "Acm",
                                      "services": ["_ipp._tcp · 631", "_scanner._tcp · 632"], "at": 1_700_001_000}])
            for records in (first, second, first):
                # An announcement holds for two minutes: the other program is no longer in the cache when one speaks alone.
                self.joined.expire()
                self.joined.hear(records)
                self.assertIs(self.devices(self.bonjour), whole, "it says nothing new")
            # Its service told again without its text, to another machine that asked for its port, takes nothing back.
            self.joined.expire()
            self.joined.hear(first[:3])
            self.assertIs(self.devices(self.bonjour), whole)
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)
            self.joined.listeners.clear()

    async def test_what_a_device_stops_announcing_is_given_up(self) -> None:
        def service(kind: str, model: str) -> list[DNSRecord]:
            kind, name = f"{kind}._tcp.local.", f"Demo.{kind}._tcp.local."
            return [DNSAddress(HOSTNAME, 1, 1, 120, ip_address("192.168.1.10").packed), DNSService(name, 33, 1, 120, 0, 0, 80, HOSTNAME),
                    DNSPointer(kind, 12, 1, 120, name), DNSText(name, 16, 1, 120, bytes([len(model) + 3]) + b"md=" + model.encode())]

        await self.working(self.bonjour)
        models = []
        for passed, kind, model in ((0, "_demo", "First"), (90_000, "_other", "Second"), (80_000, "_other", "Second"), (10_000, "_other", "Second")):
            self.time[0] += passed
            self.joined.expire()
            self.joined.hear(service(kind, model))
            models.append(self.devices(self.bonjour)[0]["model"])
        self.assertEqual(models, ["First", "First", "First", "Second"], "once it was asked twice without saying it again")

    async def test_another_device_at_the_address_says_nothing_of_the_former(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 1.0)]
        await self.working(self.bonjour)
        self.joined.hear(announced())
        await self.finds(self.bonjour, lambda devices: devices and "mac" in devices[0], "the printer")
        self.bonjour._finds.name_macs([Neighbour("02:00:5e:00:00:77", "192.168.1.10", 1.0)])
        self.joined.expire()
        self.joined.hear([DNSAddress("Zebra.local.", 1, 1, 120, ip_address("192.168.1.10").packed)])
        self.assertEqual(self.devices(self.bonjour), [{"ip": "192.168.1.10", "mac": "02:00:5e:00:00:77", "name": "Zebra", "at": 1_700_001_000}])

    async def test_nobody_heard_is_told_once_it_has_asked(self) -> None:
        with mock.patch.object(bonjour, "KINDS_AFTER", 0.05):
            await self.working(self.bonjour)
            self.assertEqual(self.bonjour.report(), {"every": 86400, "count": 0}, "it is still asking")
            await until(lambda: "at" in self.bonjour.report(), "the end of the questions")
        self.assertEqual(self.bonjour.report()["count"], 0)

    async def test_only_an_address_of_a_network_of_the_host_counts(self) -> None:
        await self.working(self.bonjour)
        for address in ("8.8.8.8", "172.17.0.3", "10.0.0.9"):
            self.joined.hear(announced(address))
        self.joined.hear([DNSAddress(HOSTNAME, 28, 1, 120, ip_address("fd00::4").packed)])
        self.assertEqual(self.devices(self.bonjour), [])

    async def test_what_a_device_writes_wrong_is_left_aside(self) -> None:
        await self.working(self.bonjour)
        self.joined.hear(announced(text=b"\xff\xff\xfe\x00"))
        self.joined.hear(announced(text=b""))
        self.assertEqual([sorted(item) for item in self.devices(self.bonjour)], [["at", "ip", "name", "services"]])

    async def test_it_takes_a_network(self) -> None:
        self.host = NOWHERE
        await self.refused(self.bonjour, "no_network")

    async def test_a_device_erased_is_heard_again(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 1.0)]
        await self.working(self.bonjour)
        self.joined.hear(announced())
        await self.finds(self.bonjour, lambda devices: devices and "mac" in devices[0], "the printer")
        self.bonjour.forget(frozenset({PRINTER}))
        self.assertEqual(self.devices(self.bonjour), [])
        self.joined.hear(announced())
        self.assertEqual(len(self.devices(self.bonjour)), 1)


class ForReal(Bench):
    async def test_a_real_responder_is_heard_without_being_answered(self) -> None:
        # Two instances of the library on the loopback: one announces a printer, the function listens.
        self.on_loopback()
        responder = AsyncZeroconf(interfaces=["127.0.0.1"], ip_version=IPVersion.V4Only)
        self.addAsyncCleanup(responder.async_close)
        service = ServiceInfo(KIND, "Demo printer." + KIND, port=631, addresses=[ip_address("127.0.0.9").packed], server=HOSTNAME, properties={"ty": "Demo 1"})
        await (await responder.async_register_service(service))
        found = Bonjour(self.clock, self.changed, self.read_host, self.read_neighbours)
        with mock.patch.object(bonjour, "KINDS_AFTER", 0.4):
            await self.working(found)
            for _ in range(8):
                if self.devices(found):
                    break
                await asyncio.sleep(0.25)
            await until(lambda: self.devices(found), "the printer that was asked")
        self.assertEqual([(item["ip"], item["name"], item["services"], item["model"]) for item in self.devices(found)],
                         [("127.0.0.9", "Printer", ["_ipp._tcp · 631"], "Demo 1")])
