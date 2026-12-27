"""What can be set of the agent while it runs, and a wait whose length changes."""

from __future__ import annotations

import asyncio
import json
import time
import unittest
from pathlib import Path

from harness import until
from hnc_agent.core.config import load
from hnc_agent.core.pace import Pace
from hnc_agent.core.settings import BOUNDS, LOG_LEVEL, Settings, read_settings

SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "agent.schema.json").read_text(encoding="utf-8"))["$defs"]["settings"]["properties"]
WITH_A_CARD = Settings(wifi_dwell_ms=1_000, wifi_away_after=900)


class WhatCanBeSet(unittest.TestCase):
    def test_the_bounds_are_those_of_the_contract_and_hold_every_default(self) -> None:
        self.assertEqual({key: (rule["minimum"], rule["maximum"]) for key, rule in SCHEMA.items() if key != LOG_LEVEL}, dict(BOUNDS))
        self.assertEqual(set(WITH_A_CARD.given()), set(SCHEMA))
        for key, (low, high) in BOUNDS.items():
            self.assertLessEqual(low, WITH_A_CARD.given()[key])
            self.assertLessEqual(WITH_A_CARD.given()[key], high)

    def test_the_values_of_its_own_are_those_of_its_environment(self) -> None:
        broker = {"MQTT_HOST": "broker.test"}
        self.assertEqual(load(broker).settings, Settings())
        self.assertNotIn("wifi_dwell_ms", load(broker).settings.given(), "nothing of the Wi-Fi without a card")
        given = load({**broker, "LOG_LEVEL": "debug", "WIFI_INTERFACE": "wlan0", "DWELL_MS": "250", "AWAY_AFTER_SECONDS": "600"}).settings
        self.assertEqual(given, Settings(log_level="DEBUG", wifi_dwell_ms=250, wifi_away_after=600))

    def test_an_order_takes_the_place_of_what_it_names_only(self) -> None:
        offered = WITH_A_CARD.given()
        wanted = read_settings({"log_level": "ERROR", "sweep_every": 900, "of_a_later_version": 3}, offered)
        self.assertEqual(wanted, {"log_level": "ERROR", "sweep_every": 900})
        self.assertEqual(WITH_A_CARD.asked(wanted or {}), Settings(log_level="ERROR", sweep_every=900, wifi_dwell_ms=1_000, wifi_away_after=900))
        self.assertEqual(read_settings({"wifi_dwell_ms": 250}, Settings().given()), {}, "it has no card to set")

    def test_a_value_out_of_its_form_refuses_the_order(self) -> None:
        offered = WITH_A_CARD.given()
        for key, (low, high) in BOUNDS.items():
            for value in (low - 1, high + 1, str(low), float(low), True, None, [low]):
                self.assertIsNone(read_settings({key: value}, offered), f"{key}={value!r}")
            self.assertEqual(read_settings({key: low}, offered), {key: low})
        for value in ("debug", "TRACE", "", None, 10, ["INFO"]):
            self.assertIsNone(read_settings({LOG_LEVEL: value}, offered), repr(value))
        for raw in (None, [], "INFO", 3):
            self.assertIsNone(read_settings(raw, offered), repr(raw))


class AWaitThatChanges(unittest.IsolatedAsyncioTestCase):
    async def wait(self, pace: Pace) -> asyncio.Task[None]:
        task = asyncio.create_task(pace.wait())
        await asyncio.sleep(0.02)
        self.assertFalse(task.done())
        return task

    async def test_it_ends_when_its_time_has_passed(self) -> None:
        started = time.monotonic()
        await Pace(0.05).wait()
        self.assertGreaterEqual(time.monotonic() - started, 0.05)

    async def test_a_shorter_one_counts_from_its_start(self) -> None:
        pace = Pace(3_600)
        task = await self.wait(pace)
        pace.change(0.01)
        await until(task.done, "a wait that is already over")

    async def test_a_longer_one_goes_on(self) -> None:
        pace = Pace(0.05)
        task = await self.wait(pace)
        pace.change(3_600)
        await asyncio.sleep(0.08)
        self.assertFalse(task.done())
        task.cancel()


if __name__ == "__main__":
    unittest.main()
