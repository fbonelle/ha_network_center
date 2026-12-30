"""The cable of an access point: lost when its router sees it on Wi-Fi for long enough, found again the same way."""

from __future__ import annotations

from unittest import TestCase

from custom_components.ha_network_center.model.uplinks import CableChange, Uplinks

STABLE = 600


class UplinkTests(TestCase):
    def setUp(self):
        self.uplinks = Uplinks()

    def read(self, medium, *moments, node="hall"):
        return [change for now in moments if (change := self.uplinks.observe(node, medium, now, STABLE)) is not None]

    def test_a_cable_is_lost_then_found_again_each_dated_from_its_first_reading(self):
        self.assertEqual(self.read("wired", 0, 60), [])
        self.assertEqual(self.read("wifi", 100, 400, 699), [])
        self.assertEqual(self.uplinks.lost(), {})
        self.assertEqual(self.read("wifi", 700, 760), [CableChange(True, 100)])
        self.assertEqual(self.uplinks.lost(), {"hall": 100})
        self.assertEqual(self.read("wired", 5000, 5599), [])
        self.assertEqual(self.read("wired", 5600, 5700), [CableChange(False, 5000, 100)])
        self.assertEqual((self.uplinks.lost(), self.uplinks.found), ({}, {"hall": 5000}))

    def test_a_moment_on_wifi_is_no_loss_and_a_silence_says_nothing(self):
        self.read("wired", 0)
        self.read("wifi", 100, 400)
        self.assertEqual(self.read("wired", 500), [])
        self.assertEqual(self.read("wifi", 600, 1100), [], "it counts from the last time it left its cable")
        self.assertEqual(self.read(None, 1150), [])
        self.assertEqual(self.read("wifi", 1200), [CableChange(True, 600)])

    def test_one_never_seen_on_its_cable_loses_nothing(self):
        """The declaration is to review then: nothing happened."""
        self.assertEqual(self.read("wifi", 0, 700, 5000), [])
        self.assertEqual((self.uplinks.known, self.uplinks.dirty), ({}, False))

    def test_a_setting_neither_loses_a_cable_nor_finds_one(self):
        self.read("wired", 0)
        self.read("wifi", 100, 700)
        self.uplinks.dirty = False
        self.uplinks.keep(["hall"])
        self.assertFalse(self.uplinks.dirty)
        self.uplinks.keep([])
        self.assertEqual((self.uplinks.known, self.uplinks.found, self.uplinks.dirty), ({}, {}, True))

    def test_a_restart_is_neither_a_loss_nor_a_return(self):
        self.read("wired", 0)
        self.read("wired", 0, node="attic")
        self.read("wifi", 100, 700)
        stored = self.uplinks.export()
        self.assertEqual(stored, {"hall": 100, "attic": None})
        nodes = {"hall": "hall", "attic": "attic"}
        self.uplinks = Uplinks()
        self.assertEqual(self.uplinks.restore({**stored, "gone": 5}, nodes), 0)
        self.assertEqual((self.uplinks.known, self.uplinks.dirty), ({"hall": 100, "attic": None}, False))
        self.assertEqual(self.read("wifi", 9000, 20000), [], "still lost, already told")
        for damaged, rejected in ((None, 0), ([], 1), ({"hall": "x"}, 1), ({"hall": float("nan"), "attic": True}, 2), ({"hall": 10 ** 400}, 1), ({"hall": -1, "attic": 1e13}, 2)):
            self.uplinks = Uplinks()
            self.assertEqual((self.uplinks.restore(damaged, nodes), self.uplinks.known), (rejected, {}), damaged)
