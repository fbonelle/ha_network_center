"""The analyses of the channels: read from a listener, asked on its topic, kept for a day and published."""

import asyncio
import json
import random
import sys
import unittest
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.model.channel_usage import Usage
from custom_components.ha_network_center.panel import insight_commands
from custom_components.ha_network_center.runtime import channel_watch
from custom_components.ha_network_center.runtime.channel_watch import ChannelWatch
from custom_components.ha_network_center.sources.channel_analysis import Analysis, analysis_command, read_analysis
from custom_components.ha_network_center.sources.listeners import Listener, ListenerIndex

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent" / "src"))
from hnc_agent.wifi.airtime import Occupancy  # noqa: E402
from hnc_agent.wifi.contract import Contract, analysis_payload  # noqa: E402

NOW = 1_798_000_000.0
FIRST, SECOND = "02005e00ff01", "02005e00ff02"
ONE = (Occupancy(2412, 22, 14, None, 55, 3),)


def told(state="done", finished=NOW - 60, channels=ONE, started=NOW - 180, expected=120.0):
    """What a listener publishes, as Home Assistant holds it: the state apart, the rest as attributes."""
    payload = json.loads(analysis_payload(state, dwell=3.0, expected=expected, started=started, finished=finished, channels=channels))
    return payload.pop("state"), payload


class World:
    def __init__(self, *listeners):
        self.states, self.listeners = {}, {}
        for listener in listeners or (FIRST,):
            self.listeners[listener] = Listener(listener, status=f"sensor.{listener}_status", analysis=f"sensor.{listener}_analysis")
            self.say(f"sensor.{listener}_status", "listening")
            self.say(f"sensor.{listener}_analysis", "idle")
        self.hass = SimpleNamespace(states=SimpleNamespace(get=self.states.get), services=SimpleNamespace(async_call=AsyncMock()))

    def say(self, entity, state, attributes=None, changed=NOW):
        self.states[entity] = SimpleNamespace(state=state, attributes=attributes or {}, last_changed=datetime.fromtimestamp(changed, UTC))

    def analysis(self, listener=FIRST, **fields):
        self.say(f"sensor.{listener}_analysis", *told(**fields))

    def index(self):
        return ListenerIndex(self.listeners)

    def read(self, now=NOW):
        return read_analysis(self.hass, self.index(), now)


class ReadTests(unittest.TestCase):
    def test_a_share_is_the_highest_of_what_each_way_measured(self):
        world = World()
        world.analysis(channels=(Occupancy(2412, 22, 14, None, 55, 3), Occupancy(5180, 9, 9, 12, None, 0), Occupancy(5955, 40, 60, 10, 20, 1)))
        [found] = world.read()
        self.assertEqual(found.channels, ((2.4, 1, 55, 14, 3), (5, 36, 12, 9, 0), (6, 1, 40, 40, 1)), "what is the home's is never more than the whole")
        self.assertEqual((found.state, found.ready, found.finished), ("done", True, NOW - 60))

    def test_a_channel_written_twice_is_read_once_and_channels_alike_are_all_kept(self):
        world = World()
        world.analysis(channels=(Occupancy(2412, 10, 5, None, None, 1), Occupancy(2437, 10, 5, None, None, 1), Occupancy(5180, 10, 5, None, None, 1),
                                 Occupancy(2412, 30, 5, None, None, 2)))
        self.assertEqual(world.read()[0].channels, ((2.4, 1, 30, 5, 2), (2.4, 6, 10, 5, 1), (5, 36, 10, 5, 1)))

    def test_an_analysis_that_runs_says_when_it_ends_and_one_that_died_is_over(self):
        world = World()
        world.analysis(state="running", finished=None, channels=())
        [found] = world.read()
        self.assertEqual((found.state, found.ready, found.ends), ("running", False, NOW + 120), "a beginning further back than an analysis lasts is a clock that is not on time")
        [found] = world.read(NOW + 3600)
        self.assertEqual((found.state, found.ready), ("failed", True))

    def test_a_listener_whose_clock_is_not_on_time_is_read_all_the_same(self):
        world = World()
        for off in (-7200, -90, 45, 7200):
            world.analysis(state="running", finished=None, channels=(), started=NOW + off)
            [found] = world.read(NOW + 30)
            self.assertEqual((found.state, found.ends), ("running", NOW + 120 + (off if off == -90 else 0)), off)
            world.analysis(finished=NOW + off)
            [found] = world.read(NOW + 30)
            self.assertEqual((found.state, found.finished), ("done", NOW + off), off)
        world.analysis(finished=NOW + 2 * 86400)
        self.assertEqual(world.read()[0].state, "idle", "further than a day ahead, it is no time")

    def test_a_listener_that_cannot_analyse_is_not_read_and_one_offline_is_not_ready(self):
        world = World(FIRST, SECOND)
        world.listeners[FIRST].analysis = None
        self.assertEqual([item.listener_id for item in world.read()], [SECOND])
        world.say(f"sensor.{SECOND}_status", "unavailable")
        world.analysis(SECOND)
        self.assertEqual(world.read(), [Analysis(SECOND, "idle", False)], "what an offline listener left is not read")

    def test_whatever_is_written_is_read_without_failing(self):
        chance, world = random.Random(1225), World()
        odd = [None, True, -1, 1e999, float("nan"), "12", [], {}, 10**400, 101, 55, 1, "2.4", "5", "7", 2.4]
        for _ in range(3000):
            state, payload = told()
            payload["channels"] = chance.choice([odd, None, "x", [{key: chance.choice(odd) for key in ("band", "channel", "heard", "own", "counted", "announced", "networks")}
                                                                  for _ in range(4)]])
            for key in chance.sample(["finished_ts", "started_ts", "expected_s"], 2):
                payload[key] = chance.choice(odd)
            world.say(f"sensor.{FIRST}_analysis", chance.choice([state, "running", "done", "strange", "failed"]), payload)
            for item in world.read():
                for band, channel, busy, own, networks in item.channels:
                    self.assertTrue(band in (2.4, 5, 6) and 0 <= own <= busy <= 100 and networks >= 0 and channel > 0)

    def test_the_command_goes_to_the_topic_the_contract_of_the_listener_names(self):
        contract = Contract(FIRST, "", "en", "Wi-Fi listener (Docker)")
        self.assertEqual(analysis_command(FIRST), (contract.analysis_command_topic, "start"))


class WatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.world = World(FIRST, SECOND)
        self.stored = None
        self.store = SimpleNamespace(async_load=AsyncMock(side_effect=lambda: self.stored), async_delay_save=MagicMock())
        with patch.object(channel_watch, "analysis_store", return_value=self.store):
            self.watch = ChannelWatch(self.world.hass, "entry", self.world.index)
        # The entry of Home Assistant keeps its background tasks, to cancel them at an unload.
        self.tasks = []

        def keep(hass, work, name):
            self.tasks.append(asyncio.create_task(work, name=name))
        self.entry = SimpleNamespace(async_create_background_task=keep)

    async def test_an_analysis_is_kept_once_and_told(self):
        await self.watch.load()
        self.world.analysis()
        self.watch.follow(NOW)
        self.watch.follow(NOW + 5)
        self.assertEqual(self.store.async_delay_save.call_count, 1, "the same one again writes nothing")
        self.assertTrue(self.watch.waiting)
        self.assertEqual(self.store.async_delay_save.call_args.args[0](), self.watch.payload())
        self.assertFalse(self.watch.waiting)
        self.assertEqual(self.watch.usage(NOW), {(2.4, 1): Usage(55, 14, 3, 55)})
        self.assertEqual(self.watch.published(NOW), {"hourly": False, "ready": True, "at": NOW - 60, "passes": 1})
        # The same message after a restart is no other analysis.
        self.stored = json.loads(json.dumps(self.watch.payload()))
        await self.watch.load()
        self.watch.follow(NOW + 10)
        self.assertEqual(self.watch.published(NOW)["passes"], 1)

    async def test_the_analyses_of_a_day_are_read_together_and_two_listeners_make_one(self):
        await self.watch.load()
        for hours, busy in ((30, 90), (10, 20), (0, 40)):
            at = NOW - hours * 3600
            self.world.analysis(FIRST, finished=at, channels=(Occupancy(2412, busy, 0, None, None, 1),))
            self.world.analysis(SECOND, finished=at + 30, channels=(Occupancy(2412, busy + 10, 5, None, None, 2),))
            self.watch.follow(at + 40)
        self.assertEqual(self.watch.published(NOW)["passes"], 2, "the one of the day before is gone")
        self.assertEqual(self.watch.usage(NOW), {(2.4, 1): Usage(40, 5, 2, 50)})
        self.assertEqual(self.watch.usage(NOW + 31 * 86400), {}, "after a month nothing is said of it")

    async def test_a_listener_whose_clock_was_put_right_is_still_read(self):
        await self.watch.load()
        self.world.analysis(finished=NOW + 3600)
        self.watch.follow(NOW)
        self.world.analysis(finished=NOW + 1200)
        for later in (1260, 1265):
            self.watch.follow(NOW + later)
        self.assertEqual(self.watch.published(NOW + 1300), {"hourly": False, "ready": True, "at": NOW + 1200, "passes": 2},
                         "an analysis dated before the last one, whose clock ran an hour ahead, is another one")
        self.assertEqual(self.store.async_delay_save.call_count, 2)

    async def test_the_old_analysis_a_listener_still_tells_writes_nothing(self):
        await self.watch.load()
        self.world.analysis(SECOND, finished=NOW - 30 * 3600)
        self.watch.follow(NOW - 30 * 3600)
        self.world.analysis(FIRST)
        for later in (0, 5, 10):
            self.watch.follow(NOW + later)
        self.assertEqual(self.watch.published(NOW)["passes"], 1)
        self.assertEqual(self.store.async_delay_save.call_count, 2, "out of the last day, it is not kept again at each refresh")

    async def test_one_that_runs_or_fails_is_told(self):
        await self.watch.load()
        self.world.analysis(state="running", finished=None, channels=(), started=NOW)
        self.watch.follow(NOW)
        self.assertEqual(self.watch.published(NOW), {"hourly": False, "ready": True, "ends": NOW + 120}, "the other listener is ready")
        self.world.analysis(state="failed", channels=())
        self.watch.follow(NOW)
        self.assertTrue(self.watch.published(NOW)["failed"])
        self.watch.paused = lambda: True
        self.assertFalse(self.watch.published(NOW)["ready"])
        self.watch.enabled = lambda: False
        self.watch.follow(NOW)
        self.assertIsNone(self.watch.published(NOW), "the source turned off reads nothing")

    async def test_what_was_found_stays_while_the_listener_is_away_and_leaves_with_it(self):
        await self.watch.load()
        self.world.analysis()
        self.watch.follow(NOW)
        for listener in (FIRST, SECOND):
            self.world.say(f"sensor.{listener}_status", "unavailable")
        self.watch.follow(NOW + 5)
        self.assertEqual(self.watch.published(NOW), {"hourly": False, "ready": False, "at": NOW - 60, "passes": 1})
        self.assertEqual(self.watch.usage(NOW), {(2.4, 1): Usage(55, 14, 3, 55)})
        self.world.listeners.clear()
        self.watch.follow(NOW + 10)
        self.assertEqual((self.watch.published(NOW), self.watch.usage(NOW)), (None, {}))

    async def test_a_damaged_store_gives_what_can_be_read(self):
        good = {"listener": FIRST, "at": NOW - 60, "finished": NOW - 60, "channels": [[2.4, 1, 30, 10, 2], [2.4, 1, 300, 10, 2], ["x"], [True, 1, 1, 1, 1]]}
        self.watch.follow(NOW)
        for damaged in (None, [], {"passes": "x"}):
            self.stored = damaged
            await self.watch.load()
            self.assertEqual(self.watch.usage(NOW), {})
        self.stored = {"passes": [good, {**good, "at": "yesterday"}, {**good, "finished": 1e300}, {**good, "channels": None}, 5, {**good, "at": True}]}
        with self.assertLogs(channel_watch._LOGGER, "WARNING") as logs:
            await self.watch.load()
        self.assertIn("count=5", logs.output[0])
        self.assertEqual(self.watch.usage(NOW), {(2.4, 1): Usage(30, 10, 2, 30)})

    async def test_every_ready_listener_is_asked(self):
        self.world.analysis(SECOND, state="running", finished=None, started=NOW)
        with patch.object(channel_watch.time, "time", return_value=NOW):
            self.assertEqual(await self.watch.ask(), 1)
        self.world.hass.services.async_call.assert_awaited_once_with(
            "mqtt", "publish", {"topic": f"ha_network_center/listener/{FIRST}/analysis/set", "payload": "start", "qos": 1, "retain": False}, blocking=True)

    async def test_an_unload_ends_the_question_of_the_hour_before_the_next_listener(self):
        async def broker_that_waits(*args, **kwargs):
            await asyncio.sleep(3600)
        self.world.hass.services.async_call.side_effect = broker_that_waits
        with patch.object(channel_watch, "async_track_time_change") as track:
            self.watch.schedule(self.entry)
        self.watch.hourly = True
        with patch.object(channel_watch.time, "time", return_value=NOW):
            for listener in (FIRST, SECOND):
                self.world.analysis(listener)
            track.call_args.args[1](None)
            await asyncio.sleep(0)
        self.assertEqual((len(self.tasks), self.world.hass.services.async_call.call_count), (1, 1))
        self.tasks[0].cancel()
        await asyncio.wait(self.tasks)
        self.assertTrue(self.tasks[0].cancelled())
        self.assertEqual(self.world.hass.services.async_call.call_count, 1)

    async def test_the_hour_asks_only_when_it_is_turned_on(self):
        with patch.object(channel_watch, "async_track_time_change", return_value="end") as track:
            self.assertEqual(self.watch.schedule(self.entry), "end")

        async def hour(now):
            """The hour, then what it left running, as the entry does it."""
            track.call_args.args[1](now)
            await asyncio.gather(*self.tasks)
            self.tasks.clear()
        self.watch.ask = AsyncMock(return_value=1)
        await hour(None)
        self.watch.ask.assert_not_awaited()
        self.watch.hourly = True
        await hour(None)
        self.watch.paused = lambda: True
        await hour(None)
        self.watch.paused, self.watch.enabled = lambda: False, lambda: False
        await hour(None)
        self.assertEqual(self.watch.ask.await_count, 1)
        self.watch.enabled = lambda: True
        self.watch.ask = AsyncMock(side_effect=RuntimeError("broker.test refused 02:00:5e:00:ff:01"))
        with self.assertLogs(channel_watch._LOGGER, "WARNING") as logs:
            await hour(None)
        self.assertIn("RuntimeError", logs.output[0])
        self.assertNotIn("broker.test", logs.output[0])


class CommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.watch = SimpleNamespace(ask=AsyncMock(return_value=1), enabled=lambda: True, paused=lambda: False)
        self.entry = SimpleNamespace(state=ConfigEntryState.LOADED, options={"a": 1}, runtime_data=SimpleNamespace(channel_watch=self.watch))

        def update(entry, options):
            entry.options = options
        self.hass = SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda domain: [self.entry], async_update_entry=MagicMock(side_effect=update)))

    async def ask(self, **message):
        import inspect
        target = MagicMock()
        await inspect.unwrap(insight_commands.analyze_channels)(self.hass, target, {"id": 1, **message})
        return [call.args[1] for call in target.send_error.call_args_list] or "done"

    async def test_an_analysis_is_asked_or_the_reason_told(self):
        self.assertEqual(await self.ask(), "done")
        self.watch.ask.return_value = 0
        self.assertEqual(await self.ask(), ["not_found"])
        self.watch.ask.side_effect = TimeoutError
        with self.assertLogs(insight_commands._LOGGER, "WARNING"):
            self.assertEqual(await self.ask(), ["unavailable"])
        self.watch.paused = lambda: True
        self.assertEqual(await self.ask(), ["not_found"], "nothing is asked during a pause")

    async def test_the_hour_is_saved_once(self):
        for hourly, options in ((False, {"a": 1}), (True, {"a": 1, "channel_analysis_hourly": True}), (True, {"a": 1, "channel_analysis_hourly": True}), (False, {"a": 1})):
            self.assertEqual(await self.ask(hourly=hourly), "done")
            self.assertEqual(self.entry.options, options)
        self.assertEqual(self.hass.config_entries.async_update_entry.call_count, 2)
        self.watch.ask.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
