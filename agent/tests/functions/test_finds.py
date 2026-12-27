"""What a function keeps of the devices it found."""

from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from hnc_agent.core.clock import Clock
from hnc_agent.core.host import Neighbour
from hnc_agent.functions import finds
from hnc_agent.functions.finds import DEVICES_LIMIT, KEPT_FOR, TEXT_LIMIT, TIMES_EVERY, Finds, text

MAC = "02:00:5e:00:00:10"


class Kept(unittest.TestCase):
    def setUp(self) -> None:
        self.now, self.changes = 1000.0, 0
        self.finds = Finds(Clock(lambda: self.now, lambda: self.now), self.changed)

    def changed(self) -> None:
        self.changes += 1

    def test_what_a_device_did_not_say_again_is_kept_from_before(self) -> None:
        self.finds.see("192.168.1.10", {"name": "printer", "model": None}, mac="02:00:5e:00:00:10")
        self.finds.see("192.168.1.10", {"name": None, "model": "Demo 1"})
        self.assertEqual(self.finds.devices(), [{"ip": "192.168.1.10", "mac": "02:00:5e:00:00:10", "name": "printer", "model": "Demo 1", "at": 1000}])
        self.assertEqual(self.finds.known("192.168.1.10"), {"mac": "02:00:5e:00:00:10", "name": "printer", "model": "Demo 1"})
        self.assertIsNone(self.finds.known("192.168.1.11"))

    def test_another_device_at_the_same_address_takes_nothing_of_the_former_one(self) -> None:
        self.finds.see("192.168.1.10", {"name": "printer"}, mac="02:00:5e:00:00:10")
        self.finds.see("192.168.1.10", {}, mac="02:00:5e:00:00:11")
        self.assertEqual(self.finds.devices(), [{"ip": "192.168.1.10", "mac": "02:00:5e:00:00:11", "at": 1000}])

    def test_a_device_seen_before_it_had_an_address_is_one_device_once_it_has_one(self) -> None:
        self.finds.see("02:00:5e:00:00:10", {"hostname": "phone"}, mac="02:00:5e:00:00:10")
        self.assertEqual(self.finds.devices(), [{"mac": "02:00:5e:00:00:10", "hostname": "phone", "at": 1000}])
        self.finds.see("192.168.1.10", {}, mac="02:00:5e:00:00:10")
        self.assertEqual(self.finds.devices(), [{"ip": "192.168.1.10", "mac": "02:00:5e:00:00:10", "hostname": "phone", "at": 1000}])

    def test_a_device_that_says_nothing_new_is_told_now_and_then_only(self) -> None:
        self.finds.see("192.168.1.10", {"name": "printer"})
        told = self.finds.devices()
        self.assertEqual(self.changes, 1)
        self.now += 60
        self.finds.see("192.168.1.10", {"name": "printer"})
        self.assertEqual((self.changes, self.finds.devices()), (1, told), "another function that speaks does not bring it along")
        self.now += TIMES_EVERY
        self.finds.see("192.168.1.10", {"name": "printer"})
        self.assertEqual((self.changes, self.finds.devices()[0]["at"]), (2, 1360))
        self.finds.see("192.168.1.10", {"name": "printer-2"})
        self.assertEqual((self.changes, self.finds.devices()[0]["name"]), (3, "printer-2"), "news leaves at once")

    def test_the_devices_kept_are_bounded_in_number_and_in_time(self) -> None:
        for index in range(DEVICES_LIMIT + 1):
            self.now += 1
            self.finds.see(f"10.0.{index // 256}.{index % 256}", {})
        self.assertEqual(len(self.finds), DEVICES_LIMIT)
        self.assertIsNone(self.finds.known("10.0.0.0"), "the one not seen for the longest left")
        self.now += KEPT_FOR - 10
        self.finds.see("10.0.0.7", {})
        self.now += 11
        self.assertEqual([item["ip"] for item in self.finds.devices() if item["at"] < self.now - KEPT_FOR], [])
        self.assertIn("10.0.0.7", [item["ip"] for item in self.finds.devices()])

    def test_the_kernel_gives_the_mac_address_without_making_the_device_younger(self) -> None:
        self.finds.see("192.168.1.10", {"name": "printer"})
        self.now += 50
        self.finds.name_macs([Neighbour("02:00:5e:00:00:10", "192.168.1.10", 3.0), Neighbour("02:00:5e:00:00:11", "192.168.1.11", 3.0)])
        self.assertEqual(self.finds.devices(), [{"ip": "192.168.1.10", "mac": "02:00:5e:00:00:10", "name": "printer", "at": 1000}])

    def test_a_device_that_takes_an_address_holds_no_other(self) -> None:
        for ip in ("192.168.1.10", "192.168.1.11"):
            self.finds.see(ip, {}, mac=MAC)
        self.finds.see("192.168.1.12", {}, mac="02:00:5e:00:00:99")
        self.finds.only_at("192.168.1.11", MAC)
        self.assertEqual([item["ip"] for item in self.finds.devices()], ["192.168.1.11", "192.168.1.12"])

    def test_a_device_erased_leaves_nothing(self) -> None:
        self.finds.see("192.168.1.10", {"name": "printer"}, mac="02:00:5e:00:00:10")
        self.finds.see("192.168.1.11", {"name": "phone"}, mac="02:00:5e:00:00:11")
        self.finds.devices()
        self.finds.forget(frozenset({"02:00:5e:00:00:10"}))
        self.assertEqual([item["ip"] for item in self.finds.devices()], ["192.168.1.11"])


class Named(unittest.IsolatedAsyncioTestCase):
    async def test_a_device_the_kernel_never_spoke_with_gets_one_packet_and_its_mac_address(self) -> None:
        now, asked, known = [1000.0], [], [Neighbour("02:00:5e:00:00:11", "192.168.1.11", 1.0)]
        found = Finds(Clock(lambda: now[0], lambda: now[0]), lambda: None)

        async def read() -> list[Neighbour]:
            return list(known)

        async def resolve(targets: list[str]) -> int:
            asked.append(targets)
            known.extend(Neighbour(MAC, ip, 0.0) for ip in targets)
            return len(targets)

        with mock.patch.object(finds, "resolve_addresses", resolve), mock.patch.object(finds, "RESOLVED_AFTER", 0):
            found.see("192.168.1.9", {})
            now[0] += 400
            for ip in ("192.168.1.10", "192.168.1.11"):
                found.see(ip, {})
            await finds.name_macs(found, read, 300)
            self.assertEqual(asked, [["192.168.1.10"]], "neither the one the kernel knows, nor the one not seen lately")
            self.assertEqual([item.get("mac") for item in found.devices()], [None if ip == "192.168.1.9" else mac for ip, mac in (
                ("192.168.1.10", MAC), ("192.168.1.11", "02:00:5e:00:00:11"), ("192.168.1.9", None))])
            await finds.name_macs(found, read, 300)
            self.assertEqual(len(asked), 1)

    async def test_who_holds_an_address_is_asked_of_the_kernel_and_of_the_network_only_when_it_does_not_know(self) -> None:
        table, asked, reads = {"192.168.1.10": MAC}, list[list[str]](), [0]

        async def read() -> list[Neighbour]:
            reads[0] += 1
            return [Neighbour(mac, ip, 3600.0) for ip, mac in table.items()]

        async def resolve(targets: list[str]) -> int:
            asked.append(targets)
            table.update({"192.168.1.11": "02:00:5e:00:00:11"})
            return len(targets)

        with mock.patch.object(finds, "resolve_addresses", resolve), mock.patch.object(finds, "RESOLVED_AFTER", 0):
            self.assertEqual(await finds.holders([], read), {})
            self.assertEqual(reads[0], 0, "nothing to ask, nothing read")
            self.assertEqual(await finds.holders(["192.168.1.10"], read), {"192.168.1.10": MAC})
            self.assertEqual(asked, [], "the kernel follows an address it knows, however long ago it last heard its device")
            held = await finds.holders({"192.168.1.12", "192.168.1.11", "192.168.1.10"}, read)
            self.assertEqual(asked, [["192.168.1.11", "192.168.1.12"]], "one packet to each address it does not know")
            self.assertEqual(held, {"192.168.1.10": MAC, "192.168.1.11": "02:00:5e:00:00:11"}, "an address nobody answers at is left out")

    async def test_a_device_gets_its_mac_address_soon_after_it_is_found(self) -> None:
        found, table = Finds(Clock(lambda: 1000.0, lambda: 1000.0), lambda: None), dict[str, str]()

        async def read() -> list[Neighbour]:
            return [Neighbour(mac, ip, 0.0) for ip, mac in table.items()]

        async def resolve(targets: list[str]) -> int:
            # The kernel takes a moment to resolve an address: what is read at once does not hold it yet.
            asyncio.get_running_loop().call_later(0.02, table.update, {ip: MAC for ip in targets})
            return len(targets)

        with (mock.patch.object(finds, "resolve_addresses", side_effect=resolve) as asked, mock.patch.object(finds, "RESOLVED_AFTER", 0.05),
              mock.patch.object(finds, "NAMED_AFTER", 0.01)):
            naming = asyncio.create_task(finds.keep_named(found, read, 60))
            self.addCleanup(naming.cancel)
            for ip in ("192.168.1.10", "192.168.1.11"):
                # The second one comes while nothing is left to do.
                await asyncio.sleep(0.02)
                found.see(ip, {})
                async with asyncio.timeout(2):
                    while (found.known(ip) or {}).get("mac") != MAC:  # noqa: ASYNC110
                        await asyncio.sleep(0.005)  # what is waited for is a state, which no event tells
            self.assertEqual([call.args[0] for call in asked.call_args_list], [["192.168.1.10"], ["192.168.1.11"]])


class Texts(unittest.TestCase):
    def test_a_text_is_one_bounded_line_that_can_be_printed(self) -> None:
        self.assertEqual(text("  Salon\n de\tl’étage\x00 \x1b[31m "), "Salon de l’étage [31m")
        self.assertEqual(len(text("a" * 10_000) or ""), TEXT_LIMIT)
        for nothing in (None, "", " \n", "\x00", b"name", 7, ["name"]):
            with self.subTest(nothing=nothing):
                self.assertIsNone(text(nothing))
