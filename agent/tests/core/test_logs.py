"""The log of the listener: what each level says, and what none of them may hold."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from harness import Broker, FakeCapture, FakeCard, RunningAgent, at_rest, in_session, quicken, settings, start, until, BASE, LISTENER
from hnc_agent.core import logs
from hnc_agent.wifi.frames import ClientFrame, RadioBeacon
from hnc_agent.wifi.hopper import FULL_SWEEP_EVERY, RETRY_UNHEARD_AFTER, STALE_AFTER, HopPlan
from hnc_agent.wifi.tracker import Action, Change
from synthetic import AP_5, AP_24, CLIENT, SSID, heard_once

# What no line may hold: an address with or without separators, a topic, a network name.
_ADDRESS = re.compile(r"(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b|\b[0-9a-f]{12}\b")
_TOPICS = ("ha_network_center/", "homeassistant/")


class _Talkative(Broker):
    """A broker session whose library logs every topic at DEBUG, as paho-mqtt does."""

    async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        logging.getLogger("mqtt").debug("Sending PUBLISH (d0, q%d, r%d, m1), '%s', ... (%d bytes)", qos, retain, topic, len(payload))
        await super().publish(topic, payload, qos, retain)

    async def subscribe(self, topic: str, qos: int = 0) -> None:
        logging.getLogger("mqtt").debug("Sending SUBSCRIBE (d0, m1) [(b'%s', %d)]", topic, qos)
        await super().subscribe(topic, qos)


class _Records(logging.Handler):
    """Every record of every logger, as the container log would hold it.

    The tests run their event loop in debug mode, which the service never does: what asyncio then
    says of a slow step tells how busy the test machine is, and no container log holds it.
    """

    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.lines: list[tuple[str, str]] = []

    def emit(self, record: logging.LogRecord) -> None:
        if record.name == "asyncio" and record.getMessage().startswith("Executing "):
            return
        self.lines.append((record.levelname, record.getMessage()))

    def at(self, level: str) -> list[str]:
        return [line for name, line in self.lines if name == level]

    def has(self, start: str) -> bool:
        return any(line.startswith(start) for _level, line in self.lines)


def _restore_levels() -> None:
    logging.getLogger(logs.ROOT).setLevel(logging.NOTSET)
    for name in logs.LIBRARIES:
        logging.getLogger(name).setLevel(logging.NOTSET)


class Levels(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(_restore_levels)
        self.addCleanup(logging.getLogger().setLevel, logging.getLogger().level)

    def test_a_level_is_read_whatever_its_case_and_anything_else_is_the_default(self) -> None:
        self.assertEqual([logs.level_of(text) for text in ("debug", " Warning ", "ERROR", "verbose", "", None)],
                         ["DEBUG", "WARNING", "ERROR", "INFO", "INFO", "INFO"])

    def test_the_level_applies_to_the_listener_and_the_libraries_stay_at_warning(self) -> None:
        with mock.patch.object(logging, "basicConfig") as setup:
            self.assertEqual(logs.configure("DEBUG"), "DEBUG")
        self.assertEqual(setup.call_args.kwargs["level"], logging.WARNING)
        self.assertNotIn("%(name)s", setup.call_args.kwargs["format"], "a line is its time, its level and its fact")
        self.assertEqual(logs.current_level(), "DEBUG")
        self.assertTrue(logging.getLogger("hnc_agent").isEnabledFor(logging.DEBUG))
        for name in (*logs.LIBRARIES, "mqtt.client", "pyroute2.netlink.core", "another.library"):
            self.assertFalse(logging.getLogger(name).isEnabledFor(logging.INFO), name)
            self.assertTrue(logging.getLogger(name).isEnabledFor(logging.WARNING), name)
        self.assertEqual(logs.set_level("error"), "ERROR")
        self.assertEqual(logs.current_level(), "ERROR")
        self.assertEqual(logs.set_level("nothing"), "INFO", "a level that is none falls back on the default")


class Reasons(unittest.TestCase):
    """Why the channel plan sweeps every frequency, as the log tells it."""

    def test_each_sweep_has_its_reason_and_a_pass_that_is_none_has_none(self) -> None:
        plan, declared = HopPlan((2412, 5240)), frozenset({AP_5, AP_24})
        self.assertEqual((plan.cycle(0.0, frozenset(), {}), plan.reason), (((), False), None))
        plan.cycle(0.0, declared, {})
        self.assertEqual(plan.reason, "no_radio_heard")
        plan.cycle(1.0, declared, {AP_5: (5240, 1.0)})
        self.assertEqual(plan.reason, "first_sweep")
        plan.swept(2.0, declared)
        self.assertEqual((plan.cycle(3.0, declared, {AP_5: (5240, 3.0), AP_24: (2412, 3.0)}), plan.reason), (((2412, 5240), False), None))
        later = 2.0 + RETRY_UNHEARD_AFTER
        plan.cycle(later, declared, {AP_5: (5240, later)})
        self.assertEqual(plan.reason, "radio_not_found")
        plan.cycle(later, declared, {AP_5: (5240, later), AP_24: (2412, later - STALE_AFTER)})
        self.assertEqual(plan.reason, "radio_silent")
        plan.swept(later, declared)
        much_later = later + FULL_SWEEP_EVERY
        plan.cycle(much_later, declared, {AP_5: (5240, much_later), AP_24: (2412, much_later)})
        self.assertEqual(plan.reason, "periodic")
        plan.cycle(much_later, declared, {AP_5: (5240, much_later)}, frozenset({AP_24}))
        self.assertEqual(plan.reason, "followed_radio_silent")
        plan.cycle(much_later, declared, {AP_24: (2412, much_later)}, frozenset({AP_24}))
        self.assertIsNone(plan.reason)


class Told(unittest.IsolatedAsyncioTestCase):
    """A run with a card, a capture and a broker that are not real, and every record it writes."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = settings(HEALTH_FILE=str(Path(folder.name) / "health"))
        quicken(self, SUMMARY_FIRST=0.05, SUMMARY_EVERY=0.05)
        self.records = _Records()
        logging.getLogger().addHandler(self.records)
        self.addCleanup(logging.getLogger().removeHandler, self.records)
        self.addCleanup(logging.getLogger().setLevel, logging.getLogger().level)
        self.addCleanup(_restore_levels)
        with mock.patch.object(logging, "basicConfig"):
            logs.configure("DEBUG")

    def start(self, broker: Broker) -> tuple[RunningAgent, asyncio.Event, asyncio.Task[None]]:
        return start(self, broker, FakeCard(), self.config)

    async def test_a_run_at_debug_tells_what_it_does_and_names_no_address_topic_or_network(self) -> None:
        broker = _Talkative()
        summary = "Summary: state=listening broker=connected radios_heard=1 of declared=2 clients_present=1 of known=1"
        _service, stop, run = self.start(broker)
        try:
            await until(lambda: in_session(broker), "the session")
            broker.send(f"{BASE}/bssids/1/set", "02005e000001 02005e000002")
            capture = FakeCapture.last
            assert capture is not None
            await until(lambda: len(capture.declared) == 2, "the declared BSSIDs")
            capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"))
            capture.deliver(*[ClientFrame(CLIENT, AP_5, 5240, -55)] * 2)
            await until(lambda: broker.last(f"{BASE}/client/02005e100001/state") == "home", "the client")
            capture.deliver(RadioBeacon(AP_5, 5180, SSID, 36, 80, "wifi6"))
            await until(lambda: self.records.has("Radio on another channel"), "the change of channel")
            broker.send(f"{BASE}/follow/set", "02005e000001")
            await until(lambda: broker.last(f"{BASE}/follow") == "02005e000001", "the radio to follow")
            await until(lambda: self.records.has("Sweep done"), "a sweep that ends")
            # The very lines read below: a sweep or a summary may have been told before anything was heard.
            await until(lambda: self.records.has("Not heard in this sweep: radio=1.2"), "what the sweep did not hear")
            await until(lambda: self.records.has(summary), "the summary")
            await until(lambda: self.records.has("Pass:"), "a pass")
        finally:
            stop.set()
            await run
        lines = [line for _level, line in self.records.lines]
        # What the reader needs is said, with the radio by its place and the client by its number.
        for expected in ("Agent ", "The card is in monitor mode and the capture is open: frequencies=2 bands=2.4/5 (GHz)",
                         "Connected to the MQTT broker and announced to Home Assistant: declared=0",
                         "BSSID list 1 changed; 2 BSSIDs declared", "Sweep of every frequency: reason=",
                         "Radio found: radio=1.1 band=5 channel=48 width=80 standard=wifi6",
                         "Radio on another channel: radio=1.1 band=5 channel=36 was=48 width=80",
                         "Client met: client=1 radio=1.1 band=5", "Not heard in this sweep: radio=1.2", summary,
                         "Listening stopped; the card is back in station mode", "Stopped"):
            self.assertTrue(any(line.startswith(expected) for line in lines), expected)
        self.assertTrue(any(re.fullmatch(r"Pass: sweep=\w+ reason=\w+ following=\w+ hops=\d+ hop_ms=[\d.]+ frames=[\d:,/-]+", line)
                            for line in lines), "a pass says its frequencies, its hops and its frames")
        # And nothing that the log must not hold, the lines of the library included.
        self.assertFalse([line for line in lines if _ADDRESS.search(line)], "an address in the log")
        self.assertFalse([line for line in lines if any(topic in line for topic in _TOPICS)], "a topic in the log")
        self.assertFalse([line for line in lines if SSID in line or LISTENER in line], "a network name or the listener's identifier")
        self.assertFalse([line for line in lines if "PUBLISH" in line or "SUBSCRIBE" in line], "the library wrote its messages")

    async def test_a_client_is_told_as_moved_only_when_its_radio_or_its_band_changes(self) -> None:
        found, _ = at_rest(None)
        found.wifi.state.slots[0] = frozenset({AP_5, AP_24})
        found.wifi.state.apply_declared()
        tracker = heard_once(found.wifi.state.tracker, CLIENT, at=0.0)
        logs.set_level("DEBUG")

        def told(changes: list[Change]) -> list[str]:
            start = len(self.records.lines)
            for change in changes:
                found.wifi.narrator.client(change)
            return [line for _level, line in self.records.lines[start:]]

        self.assertEqual(told(tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -55), 0.0)), ["Client met: client=1 radio=1.1 band=5"])
        away = tracker.tick(found.wifi.state.config.away_after + 1)
        self.assertEqual([change.action for change in away], [Action.STATE, Action.ATTRIBUTES], "two messages to the broker")
        self.assertEqual(told(away), ["Client away: client=1 radio=1.1 band=5"], "one line for one departure")
        back = tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -55), found.wifi.state.config.away_after + 2)
        self.assertEqual(len(back), 2)
        self.assertEqual(told(back), ["Client present: client=1 radio=1.1 band=5"], "one line for one return")
        # What it says it can do is published, and is no move; neither is its radio on another channel.
        learnt = tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, None, "wifi6", ("2.4", "5"), present=False), found.wifi.state.config.away_after + 3)
        self.assertEqual([change.action for change in learnt], [Action.ATTRIBUTES])
        self.assertEqual(told(learnt), [])
        channel = tracker.client_frame(ClientFrame(CLIENT, AP_5, 5180, -55), found.wifi.state.config.away_after + 4)
        self.assertEqual([change.action for change in channel], [Action.ATTRIBUTES])
        self.assertEqual(told(channel), [])
        # A real move, even when the log was quieter for the previous one.
        logs.set_level("INFO")
        self.assertEqual(told(tracker.client_frame(ClientFrame(CLIENT, AP_24, 2412, -55), found.wifi.state.config.away_after + 5)), [])
        logs.set_level("DEBUG")
        self.assertEqual(told(tracker.client_frame(ClientFrame(CLIENT, AP_5, 5180, -55), found.wifi.state.config.away_after + 6)),
                         ["Client moved: client=1 radio=1.1 band=5"])

    async def test_a_pass_counts_a_frame_on_the_frequency_it_was_heard_on_whenever_it_is_read(self) -> None:
        broker = Broker()
        _service, stop, run = self.start(broker)
        try:
            await until(lambda: in_session(broker), "the session")
            broker.send(f"{BASE}/bssids/1/set", "02005e000001 02005e000002")
            capture = FakeCapture.last
            assert capture is not None
            await until(lambda: len(capture.declared) == 2, "the declared BSSIDs")
            capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 20, "wifi6"), RadioBeacon(AP_24, 2412, SSID, 1, 20, "wifi6"))
            await until(lambda: self.records.has("Pass: sweep=False"), "a pass on the two channels")
            told = len(self.records.lines)
            # Ten readings that come while the card is on either channel: every frame was heard on 5240 MHz.
            for _ in range(10):
                capture.deliver(*[ClientFrame(CLIENT, AP_5, 5240, -55)] * 3)
                await asyncio.sleep(0.003)
            await asyncio.sleep(0.02)
        finally:
            stop.set()
            await run
        counts = [re.findall(r"(\d+)/\d+:(\d+)", line) for _level, line in self.records.lines[told:] if line.startswith("Pass: sweep=False")]
        self.assertEqual({count for passed in counts for frequency, count in passed if frequency == "2412"}, {"0"})
        self.assertEqual(sum(int(count) for passed in counts for frequency, count in passed if frequency == "5240"), 30)

    async def test_the_first_move_of_a_client_the_broker_kept_is_told(self) -> None:
        now = time.time()
        kept = {"bssid": "02:00:5e:00:00:01", "frequency": 5240, "last_seen_ts": now - 60}
        broker = Broker()
        for topic, payload in ((f"{BASE}/bssids/1", "02005e000001 02005e000002"), (f"{BASE}/client/02005e100001/state", "home"),
                               (f"{BASE}/client/02005e100001/attributes", json.dumps(kept))):
            broker.send(topic, payload)
        _service, stop, run = self.start(broker)
        try:
            await until(lambda: in_session(broker), "the session")
            capture = FakeCapture.last
            assert capture is not None
            await until(lambda: len(capture.declared) == 2, "the declared BSSIDs")
            capture.deliver(ClientFrame(CLIENT, AP_24, 2412, -55))
            await until(lambda: self.records.has("Client moved: client=1 radio=1.2 band=2.4"), "the move")
        finally:
            stop.set()
            await run

    async def test_the_level_is_chosen_in_home_assistant_and_a_start_returns_to_its_own(self) -> None:
        logs.set_level("INFO")
        broker = Broker()
        _service, stop, run = self.start(broker)
        topic = "homeassistant/select/hnc_listener_02005e00ff01/log_level/config"
        try:
            await until(lambda: in_session(broker), "the session")
            announced = json.loads(broker.last(topic) or "{}")
            self.assertEqual(announced["options"], ["DEBUG", "INFO", "WARNING", "ERROR"])
            self.assertEqual((announced["command_topic"], announced["state_topic"]), (f"{BASE}/log_level/set", f"{BASE}/log_level"))
            self.assertEqual(announced["unique_id"], "hnc_listener_02005e00ff01_log_level")
            self.assertEqual(announced["default_entity_id"], "select.hnc_listener_02005e00ff01_log_level")
            self.assertEqual(broker.last(f"{BASE}/log_level"), "INFO", "the level of the start is told")
            self.assertIn(f"{BASE}/log_level/set", broker.subscribed)
            broker.send(f"{BASE}/log_level/set", "debug")
            await until(lambda: broker.last(f"{BASE}/log_level") == "DEBUG", "the level applied")
            self.assertEqual(logs.current_level(), "DEBUG")
            self.assertIn("Log level changed: from=INFO to=DEBUG (until the next restart)", self.records.at("INFO"))
            # A level that is none is refused, and the entity is told the level that stays.
            broker.send(f"{BASE}/log_level/set", "LOUD")
            await until(lambda: self.records.has("A log level was refused"), "the refusal")
            self.assertEqual((logs.current_level(), broker.last(f"{BASE}/log_level")), ("DEBUG", "DEBUG"))
            # Quieter: the change is told before it applies, then nothing below the new level is.
            broker.send(f"{BASE}/log_level/set", "ERROR")
            await until(lambda: broker.last(f"{BASE}/log_level") == "ERROR", "the quieter level")
            self.assertIn("Log level changed: from=DEBUG to=ERROR (until the next restart)", self.records.at("INFO"))
            told = len(self.records.lines)
            broker.send(f"{BASE}/bssids/1/set", "02005e000001")
            await until(lambda: broker.last(f"{BASE}/bssids/1") == "02005e000001", "the list")
            await asyncio.sleep(0.1)
            self.assertEqual([level for level, _line in self.records.lines[told:] if level != "ERROR"], [], "nothing below ERROR")
        finally:
            stop.set()
            await run

    async def test_a_steady_listener_writes_its_summary_and_nothing_else_at_info(self) -> None:
        logs.set_level("INFO")
        broker = Broker()
        _service, stop, run = self.start(broker)
        try:
            await until(lambda: in_session(broker), "the session")
            broker.send(f"{BASE}/bssids/1/set", "02005e000001")
            capture = FakeCapture.last
            assert capture is not None
            await until(lambda: len(capture.declared) == 1, "the declared BSSID")
            capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"))
            capture.deliver(*[ClientFrame(CLIENT, AP_5, 5240, -55)] * 2)
            await until(lambda: self.records.has("Radio found") and self.records.has("Sweep done"), "the radio and a sweep")
            # The sweeps settle on the one frequency of the radio: what follows is the steady state.
            await asyncio.sleep(0.05)
            told = len(self.records.lines)
            for _ in range(20):
                capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"))
                capture.deliver(*[ClientFrame(CLIENT, AP_5, 5240, -55)] * 2)
                await asyncio.sleep(0.01)
            since = [line for _level, line in self.records.lines[told:]]
            self.assertTrue(since, "the summary is written at its interval")
            self.assertEqual([line for line in since if not line.startswith("Summary: ")], [], "and nothing else")
            self.assertFalse(self.records.at("DEBUG"), "nothing of DEBUG at INFO")
        finally:
            stop.set()
            await run

    async def test_a_sweep_that_finds_the_same_again_is_not_told_twice_at_info(self) -> None:
        logs.set_level("INFO")
        broker = Broker()
        _service, stop, run = self.start(broker)
        try:
            await until(lambda: in_session(broker), "the session")
            # A declared radio out of reach: the card sweeps every frequency, pass after pass.
            broker.send(f"{BASE}/bssids/1/set", "02005e000001")
            await until(lambda: self.records.has("Sweep done"), "the first sweep")
            await asyncio.sleep(0.1)
            info = self.records.at("INFO")
            self.assertEqual([line for line in info if line.startswith("Sweep of every frequency")],
                             ["Sweep of every frequency: reason=no_radio_heard frequencies=2 declared=1"])
            self.assertEqual(len([line for line in info if line.startswith("Sweep done")]), 1, "the same result is told once")
            self.assertEqual([line for line in info if line.startswith("Not heard")], ["Not heard in this sweep: radio=1.1"])
        finally:
            stop.set()
            await run


if __name__ == "__main__":
    unittest.main()


class SpanTests(unittest.TestCase):
    """A duration in a log line reads without a division."""

    def test_a_duration_reads_in_the_units_a_log_reader_knows(self):
        for seconds, written in ((0, "0s"), (0.25, "250ms"), (1, "1s"), (42.4, "42s"), (60, "1m"), (90, "1m30s"),
                                 (124, "2m4s"), (3600, "1h"), (4312, "1h11m52s"), (86400, "1d")):
            self.assertEqual(logs.span(seconds), written, seconds)
        self.assertEqual(logs.span(-3), "0s")
