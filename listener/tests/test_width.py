"""The width of the channel the card listens on: as wide as the radios announce and the card accepts."""

from __future__ import annotations

import asyncio
import dataclasses
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hnc_listener import radio as radio_module
from hnc_listener import service as service_module
from hnc_listener.channels import WIDTHS, wide_centre
from hnc_listener.config import load
from hnc_listener.frames import RadioBeacon
from hnc_listener.radio import Card
from hnc_listener.service import Service
from synthetic import AP_5, AP_24, SSID
from test_service import BASE, _Broker, _Capture, _Card, _in_session, _until


class Blocks(unittest.TestCase):
    def test_the_wide_channel_that_holds_a_channel_is_a_fixed_block_of_its_band(self) -> None:
        for frequency, width, centre in (
            (5180, 40, 5190), (5200, 40, 5190), (5220, 40, 5230), (5240, 40, 5230),
            (5240, 80, 5210), (5260, 80, 5290), (5240, 160, 5250), (5320, 160, 5250),
            (5500, 80, 5530), (5500, 160, 5570), (5640, 160, 5570), (5660, 80, 5690), (5720, 80, 5690),
            (5745, 80, 5775), (5825, 40, 5835), (5955, 80, 5985), (5955, 160, 6025), (6115, 160, 6185),
        ):
            with self.subTest(frequency=frequency, width=width):
                self.assertEqual(wide_centre(frequency, width), centre)

    def test_where_no_wide_channel_exists_there_is_none(self) -> None:
        self.assertIsNone(wide_centre(5660, 160), "channels 132 to 144 hold no 160 MHz channel")
        self.assertIsNone(wide_centre(2437, 40), "2.4 GHz is listened to on 20 MHz")
        self.assertIsNone(wide_centre(5935, 80), "the 6 GHz channel apart belongs to no block")
        self.assertIsNone(wide_centre(7115, 160), "a block that would end beyond the band")
        self.assertEqual([wide_centre(5240, width) for width in (20, 320, 0, 60)], [None] * 4, "a width that is none of the three")
        self.assertEqual(WIDTHS, (160, 80, 40, 20), "the widest first, 20 MHz last")


class Command(unittest.IsolatedAsyncioTestCase):
    async def test_the_card_is_given_the_width_and_the_centre_of_a_wide_channel_only(self) -> None:
        commands: list[tuple[str, ...]] = []

        async def run(operation: str, *command: str) -> str:
            commands.append(command)
            return ""

        with mock.patch.object(radio_module, "_run", run):
            card = Card("wl0")
            await card.tune(5240)
            await card.tune(5240, 80, 5210)
            await card.tune(5240, 80, None)
            await card.tune(2437, 20, 2437)
        self.assertEqual([command[2:] for command in commands], [
            ("wl0", "set", "freq", "5240"), ("wl0", "set", "freq", "5240", "80", "5210"),
            ("wl0", "set", "freq", "5240"), ("wl0", "set", "freq", "2437")])


class Listening(unittest.IsolatedAsyncioTestCase):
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

    async def listen(self, card: _Card, *beacons: RadioBeacon, slot: str = "02005e000001 02005e000002") -> dict[str, object]:
        """Run until the card listens where the radios are; returns what the listener says of itself."""
        broker = _Broker()
        found = Service(self.config, card=card)  # type: ignore[arg-type]
        found._mqtt_client = lambda: broker  # type: ignore[method-assign,assignment,return-value]
        stop = asyncio.Event()
        run = asyncio.create_task(found.run(stop))
        try:
            await _until(lambda: _in_session(broker), "the session")
            broker.send(f"{BASE}/bssids/1/set", slot)
            capture = _Capture.last
            assert capture is not None
            await _until(lambda: len(capture.declared) == len(slot.split()), "the declared BSSIDs")
            for beacon in beacons:
                capture.deliver(beacon)
            frequencies = sorted({beacon.frequency for beacon in beacons})
            await _until(lambda: json.loads(broker.last(f"{BASE}/info") or "{}").get("frequencies") == frequencies
                         and len(json.loads(broker.last(f"{BASE}/info") or "{}").get("widths", [])) == len(frequencies)
                         and found._widths.keys() == set(frequencies), "the pass on the radios")
            await asyncio.sleep(0.05)
            return json.loads(broker.last(f"{BASE}/info") or "{}")
        finally:
            stop.set()
            await run

    async def test_the_card_listens_as_wide_as_the_radio_announces(self) -> None:
        card = _Card()
        info = await self.listen(card, RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"), slot="02005e000001")
        self.assertEqual((info["frequencies"], info["widths"]), ([5240], [80]))
        self.assertIn((5240, 80, 5210), card.asked)
        self.assertNotIn(160, [width for _frequency, width, _centre in card.asked], "never wider than announced")
        # While it looked for the radio, every frequency was listened to on 20 MHz.
        self.assertIn((2412, 20, None), card.asked)

    async def test_a_width_the_card_refuses_is_asked_once_and_the_next_narrower_one_is_used(self) -> None:
        card = _Card(widest=80)
        with self.assertLogs("hnc_listener.service", "WARNING") as logs:
            info = await self.listen(card, RadioBeacon(AP_5, 5240, SSID, 48, 160, "wifi7"), slot="02005e000001")
        self.assertEqual(info["widths"], [80], "the widest the card accepts")
        self.assertEqual(card.asked.count((5240, 160, 5250)), 1, "a refused width is not asked again")
        refusals = [line for line in logs.output if "refused a 160 MHz channel" in line]
        self.assertEqual(len(refusals), 1)
        self.assertIn("frequency=5240", refusals[0])

    async def test_a_card_that_accepts_no_wide_channel_listens_on_20_mhz(self) -> None:
        card = _Card(widest=20)
        with self.assertLogs("hnc_listener.service", "WARNING") as logs:
            info = await self.listen(card, RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"), slot="02005e000001")
        self.assertEqual(info["widths"], [20])
        self.assertEqual(sorted(width for frequency, width, _centre in set(card.asked) if frequency == 5240), [20, 40, 80])
        self.assertEqual(len([line for line in logs.output if "refused a" in line]), 2, "80 then 40, once each")

    async def test_each_frequency_has_its_own_width_and_2_4_ghz_stays_on_20_mhz(self) -> None:
        card = _Card()
        info = await self.listen(card, RadioBeacon(AP_5, 5240, SSID, 48, 320, "wifi7"), RadioBeacon(AP_24, 2412, SSID, 1, 40, "wifi4"))
        self.assertEqual((info["frequencies"], info["widths"]), ([2412, 5240], [20, 160]), "320 MHz is listened to on 160 MHz")
        self.assertNotIn(40, [width for frequency, width, _centre in card.asked if frequency == 2412])

    async def test_a_radio_that_announces_no_width_is_listened_to_on_20_mhz(self) -> None:
        card = _Card()
        info = await self.listen(card, RadioBeacon(AP_5, 5240, SSID, 48, None, None), slot="02005e000001")
        self.assertEqual(info["widths"], [20])
        self.assertEqual({width for _frequency, width, _centre in card.asked}, {20})


if __name__ == "__main__":
    unittest.main()
