"""A radio that announces a change of channel is listened for where it says it goes."""

from __future__ import annotations

import asyncio
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scapy.layers.dot11 import Dot11Elt

from hnc_listener import service as service_module
from hnc_listener.config import load
from hnc_listener.frames import RadioBeacon, decode
from hnc_listener.hopper import HopPlan
from hnc_listener.service import Service
from hnc_listener.tracker import Tracker
from synthetic import AP_5, AP_24, OTHER_AP, SSID, beacon
from test_service import BASE, _Broker, _Capture, _Card, _in_session, _until

DECLARED = frozenset({AP_5, AP_24})
HT_48 = Dot11Elt(ID=61, info=bytes([48, 0x00]) + bytes(20))


def announced(*elements: Dot11Elt, frequency: int = 5240) -> int | None:
    found = decode(beacon(AP_5, frequency, HT_48, *elements), DECLARED)
    assert isinstance(found, RadioBeacon)
    return found.switch_to


class Announcement(unittest.TestCase):
    def test_a_beacon_says_where_its_radio_is_about_to_go(self) -> None:
        self.assertIsNone(announced(), "no announcement")
        self.assertEqual(announced(Dot11Elt(ID=37, info=bytes([1, 100, 3]))), 5500)
        self.assertEqual(announced(Dot11Elt(ID=37, info=bytes([0, 36, 1]))), 5180)
        # The extended form names an operating class, which says the band.
        self.assertEqual(announced(Dot11Elt(ID=60, info=bytes([1, 121, 100, 5]))), 5500)
        self.assertEqual(announced(Dot11Elt(ID=60, info=bytes([1, 131, 37, 5]))), 6135, "a move to 6 GHz")
        self.assertEqual(announced(Dot11Elt(ID=60, info=bytes([1, 200, 100, 5]))), 5500, "an unknown class stays on the band of the frame")
        self.assertEqual(announced(Dot11Elt(ID=37, info=bytes([1, 36, 3])), Dot11Elt(ID=60, info=bytes([1, 121, 100, 5]))), 5500,
                         "the extended form wins")

    def test_what_announces_nothing(self) -> None:
        for name, element in (("the channel it is on", Dot11Elt(ID=37, info=bytes([1, 48, 3]))),
                              ("a channel that does not exist on the band", Dot11Elt(ID=37, info=bytes([1, 7, 3]))),
                              ("channel zero", Dot11Elt(ID=37, info=bytes([1, 0, 3]))),
                              ("an element cut short", Dot11Elt(ID=37, info=bytes([1, 100]))),
                              ("an extended element cut short", Dot11Elt(ID=60, info=bytes([1, 121, 100]))),
                              ("an extended channel that does not exist", Dot11Elt(ID=60, info=bytes([1, 81, 100, 3])))):
            with self.subTest(name):
                self.assertIsNone(announced(element))


class Remembered(unittest.TestCase):
    def test_the_radio_keeps_the_announcement_until_it_is_heard_there(self) -> None:
        tracker = Tracker(300.0, 7 * 86400.0)
        tracker.set_declared(DECLARED)
        tracker.beacon(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"), 10.0)
        self.assertIsNone(tracker.radios[AP_5].switch_to)
        changes = tracker.beacon(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6", switch_to=5500), 20.0)
        self.assertEqual((tracker.radios[AP_5].switch_to, tracker.radios[AP_5].switch_heard), (5500, 20.0))
        self.assertEqual(changes, [], "an announcement publishes nothing")
        tracker.beacon(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"), 21.0)
        self.assertEqual(tracker.radios[AP_5].switch_to, 5500, "a beacon without it, still on the former channel, keeps it")
        tracker.beacon(RadioBeacon(AP_5, 5500, SSID, 100, 80, "wifi6"), 30.0)
        self.assertIsNone(tracker.radios[AP_5].switch_to, "heard where it said it would go")


class Plan(unittest.TestCase):
    def setUp(self) -> None:
        self.plan = HopPlan((2412, 5240, 5500))
        self.plan.swept(0.0, DECLARED)
        self.heard = {AP_5: (5240, 10.0), AP_24: (2412, 10.0)}

    def test_the_announced_frequency_joins_the_pass_and_the_former_one_stays(self) -> None:
        self.assertEqual(self.plan.cycle(10.0, DECLARED, self.heard), ((2412, 5240), False))
        self.assertEqual(self.plan.cycle(10.0, DECLARED, self.heard, announced={AP_5: 5500}), ((2412, 5240, 5500), False))
        # Followed: the pass is the radio's frequency and the one it goes to.
        self.assertEqual(self.plan.cycle(10.0, DECLARED, self.heard, frozenset({AP_5}), {AP_5: 5500}), ((5240, 5500), False))

    def test_an_announcement_only_adds_a_frequency_the_card_can_listen_on_for_a_radio_it_listens_to(self) -> None:
        for name, told in (("a frequency the card cannot use", {AP_5: 5180}), ("an undeclared BSSID", {OTHER_AP: 5500}),
                           ("the frequency it is on", {AP_5: 5240}), ("nothing", {})):
            with self.subTest(name):
                self.assertEqual(self.plan.cycle(10.0, DECLARED, self.heard, announced=told), ((2412, 5240), False))
        self.assertEqual(self.plan.cycle(10.0, DECLARED, self.heard, frozenset({AP_24}), {AP_5: 5500}), ((2412,), False),
                         "the radio followed is the only one whose announcement counts")
        # A sweep already goes everywhere.
        self.assertEqual(self.plan.cycle(10.0, DECLARED, {}, announced={AP_5: 5500}), ((2412, 5240, 5500), True))


class Run(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "HEALTH_FILE": str(Path(folder.name) / "health")})
        self.config = dataclasses.replace(config, dwell=0.001)
        for name, value in (("_TICK", 0.01), ("_HEALTH_EVERY", 0.01), ("_RESTORE_QUIET", 0.01), ("_RESTORE_LONGEST", 0.05),
                            ("_RECONNECT_FIRST", 0.01), ("_RECONNECT_LONGEST", 0.02), ("Capture", _Capture)):
            patch = mock.patch.object(service_module, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    async def test_the_listener_goes_where_the_radio_says_and_forgets_a_switch_called_off(self) -> None:
        broker, card = _Broker(), _Card()
        card.frequencies = mock.AsyncMock(return_value=(2412, 5240, 5500))  # type: ignore[method-assign]
        found = Service(self.config, card=card)  # type: ignore[arg-type]
        found._mqtt_client = lambda: broker  # type: ignore[method-assign,assignment,return-value]
        stop = asyncio.Event()
        run = asyncio.create_task(found.run(stop))
        try:
            await _until(lambda: _in_session(broker), "the session")
            broker.send(f"{BASE}/bssids/1/set", "02005e000001")
            capture = _Capture.last
            assert capture is not None
            await _until(lambda: len(capture.declared) == 1, "the declared BSSID")
            capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 20, "wifi6"))
            await _until(lambda: found._listening == (5240,), "the pass on the radio")
            with self.assertLogs("hnc_listener.service", "INFO") as logs:
                capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 20, "wifi6", switch_to=5500))
                await _until(lambda: found._listening == (5240, 5500), "the announced frequency in the pass")
            self.assertIn("INFO:hnc_listener.service:Radio announces a change of channel: radio=1.1 band=5 channel=48 to_frequency=5500",
                          logs.output)
            self.assertEqual(len([line for line in logs.output if "announces a change" in line]), 1)
            capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 20, "wifi6", switch_to=5500))
            # Heard on the new channel: the pass is that frequency alone.
            capture.deliver(RadioBeacon(AP_5, 5500, SSID, 100, 20, "wifi6"))
            await _until(lambda: found._listening == (5500,), "the pass on the new frequency")
            # A switch announced then called off is forgotten after its watch.
            capture.deliver(RadioBeacon(AP_5, 5500, SSID, 100, 20, "wifi6", switch_to=5240))
            await _until(lambda: found._listening == (5240, 5500), "the second announcement")
            with mock.patch.object(service_module, "_SWITCH_WATCH", 0.0):
                found._hop_wake.set()
                await _until(lambda: found._listening == (5500,), "the announcement forgotten")
        finally:
            stop.set()
            await run


if __name__ == "__main__":
    unittest.main()
