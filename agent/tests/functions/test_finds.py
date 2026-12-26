"""What a function keeps of the devices it found."""

from __future__ import annotations

import unittest

from hnc_agent.core.clock import Clock
from hnc_agent.core.host import Neighbour
from hnc_agent.functions.finds import DEVICES_LIMIT, KEPT_FOR, TEXT_LIMIT, TIMES_EVERY, Finds, text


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

    def test_a_device_erased_leaves_nothing(self) -> None:
        self.finds.see("192.168.1.10", {"name": "printer"}, mac="02:00:5e:00:00:10")
        self.finds.see("192.168.1.11", {"name": "phone"}, mac="02:00:5e:00:00:11")
        self.finds.devices()
        self.finds.forget(frozenset({"02:00:5e:00:00:10"}))
        self.assertEqual([item["ip"] for item in self.finds.devices()], ["192.168.1.11"])


class Texts(unittest.TestCase):
    def test_a_text_is_one_bounded_line_that_can_be_printed(self) -> None:
        self.assertEqual(text("  Salon\n de\tl’étage\x00 \x1b[31m "), "Salon de l’étage [31m")
        self.assertEqual(len(text("a" * 10_000) or ""), TEXT_LIMIT)
        for nothing in (None, "", " \n", "\x00", b"name", 7, ["name"]):
            with self.subTest(nothing=nothing):
                self.assertIsNone(text(nothing))
