"""A sweep gives every frequency its whole time, and a radio it missed is looked for again soon."""

from __future__ import annotations

import asyncio
import dataclasses
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hnc_listener import service as service_module
from hnc_listener.config import load
from hnc_listener.frames import RadioBeacon
from hnc_listener.hopper import RETRY_UNHEARD_AFTER, RETRY_UNHEARD_FIRST, HopPlan
from hnc_listener.service import Service
from synthetic import AP_5, AP_6, AP_24, OTHER_AP, SSID
from test_service import BASE, _Broker, _Capture, _Card, _in_session, _until

DECLARED = frozenset({AP_5, AP_24})
DWELL = 0.05


class _Timed(_Card):
    """A card that notes when each frequency was asked."""

    def __init__(self) -> None:
        super().__init__()
        self.at: list[tuple[int, float]] = []

    async def frequencies(self) -> tuple[int, ...]:
        return (2412, 2437, 5240)

    async def tune(self, frequency: int, width: int = 20, centre: int | None = None) -> None:
        self.at.append((frequency, asyncio.get_running_loop().time()))
        await super().tune(frequency, width, centre)


class WholeTime(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "HEALTH_FILE": str(Path(folder.name) / "health")})
        self.config = dataclasses.replace(config, dwell=DWELL)
        for name, value in (("_TICK", 0.01), ("_HEALTH_EVERY", 0.01), ("_RESTORE_QUIET", 0.01), ("_RESTORE_LONGEST", 0.05),
                            ("_RECONNECT_FIRST", 0.01), ("_RECONNECT_LONGEST", 0.02), ("Capture", _Capture)):
            patch = mock.patch.object(service_module, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    async def test_radios_found_during_a_sweep_take_no_time_from_the_frequencies_that_follow(self) -> None:
        broker, card = _Broker(), _Timed()
        found = Service(self.config, card=card)  # type: ignore[arg-type]
        found._mqtt_client = lambda: broker  # type: ignore[method-assign,assignment,return-value]
        stop = asyncio.Event()
        run = asyncio.create_task(found.run(stop))
        try:
            await _until(lambda: _in_session(broker), "the session")
            broker.send(f"{BASE}/bssids/1/set", "02005e000001 02005e000002 02005e000003")
            capture = _Capture.last
            assert capture is not None
            await _until(lambda: card.at and card.at[-1][0] == 2412, "the sweep on its first frequency")
            # Radios heard while the card has just come to that frequency (frames received a
            # moment before, where the card was): each one found wakes the plan.
            capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 20, "wifi6"))
            await asyncio.sleep(0.005)
            capture.deliver(RadioBeacon(AP_6, 5240, SSID, 48, 20, "wifi6"))
            await _until(lambda: len(card.at) >= 3, "the next two frequencies")
        finally:
            stop.set()
            await run
        (first, started), (second, moved), (_third, moved_again) = card.at[:3]
        self.assertEqual((first, second), (2412, 2437))
        self.assertGreaterEqual(moved - started, DWELL * 0.9, "the first frequency kept its whole time")
        self.assertGreaterEqual(moved_again - moved, DWELL * 0.9, "and so did the next one")


    async def test_a_sweep_is_short_and_the_channels_of_the_declared_radios_keep_their_whole_time(self) -> None:
        broker, card = _Broker(), _Timed()
        with mock.patch.object(service_module, "_SWEEP_DWELL", 0.01):
            found = Service(dataclasses.replace(self.config, dwell=0.15), card=card)  # type: ignore[arg-type]
            found._mqtt_client = lambda: broker  # type: ignore[method-assign,assignment,return-value]
            stop = asyncio.Event()
            run = asyncio.create_task(found.run(stop))
            try:
                await _until(lambda: _in_session(broker), "the session")
                broker.send(f"{BASE}/bssids/1/set", "02005e000001 02005e000002")
                capture = _Capture.last
                assert capture is not None
                await _until(lambda: len(card.at) >= 3, "a sweep of the three frequencies")
                swept = [at for _frequency, at in card.at[:3]]
                self.assertLess(swept[2] - swept[0], 0.15, "a sweep never takes the time of the declared radios")
                capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 20, "wifi6"), RadioBeacon(AP_24, 2412, SSID, 1, 20, "wifi6"))
                await _until(lambda: found._listening == (2412, 5240), "the two channels of the radios")
                told = len(card.at)
                await _until(lambda: len(card.at) >= told + 3, "three changes of channel")
            finally:
                stop.set()
                await run
        times = [at for _frequency, at in card.at[told:told + 3]]
        for before, after in zip(times, times[1:], strict=False):
            self.assertGreaterEqual(after - before, 0.15 * 0.9, "each channel keeps its whole time")


class SoonAgain(unittest.TestCase):
    def test_a_bssid_a_sweep_missed_is_looked_for_again_soon_then_less_and_less_often(self) -> None:
        plan, heard = HopPlan((2412, 5240)), {AP_5: (5240, 0.0)}
        now, waits = 0.0, []
        for _ in range(8):
            plan.swept(now, DECLARED, frozenset({AP_5}))
            waits.append(plan.retry_after(AP_24))
            heard = {AP_5: (5240, now + waits[-1])}
            self.assertFalse(plan.cycle(now + waits[-1] - 1, DECLARED, {AP_5: (5240, now + waits[-1] - 1)})[1], "not before its wait")
            self.assertEqual((plan.cycle(now + waits[-1], DECLARED, heard)[1], plan.reason), (True, "radio_not_found"))
            now += waits[-1]
        self.assertEqual(waits, [60.0, 120.0, 240.0, 480.0, 960.0, 1800.0, 1800.0, 1800.0])
        self.assertEqual((waits[0], waits[-1]), (RETRY_UNHEARD_FIRST, RETRY_UNHEARD_AFTER))
        self.assertEqual(plan.retry_after(AP_5), RETRY_UNHEARD_FIRST, "a radio that is found has missed nothing")

    def test_a_bssid_never_found_waits_the_longest_time_for_ever(self) -> None:
        plan = HopPlan((2412, 5240))
        for sweep in range(3000):
            plan.swept(float(sweep), DECLARED, frozenset({AP_5}))
        self.assertEqual(plan.retry_after(AP_24), 1800.0, "weeks of missed sweeps: the wait is the longest one, and nothing fails")
        self.assertEqual(plan.retry_after(AP_5), 60.0)

    def test_a_bssid_found_again_starts_from_the_first_wait_and_one_no_longer_declared_is_forgotten(self) -> None:
        plan = HopPlan((2412, 5240))
        for now in (0.0, 60.0, 180.0):
            plan.swept(now, DECLARED | {OTHER_AP}, frozenset({AP_5}))
        self.assertEqual((plan.retry_after(AP_24), plan.missed), (240.0, {AP_24: 3, OTHER_AP: 3}))
        plan.swept(420.0, DECLARED, DECLARED)
        self.assertEqual((plan.retry_after(AP_24), plan.missed), (RETRY_UNHEARD_FIRST, {}))


if __name__ == "__main__":
    unittest.main()
