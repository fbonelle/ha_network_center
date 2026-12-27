"""Bonjour: what devices announce, read from a real cache fed by hand, and by a real responder on the loopback."""

from __future__ import annotations

import asyncio
from ipaddress import ip_address
from typing import Any
from unittest import mock

from functions.bench import NOWHERE, PHONE, PRINTER, Bench
from harness import until
from hnc_agent.core.host import Neighbour
from hnc_agent.functions import bonjour, finds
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

        self.resolved: list[list[str]] = []

        async def resolve(addresses: list[str]) -> int:
            self.resolved.append(list(addresses))
            return len(addresses)

        # The function gathers the packets of an announcement before it keeps them: here each test says when, with `hear`.
        for patch in (mock.patch.object(bonjour, "AsyncZeroconf", join), mock.patch.object(bonjour, "KINDS_AFTER", 0.01),
                      mock.patch.object(bonjour, "HEARD_AFTER", 3600.0), mock.patch.object(finds, "RESOLVED_AFTER", 0.01),
                      mock.patch.object(finds, "resolve_addresses", resolve)):
            patch.start()
            self.addCleanup(patch.stop)
        self.bonjour = Bonjour(self.clock, self.changed, self.read_host, self.read_neighbours)

    async def hear(self, records: list[DNSRecord]) -> None:
        """One packet, and what it says kept, once the kernel was asked who holds the address."""
        self.joined.hear(records)
        await self.bonjour._keep_heard(self.joined.cache)

    async def test_a_device_that_announces_itself_is_told_with_what_it_says(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 1.0)]
        run = await self.working(self.bonjour)
        self.assertEqual(self.opened, [{"interfaces": ["192.168.1.5"], "ip_version": IPVersion.V4Only}])
        await self.hear([DNSPointer(bonjour._KINDS, 12, 1, 120, KIND)])
        await self.hear(announced())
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
            await self.hear([record])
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
        await self.hear([host, *service("_hap._tcp", "One", said("md=Demo lamp", "ci=5"))])
        self.assertEqual(self.devices(self.bonjour)[0]["model"], "Demo lamp")
        await self.hear(service("_hap._tcp", "Two", said("md=Demo plug", "ci=7")))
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
                await self.hear(records)
            whole = self.devices(self.bonjour)
            self.assertEqual(whole, [{"ip": "192.168.1.10", "name": "Printer", "model": "Demo", "manufacturer": "Acm",
                                      "services": ["_ipp._tcp · 631", "_scanner._tcp · 632"], "at": 1_700_001_000}])
            for records in (first, second, first):
                # An announcement holds for two minutes: the other program is no longer in the cache when one speaks alone.
                self.joined.expire()
                await self.hear(records)
                self.assertIs(self.devices(self.bonjour), whole, "it says nothing new")
            # Its service told again without its text, to another machine that asked for its port, takes nothing back.
            self.joined.expire()
            await self.hear(first[:3])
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
            await self.hear(service(kind, model))
            models.append(self.devices(self.bonjour)[0]["model"])
        self.assertEqual(models, ["First", "First", "First", "Second"], "once it was asked twice without saying it again")

    async def test_another_device_at_the_address_says_nothing_of_the_former(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 1.0)]
        await self.working(self.bonjour)
        await self.hear(announced())
        self.assertEqual([(item["mac"], item["model"]) for item in self.devices(self.bonjour)], [(PRINTER, "Demo")])
        # The printer left. A phone took its address, which the kernel learnt from the phone, and announces itself.
        self.time[0] += 3600
        self.neighbours = [Neighbour(PHONE, "192.168.1.10", 60.0)]
        self.joined.expire()
        await self.hear([DNSAddress("Zebra.local.", 1, 1, 120, ip_address("192.168.1.10").packed)])
        self.assertEqual(self.devices(self.bonjour), [{"ip": "192.168.1.10", "mac": PHONE, "name": "Zebra", "at": 1_700_004_600}],
                         "what it announces is told under its own MAC address, and nothing of the printer with it")
        self.assertEqual(self.resolved, [], "the kernel knew both: no packet was sent")

    async def test_what_is_heard_where_nobody_answers_is_not_said_of_the_device_known_there(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 1.0)]
        await self.working(self.bonjour)
        await self.hear(announced())
        printer = self.devices(self.bonjour)
        # Hours later the kernel holds nothing for the address, and something announces itself there.
        self.time[0] += 7200
        self.neighbours = []
        self.joined.expire()
        zebra = [DNSAddress("Zebra.local.", 1, 1, 120, ip_address("192.168.1.10").packed)]
        await self.hear(zebra)
        self.assertEqual(self.resolved, [["192.168.1.10"]], "one empty packet, so that the kernel asks who is there")
        self.assertEqual(self.devices(self.bonjour), printer, "nobody answered: the printer said nothing, and was not seen")
        # The kernel then resolves it: a phone.
        self.neighbours = [Neighbour(PHONE, "192.168.1.10", 0.0)]
        await self.hear(zebra)
        self.assertEqual(self.devices(self.bonjour), [{"ip": "192.168.1.10", "mac": PHONE, "name": "Zebra", "at": 1_700_008_200}])
        # And the printer, back at its address, is the printer again, with nothing of the phone.
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 0.0)]
        self.joined.expire()
        await self.hear(announced())
        self.assertEqual([(item["mac"], item["name"], item["model"]) for item in self.devices(self.bonjour)], [(PRINTER, "Printer", "Demo")])

    async def test_a_device_nobody_knew_is_told_before_the_kernel_resolves_it(self) -> None:
        await self.working(self.bonjour)
        await self.hear(announced())
        self.assertEqual(self.resolved[0], ["192.168.1.10"])
        self.assertEqual([sorted(item) for item in self.devices(self.bonjour)], [["at", "ip", "manufacturer", "model", "name", "services"]],
                         "nothing was known there: it is told, and gets its MAC address once the kernel has it")
        # What the host announces of itself has no neighbour to be asked about.
        self.resolved.clear()
        await self.hear([DNSAddress("Host.local.", 1, 1, 120, ip_address("192.168.1.5").packed)])
        self.assertEqual((self.resolved, [item["name"] for item in self.devices(self.bonjour)]), ([], ["Printer", "Host"]))

    async def test_what_is_heard_is_kept_by_itself_once_its_packets_came(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 1.0)]
        with mock.patch.object(bonjour, "HEARD_AFTER", 0.02):
            await self.working(self.bonjour)
            # One announcement, in three packets.
            for record in announced()[:3]:
                self.joined.hear([record])
            self.assertEqual(self.devices(self.bonjour), [], "its packets are waited for")
            self.joined.hear(announced()[3:])
            found = await self.finds(self.bonjour, len, "the printer")
        self.assertEqual((found[0]["mac"], found[0]["name"], found[0]["model"]), (PRINTER, "Printer", "Demo"), "whole, and under its MAC address")

    async def test_nobody_heard_is_told_once_it_has_asked(self) -> None:
        with mock.patch.object(bonjour, "KINDS_AFTER", 0.05):
            await self.working(self.bonjour)
            self.assertEqual(self.bonjour.report(), {"every": 86400, "count": 0}, "it is still asking")
            await until(lambda: "at" in self.bonjour.report(), "the end of the questions")
        self.assertEqual(self.bonjour.report()["count"], 0)

    async def test_only_an_address_of_a_network_of_the_host_counts(self) -> None:
        await self.working(self.bonjour)
        for address in ("8.8.8.8", "172.17.0.3", "10.0.0.9"):
            await self.hear(announced(address))
        await self.hear([DNSAddress(HOSTNAME, 28, 1, 120, ip_address("fd00::4").packed)])
        self.assertEqual(self.devices(self.bonjour), [])

    async def test_what_a_device_writes_wrong_is_left_aside(self) -> None:
        await self.working(self.bonjour)
        await self.hear(announced(text=b"\xff\xff\xfe\x00"))
        await self.hear(announced(text=b""))
        self.assertEqual([sorted(item) for item in self.devices(self.bonjour)], [["at", "ip", "name", "services"]])

    async def test_it_takes_a_network(self) -> None:
        self.host = NOWHERE
        await self.refused(self.bonjour, "no_network")

    async def test_a_device_erased_is_heard_again(self) -> None:
        self.neighbours = [Neighbour(PRINTER, "192.168.1.10", 1.0)]
        await self.working(self.bonjour)
        await self.hear(announced())
        await self.finds(self.bonjour, lambda devices: devices and "mac" in devices[0], "the printer")
        self.bonjour.forget(frozenset({PRINTER}))
        self.assertEqual(self.devices(self.bonjour), [])
        await self.hear(announced())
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
        # Nobody resolves an address of the loopback: the time the kernel is given for it is cut short.
        with (mock.patch.object(bonjour, "KINDS_AFTER", 0.4), mock.patch.object(bonjour, "HEARD_AFTER", 0.05),
              mock.patch.object(finds, "RESOLVED_AFTER", 0.01)):
            await self.working(found)
            for _ in range(8):
                if self.devices(found):
                    break
                await asyncio.sleep(0.25)
            await until(lambda: self.devices(found), "the printer that was asked")
        self.assertEqual([(item["ip"], item["name"], item["services"], item["model"]) for item in self.devices(found)],
                         [("127.0.0.9", "Printer", ["_ipp._tcp · 631"], "Demo 1")])
