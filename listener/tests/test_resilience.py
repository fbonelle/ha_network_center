"""What the listener withstands: what the broker retained, a clock that steps, a capture that
stops, a broker that does not acknowledge, a flood of invented addresses.

The card, the capture and the broker are those of ``test_service``, which are not real.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import logging
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import aiomqtt

from hnc_listener import __main__ as entry
from hnc_listener import commands
from hnc_listener import service as service_module
from hnc_listener.addresses import parse_slot
from hnc_listener.capture import Capture, CaptureError
from hnc_listener.clock import Clock
from hnc_listener.config import load
from hnc_listener.contract import client_attributes, radio_attributes
from hnc_listener.frames import ClientFrame, RadioBeacon
from hnc_listener.radio import RadioError
from hnc_listener.service import Service
from hnc_listener.tracker import ASKED_FOR, CLIENT_LIMIT, NEVER, NEW_CLIENTS_A_MINUTE, Action, Change, Kind, Tracker
from synthetic import AP_5, AP_24, CLIENT, CLIENT_2, SSID
from test_service import BASE, LISTENER, _Broker, _Capture, _Card, _in_session, _until

AP_5_TOPIC, CLIENT_TOPIC, CLIENT_2_TOPIC = AP_5.replace(":", ""), CLIENT.replace(":", ""), CLIENT_2.replace(":", "")
DISCOVERY = f"homeassistant/device_tracker/hnc_listener_{LISTENER}"
# A wall clock of our days and a clock that only moves forward, counted from a start of its own.
WALL, ELAPSED = 1_767_000_000.0, 50.0


def tracker(declared: frozenset[str] = frozenset({AP_5, AP_24})) -> Tracker:
    found = Tracker(away_after=300, forget_after=7 * 86_400)
    found.set_declared(declared)
    return found


def address(n: int) -> str:
    """The ``n``-th invented client address (locally administered, unicast)."""
    return f"02:00:5e:20:{n >> 8:02x}:{n & 255:02x}"


class Bench(unittest.IsolatedAsyncioTestCase):
    """A service with a card, a capture and a broker that are not real, and two clocks the test moves."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.health = Path(folder.name) / "run" / "health"
        config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "HEALTH_FILE": str(self.health)})
        self.config = dataclasses.replace(config, dwell=0.001)
        self.wall, self.elapsed = [WALL], [ELAPSED]
        for name, value in (("_TICK", 0.01), ("_HEALTH_EVERY", 0.01), ("_RESTORE_QUIET", 0.02), ("_RESTORE_LONGEST", 0.5),
                            ("_RECONNECT_FIRST", 0.01), ("_RECONNECT_LONGEST", 0.08), ("_RECOVER_FIRST", 0.0),
                            ("_MEASURE_EVERY", 0.0), ("Capture", _Capture)):
            patch = mock.patch.object(service_module, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def start(self, broker: _Broker, card: _Card | None = None, **config: Any) -> tuple[Service, asyncio.Event, asyncio.Task[None]]:
        found = Service(dataclasses.replace(self.config, **config), card=card or _Card(),  # type: ignore[arg-type]
                        clock=lambda: self.wall[0], elapsed=lambda: self.elapsed[0])
        found._mqtt_client = lambda: broker  # type: ignore[method-assign,assignment,return-value]
        stop = asyncio.Event()
        return found, stop, asyncio.create_task(found.run(stop))

    def pass_time(self, seconds: float) -> None:
        """Both clocks move forward together, as they do when nothing sets the wall clock."""
        self.wall[0] += seconds
        self.elapsed[0] += seconds


class RetainedMessages(Bench):
    async def test_a_message_that_cannot_be_read_never_keeps_the_listener_from_starting(self) -> None:
        broker = _Broker()
        # A digit that is no slot number, a number no conversion takes, attributes nested out of
        # reach, attributes that are no object, and a payload that is no text.
        broker.send(f"{BASE}/bssids/\u00b2", AP_5_TOPIC)
        broker.send(f"{BASE}/bssids/" + "9" * 5000, AP_5_TOPIC)
        broker.send(f"{BASE}/client/{CLIENT_TOPIC}/attributes", "[" * 200_000)
        broker.send(f"{BASE}/radio/{AP_5_TOPIC}/attributes", "[1]")
        broker.send(f"{BASE}/radio/{AP_5_TOPIC}/measures", b"\xff\xfe")
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        with self.assertLogs("hnc_listener.service", "WARNING") as logs:
            s, stop, run = self.start(broker)
            try:
                await _until(lambda: _in_session(broker), "the session, whatever the broker retained")
                self.assertEqual(s.declared, frozenset({AP_5}), "the slot that can be read is taken back")
                self.assertFalse(run.done())
            finally:
                stop.set()
                await run
        told = " ".join(logs.output)
        self.assertIn("unreadable=2", told, "the two messages that could not be parsed are counted")
        self.assertNotIn(AP_5_TOPIC, told, "and never quoted")

    async def test_a_client_or_a_radio_that_is_not_taken_back_is_withdrawn_from_the_broker(self) -> None:
        broker = _Broker()
        kept = {"bssid": AP_5, "frequency": 5240, "last_seen_ts": WALL - 10}
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        # One client that comes back, and four that do not: dated after this start (a host whose
        # clock was not set yet), known by its state alone, with attributes that cannot be
        # read, and with an access point that is no address.
        broker.send(f"{BASE}/client/{CLIENT_TOPIC}/state", "home")
        broker.send(f"{BASE}/client/{CLIENT_TOPIC}/attributes", json.dumps(kept))
        lost = {address(1): json.dumps(kept | {"last_seen_ts": WALL + 86_400}), address(2): None,
                address(3): "{", address(4): json.dumps(kept | {"bssid": "nowhere"})}
        for mac, attributes in lost.items():
            broker.send(f"{BASE}/client/{mac.replace(':', '')}/state", "home")
            if attributes is not None:
                broker.send(f"{BASE}/client/{mac.replace(':', '')}/attributes", attributes)
        # A radio whose attributes name no frequency.
        broker.send(f"{BASE}/radio/{AP_24.replace(':', '')}/attributes", json.dumps({"ssid": SSID}))
        with self.assertLogs("hnc_listener.service", "WARNING") as logs:
            s, stop, run = self.start(broker)
            try:
                await _until(lambda: _in_session(broker), "the session")
                for mac in lost:
                    compact = mac.replace(":", "")
                    for topic in (f"{DISCOVERY}/client_{compact}/config", f"{BASE}/client/{compact}/state", f"{BASE}/client/{compact}/attributes"):
                        self.assertEqual(broker.last(topic), "", f"{topic} is cleared: left there, the client would read as present for good")
                self.assertEqual(broker.last(f"{BASE}/radio/{AP_24.replace(':', '')}/attributes"), "")
                self.assertEqual(broker.last(f"{BASE}/client/{CLIENT_TOPIC}/state"), "home", "the client taken back is announced, never withdrawn")
                self.assertEqual(s._removals, {}, "nothing is left to withdraw")
            finally:
                stop.set()
                await run
        self.assertIn("withdrawn=5", " ".join(logs.output))

    async def test_the_clients_kept_beyond_the_bound_are_withdrawn(self) -> None:
        broker = _Broker()
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        for n in range(3):
            broker.send(f"{BASE}/client/{address(n).replace(':', '')}/attributes",
                        json.dumps({"bssid": AP_5, "frequency": 5240, "last_seen_ts": WALL - 10}))
        with mock.patch("hnc_listener.tracker.CLIENT_LIMIT", 2), self.assertLogs("hnc_listener.service", "WARNING"):
            s, stop, run = self.start(broker)
            try:
                await _until(lambda: _in_session(broker), "the session")
                self.assertEqual(len(s._tracker.clients), 2)
                self.assertEqual(broker.last(f"{BASE}/client/{address(2).replace(':', '')}/attributes"), "")
            finally:
                stop.set()
                await run


class Sessions(Bench):
    async def test_a_list_the_capture_refuses_is_refused_and_the_session_goes_on(self) -> None:
        broker = _Broker()
        s, stop, run = self.start(broker)
        try:
            await _until(lambda: _in_session(broker), "the session")
            capture = _Capture.last
            assert capture is not None
            taken = capture.set_declared

            def refuse(declared: frozenset[str]) -> None:
                if AP_24 in declared:
                    raise CaptureError("the capture filter was refused (OSError)")
                taken(declared)

            capture.set_declared = refuse  # type: ignore[method-assign]
            with self.assertLogs("hnc_listener.service", "WARNING") as logs:
                broker.send(f"{BASE}/bssids/1/set", AP_24.replace(":", ""))
                await _until(lambda: any("refused" in line for line in logs.output), "the refusal")
            self.assertEqual(broker.last(f"{BASE}/bssids/1"), "", "the former list stays published")
            self.assertEqual(s.declared, frozenset(), "and applied")
            broker.send(f"{BASE}/bssids/2/set", AP_5_TOPIC)
            await _until(lambda: s.declared == frozenset({AP_5}), "the next command")
            self.assertFalse(run.done(), "the service is still running")
        finally:
            stop.set()
            await run

    async def test_slots_the_capture_refuses_at_a_restart_are_given_up(self) -> None:
        broker = _Broker()
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        taken = _Capture.set_declared

        def refuse(capture: _Capture, declared: frozenset[str]) -> None:
            if declared:
                raise CaptureError("the capture filter was refused (OSError)")
            taken(capture, declared)

        with mock.patch.object(_Capture, "set_declared", refuse), self.assertLogs("hnc_listener.service", "WARNING"):
            s, stop, run = self.start(broker)
            try:
                await _until(lambda: _in_session(broker), "the session")
                self.assertEqual(s.declared, frozenset(), "nothing is declared until the lists are written again")
                self.assertEqual(broker.last(f"{BASE}/bssids/1"), "")
            finally:
                stop.set()
                await run

    async def test_an_unforeseen_error_ends_its_session_and_never_the_service(self) -> None:
        broker = _Broker()
        s, stop, run = self.start(broker)
        try:
            await _until(lambda: _in_session(broker), "the session")
            with mock.patch.object(s, "_set_follow", side_effect=RuntimeError("a value read from the broker")), \
                    self.assertLogs("hnc_listener.service", "ERROR") as logs:
                broker.send(f"{BASE}/follow/set", AP_5_TOPIC)
                await _until(lambda: broker.sessions == 2, "the next session")
            self.assertIn("RuntimeError", logs.output[0], "told by its type")
            self.assertNotIn("a value read", logs.output[0], "never by its text")
            await _until(lambda: s._client is broker, "the session after it")
            self.assertFalse(run.done())
        finally:
            stop.set()
            await run

    async def test_the_reconnection_delay_returns_to_its_first_value_after_a_session(self) -> None:
        broker = _Broker(fail_first=4)
        waits: list[float] = []
        sleep = asyncio.sleep

        async def spy(delay: float) -> None:
            # The other loops of the service wait 0.011 s here: these four values are the reconnection's alone.
            if delay in (0.01, 0.02, 0.04, 0.08):
                waits.append(delay)
            await sleep(min(delay, 0.01))

        with mock.patch.object(service_module, "_TICK", 0.011), mock.patch.object(service_module, "_HEALTH_EVERY", 0.011), \
                mock.patch.object(service_module.asyncio, "sleep", spy), self.assertLogs("hnc_listener.service", "WARNING"):
            s, stop, run = self.start(broker)
            try:
                await _until(lambda: _in_session(broker), "the session after four refusals")
                self.assertEqual(waits, [0.01, 0.02, 0.04, 0.08], "each refusal waits twice as long")
                broker.drop()
                await _until(lambda: broker.sessions == 6, "the session after the loss")
                self.assertEqual(waits[4:], [0.01], "a broker that was reached is tried again at once")
            finally:
                stop.set()
                await run

    async def test_a_state_the_broker_did_not_acknowledge_is_published_again(self) -> None:
        class Late(_Broker):
            lose = False

            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                if self.lose and topic.endswith("/state") and "/client/" in topic:
                    raise aiomqtt.MqttError("Operation timed out")
                await super().publish(topic, payload, qos, retain)

        broker = Late()
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        s, stop, run = self.start(broker)
        try:
            await _until(lambda: _in_session(broker), "the session")
            capture = _Capture.last
            assert capture is not None
            capture.deliver(ClientFrame(CLIENT, AP_5, 5240, -50))
            await _until(lambda: broker.last(f"{BASE}/client/{CLIENT_TOPIC}/state") == "home", "the client")
            broker.lose = True
            self.pass_time(s._config.away_after + 100)
            await _until(lambda: not s._tracker.clients[CLIENT].home, "the client away")
            await _until(lambda: (Kind.CLIENT, CLIENT) in s._unsent, "the state kept to publish again")
            self.assertEqual(broker.last(f"{BASE}/client/{CLIENT_TOPIC}/state"), "home", "the broker did not take it")
            broker.lose = False
            await _until(lambda: broker.last(f"{BASE}/client/{CLIENT_TOPIC}/state") == "not_home", "the state, once the broker answers")
            self.assertEqual(s._unsent, {})
        finally:
            stop.set()
            await run


    async def test_an_entry_taken_away_while_another_is_published_again_stops_nothing(self) -> None:
        class Emptying(_Broker):
            """A broker during whose publications the entries still waiting are taken away, as a new session does."""

            service: Service | None = None
            emptied = 0

            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                if self.service is not None and self.service._unsent:
                    self.service._unsent.clear()
                    self.emptied += 1
                await super().publish(topic, payload, qos, retain)

        broker = Emptying()
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        s, stop, run = self.start(broker)
        try:
            await _until(lambda: _in_session(broker), "the session")
            capture = _Capture.last
            assert capture is not None
            for mac in (CLIENT, CLIENT_2):
                capture.deliver(ClientFrame(mac, AP_5, 5240, -50))
            await _until(lambda: len(s._tracker.clients) == 2, "the two clients")
            # Two entries wait; the publication of the first takes the second away.
            s._unsent[Kind.CLIENT, CLIENT] = None
            s._unsent[Kind.CLIENT, CLIENT_2] = None
            broker.service = s
            await _until(lambda: broker.emptied >= 1 and not s._unsent, "the entries published again or taken away")
            await asyncio.sleep(0.05)
            self.assertFalse(run.done(), "the listener goes on: an entry that no longer waits is left alone")
        finally:
            stop.set()
            await run


class TwoClocks(Bench):
    def test_a_time_kept_on_the_clock_of_delays_is_dated_by_the_wall_clock(self) -> None:
        wall, elapsed = [WALL], [ELAPSED]
        clock = Clock(lambda: wall[0], lambda: elapsed[0])
        heard = clock.now()
        wall[0] += 30
        elapsed[0] += 30
        self.assertEqual(clock.wall(heard), WALL, "thirty seconds ago, as the wall clock counts")
        wall[0] += 8 * 86_400
        self.assertEqual(clock.wall(heard), WALL + 8 * 86_400, "set forward, the wall clock dates it in its new frame")
        self.assertEqual(clock.now() - heard, 30, "and the delay is what really elapsed")

    def test_a_wall_clock_that_steps_changes_no_delay(self) -> None:
        t = tracker()
        t.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), ELAPSED)
        # The host sets its time eight days forward: one second elapsed.
        self.assertEqual(t.tick(ELAPSED + 1), [], "nobody is forgotten, nobody is away")
        self.assertTrue(t.clients[CLIENT].home)
        # Set back by an hour: the away delay still ends when it has really elapsed.
        self.assertEqual([c.action for c in t.tick(ELAPSED + 300)], [Action.STATE, Action.ATTRIBUTES])

    def test_what_the_broker_kept_is_brought_from_the_wall_clock(self) -> None:
        t = tracker()
        kept = {"bssid": AP_5, "frequency": 5240, "last_seen_ts": WALL - 1000, "capabilities": {
            "standard": "wifi6", "bands": ["5"], "heard_ts": WALL - 5000}}
        t.restore_client(CLIENT, kept, ELAPSED, home=False, wall_now=WALL)
        t.restore_radio(AP_5, {"frequency": 5240, "last_beacon_ts": WALL - 20}, ELAPSED, WALL)
        client, radio = t.clients[CLIENT], t.radios[AP_5]
        self.assertEqual((client.last_seen, client.capabilities_at, radio.last_beacon), (ELAPSED - 1000, ELAPSED - 5000, ELAPSED - 20))
        # Published, they read as the wall times they were.
        wall = Clock(lambda: WALL, lambda: ELAPSED).wall
        told = json.loads(client_attributes(client, radio, wall))
        self.assertEqual((told["last_seen_ts"], told["capabilities"]["heard_ts"]), (WALL - 1000, WALL - 5000))
        self.assertEqual(json.loads(radio_attributes(radio, wall))["last_beacon_ts"], WALL - 20)
        # The seven days count from when it was last heard, on the clock of delays.
        self.assertEqual(t.tick(ELAPSED + 7 * 86_400 - 1001), [])
        self.assertEqual(t.tick(ELAPSED + 7 * 86_400 - 1000), [Change(Kind.CLIENT, CLIENT, Action.REMOVE)])

    def test_a_radio_never_heard_is_dated_by_nothing(self) -> None:
        t = tracker()
        t.restore_radio(AP_5, {"frequency": 5240}, ELAPSED, WALL)
        self.assertEqual(t.radios[AP_5].last_beacon, NEVER)
        self.assertIsNone(json.loads(radio_attributes(t.radios[AP_5]))["last_beacon_ts"])

    async def test_the_service_keeps_its_clients_when_the_host_sets_its_time(self) -> None:
        broker = _Broker()
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        s, stop, run = self.start(broker)
        try:
            await _until(lambda: _in_session(broker), "the session")
            capture = _Capture.last
            assert capture is not None
            capture.deliver(ClientFrame(CLIENT, AP_5, 5240, -50))
            await _until(lambda: CLIENT in s._tracker.clients, "the client")
            self.wall[0] += 8 * 86_400
            self.elapsed[0] += 1
            await asyncio.sleep(0.05)
            self.assertTrue(s._tracker.clients[CLIENT].home, "eight days on the wall clock, one second elapsed")
            self.assertNotEqual(broker.last(f"{DISCOVERY}/client_{CLIENT_TOPIC}/config"), "", "its entity stays")
            self.pass_time(s._config.away_after)
            await _until(lambda: broker.last(f"{BASE}/client/{CLIENT_TOPIC}/state") == "not_home", "the client away once the delay elapsed")
            told = json.loads(broker.last(f"{BASE}/client/{CLIENT_TOPIC}/attributes") or "{}")
            self.assertEqual(told["last_seen_ts"], round(self.wall[0] - s._config.away_after - 1), "dated by the wall clock as it now counts")
        finally:
            stop.set()
            await run


class Channels(unittest.TestCase):
    def test_a_restart_takes_back_the_channel_the_radio_announced(self) -> None:
        cases = [({"frequency": 2412, "channel": 6}, 6, "heard one channel beside its own"),
                 ({"frequency": 2412, "channel": 99}, 1, "a channel that does not exist on the band"),
                 ({"frequency": 2412, "channel": "6"}, 1, "a channel that is no whole number"),
                 ({"frequency": 2412, "channel": True}, 1, "a boolean is no channel"),
                 ({"frequency": 5240}, 48, "no channel kept")]
        for kept, channel, why in cases:
            with self.subTest(kept=kept):
                t = tracker()
                t.restore_radio(AP_5, kept, ELAPSED, WALL)
                self.assertEqual(t.radios[AP_5].channel, channel, why)

    def test_a_radio_heard_on_the_channel_beside_is_published_once(self) -> None:
        t = tracker()
        on_its_channel = RadioBeacon(AP_24, 2437, SSID, 6, 20, "wifi4")
        beside = RadioBeacon(AP_24, 2432, SSID, 6, 20, "wifi4")
        changes = [t.beacon(heard, ELAPSED + n) for n, heard in enumerate((beside, on_its_channel, beside, on_its_channel))]
        self.assertEqual(changes, [[Change(Kind.RADIO, AP_24, Action.ANNOUNCE)], [], [], []])
        self.assertEqual(t.radios[AP_24].frequency, 2437, "the radio is where it says it is, wherever it was received")

    def test_a_client_heard_on_the_channel_beside_is_published_once(self) -> None:
        t = tracker()
        t.beacon(RadioBeacon(AP_24, 2437, SSID, 6, 20, "wifi4"), ELAPSED)
        first = t.client_frame(ClientFrame(CLIENT, AP_24, 2432, -50), ELAPSED + 1)
        self.assertEqual(first, [Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE)])
        self.assertEqual(t.clients[CLIENT].frequency, 2437, "a client is where its radio is")
        for n, frequency in enumerate((2437, 2432, 2442)):
            self.assertEqual(t.client_frame(ClientFrame(CLIENT, AP_24, frequency, -50), ELAPSED + 2 + n), [])

    def test_a_client_heard_before_its_radio_follows_it_once(self) -> None:
        t = tracker()
        t.client_frame(ClientFrame(CLIENT, AP_24, 2432, -50), ELAPSED)
        changes = t.beacon(RadioBeacon(AP_24, 2437, SSID, 6, 20, "wifi4"), ELAPSED + 1)
        self.assertIn(Change(Kind.CLIENT, CLIENT, Action.ATTRIBUTES), changes, "its name and its place are known now")
        self.assertEqual(t.clients[CLIENT].frequency, 2437)

    def test_a_radio_that_really_changes_channel_is_still_published(self) -> None:
        t = tracker()
        t.beacon(RadioBeacon(AP_24, 2437, SSID, 6, 20, "wifi4"), ELAPSED)
        t.client_frame(ClientFrame(CLIENT, AP_24, 2437, -50), ELAPSED)
        changes = t.beacon(RadioBeacon(AP_24, 2462, SSID, 11, 20, "wifi4"), ELAPSED + 1)
        self.assertEqual(changes, [Change(Kind.RADIO, AP_24, Action.STATE), Change(Kind.CLIENT, CLIENT, Action.ATTRIBUTES)])
        self.assertEqual((t.radios[AP_24].frequency, t.clients[CLIENT].frequency), (2462, 2462))


class Presence(unittest.TestCase):
    def test_a_request_to_join_makes_nobody_present(self) -> None:
        t = tracker()
        asked = ClientFrame(CLIENT, AP_5, 5240, -50, "wifi6", ("5",), present=False)
        self.assertEqual(t.client_frame(asked, ELAPSED), [], "a station the access point may refuse")
        self.assertEqual(t.clients, {})

    def test_what_it_said_is_kept_for_the_client_once_it_joined(self) -> None:
        t = tracker()
        t.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, "wifi6", ("5",), present=False), ELAPSED)
        self.assertEqual(t.client_frame(ClientFrame(CLIENT, AP_5, 5240, None), ELAPSED + 1), [Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE)])
        client = t.clients[CLIENT]
        self.assertEqual((client.standard, client.bands, client.capabilities_at, client.rssi), ("wifi6", ("5",), ELAPSED, None))

    def test_what_a_station_said_long_ago_is_not_another_station_s(self) -> None:
        t = tracker()
        t.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, "wifi6", ("5",), present=False), ELAPSED)
        t.client_frame(ClientFrame(CLIENT, AP_5, 5240, None), ELAPSED + ASKED_FOR)
        self.assertIsNone(t.clients[CLIENT].standard)

    def test_what_a_station_said_on_each_band_before_it_joined_is_kept_together(self) -> None:
        t = tracker()
        # It asks on 5 GHz with what exists there, then on 2.4 GHz, and joins there.
        t.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, "wifi6", ("5",), present=False), ELAPSED)
        t.client_frame(ClientFrame(CLIENT, AP_24, 2412, -50, "wifi4", ("2.4",), present=False), ELAPSED + 5)
        t.client_frame(ClientFrame(CLIENT, AP_24, 2412, -50), ELAPSED + 6)
        client = t.clients[CLIENT]
        self.assertEqual((client.standard, client.bands, client.capabilities_at), ("wifi6", ("2.4", "5"), ELAPSED + 5),
                         "the newest generation and every band it said, dated from its last request")

    def test_a_client_that_asks_again_teaches_what_it_says_and_is_not_heard_for_it(self) -> None:
        t = tracker()
        t.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), ELAPSED)
        again = t.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50, "wifi6", ("5",), present=False), ELAPSED + 100)
        self.assertEqual(again, [Change(Kind.CLIENT, CLIENT, Action.ATTRIBUTES)])
        self.assertEqual(t.clients[CLIENT].last_seen, ELAPSED, "a request is no presence, for a known client either")


class Bounds(unittest.TestCase):
    def test_new_clients_are_announced_at_a_bounded_rate(self) -> None:
        t = tracker()
        announced = sum(len(t.client_frame(ClientFrame(address(n), AP_5, 5240, -50), ELAPSED + n * 0.01)) for n in range(200))
        self.assertEqual((announced, len(t.clients), t.refused), (NEW_CLIENTS_A_MINUTE, NEW_CLIENTS_A_MINUTE, 200 - NEW_CLIENTS_A_MINUTE))
        # A real client heard during the flood is told once the minute is over.
        self.assertEqual(t.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), ELAPSED + 59), [])
        self.assertEqual(t.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), ELAPSED + 61), [Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE)])

    def test_the_clients_kept_are_bounded_and_the_one_away_for_the_longest_leaves(self) -> None:
        t = tracker()
        with mock.patch("hnc_listener.tracker.CLIENT_LIMIT", 3), mock.patch("hnc_listener.tracker.NEW_CLIENTS_A_MINUTE", 100):
            for n in range(3):
                t.client_frame(ClientFrame(address(n), AP_5, 5240, -50), ELAPSED + n)
            self.assertEqual(t.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), ELAPSED + 3), [], "everyone is present: no room")
            self.assertEqual((len(t.clients), t.refused), (3, 1))
            # The two first heard fall silent; the third is still heard.
            t.client_frame(ClientFrame(address(2), AP_5, 5240, -50), ELAPSED + 300)
            t.tick(ELAPSED + 302)
            changes = t.client_frame(ClientFrame(CLIENT, AP_5, 5240, -50), ELAPSED + 303)
            self.assertEqual(changes, [Change(Kind.CLIENT, address(0), Action.REMOVE), Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE)])
            self.assertEqual(sorted(t.clients), sorted([address(1), address(2), CLIENT]))
        self.assertGreaterEqual(CLIENT_LIMIT, 256, "a household and its visitors fit")

    def test_a_list_that_names_no_radio_is_refused(self) -> None:
        for value, why in (("ffffffffffff", "the broadcast address"), ("01005e000001", "a group address"),
                           ("000000000000", "the null address"), (f"{AP_5_TOPIC} ffffffffffff", "one of them among BSSIDs")):
            with self.subTest(value=value):
                self.assertIsNone(parse_slot(value), why)
        self.assertEqual(parse_slot(AP_5_TOPIC + "\n"), frozenset({AP_5}), "a line ending around a list is no part of it")
        self.assertIsNone(parse_slot(AP_5_TOPIC + "\nffffffffffff"), "nor does one hide a second line")


class Capturing(Bench):
    async def test_a_capture_that_stopped_is_opened_again(self) -> None:
        broker, card = _Broker(), _Card()
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        s, stop, run = self.start(broker, card)
        try:
            await _until(lambda: _in_session(broker), "the session")
            capture = _Capture.last
            assert capture is not None
            with self.assertLogs("hnc_listener.service", "INFO") as logs:
                capture.running = False
                await _until(lambda: capture.opens == 2, "the capture opened again")
                await _until(lambda: json.loads(broker.last(f"{BASE}/info") or "{}")["state"] == "listening", "the listener listening again")
            self.assertIn("The capture reads again", " ".join(logs.output))
            self.assertEqual(card.monitor, ["enter", "enter"], "the card is put back in monitor mode first")
            self.assertEqual(capture.declared, frozenset({AP_5}), "with the BSSIDs declared")
            self.assertTrue(json.loads(self.health.read_text())["healthy"])
        finally:
            stop.set()
            await run

    async def test_the_frequencies_refused_while_the_card_was_away_are_tried_again_once_it_reads(self) -> None:
        broker, card = _Broker(), _Card()
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        s, stop, run = self.start(broker, card)
        try:
            await _until(lambda: _in_session(broker), "the session")
            capture = _Capture.last
            assert capture is not None
            # The card went away: every frequency was refused, and left out for an hour.
            for frequency in (2412, 5240):
                s._failed_until[frequency] = self.elapsed[0] + 3600.0
            await _until(lambda: s._deaf, "the listener deaf")
            tuned = len(card.tuned)
            capture.running = False
            await _until(lambda: capture.opens == 2, "the capture opened again")
            self.assertEqual(s._failed_until, {}, "a card that reads again is asked every frequency again")
            await _until(lambda: len(card.tuned) > tuned and not s._deaf, "the card tuned again, without waiting an hour")
            await _until(lambda: json.loads(broker.last(f"{BASE}/info") or "{}")["state"] == "listening", "the listener listening")
        finally:
            stop.set()
            await run

    async def test_a_capture_that_cannot_be_opened_again_is_tried_less_and_less_often(self) -> None:
        class Gone(_Card):
            gone = False

            async def enter_monitor(self) -> None:
                if self.gone:
                    raise RadioError("monitor mode: iw failed with status 237")
                await super().enter_monitor()

        broker, card = _Broker(), Gone()
        with mock.patch.object(service_module, "_RECOVER_FIRST", 0.01), mock.patch.object(service_module, "_RECOVER_LONGEST", 0.04):
            s, stop, run = self.start(broker, card)
            try:
                await _until(lambda: _in_session(broker), "the session")
                capture = _Capture.last
                assert capture is not None
                s._recover_delay = 0.01
                with self.assertLogs("hnc_listener.service", "WARNING") as logs:
                    card.gone, capture.running = True, False
                    for _ in range(4):
                        self.pass_time(1)
                        await asyncio.sleep(0.03)
                    self.assertEqual(json.loads(broker.last(f"{BASE}/info") or "{}")["state"], "error")
                    self.assertFalse(json.loads(self.health.read_text())["healthy"])
                    self.assertEqual(s._recover_delay, 0.04, "the wait doubles up to its longest")
                self.assertIn("RadioError", logs.output[0])
                self.assertNotIn("237", " ".join(logs.output), "told by its type, never by its text")
                card.gone = False
                self.pass_time(1)
                await _until(lambda: capture.running, "the capture, once the card is back")
            finally:
                stop.set()
                await run

    async def test_a_card_that_accepts_no_frequency_reads_as_an_error(self) -> None:
        broker, card = _Broker(), _Card(refuse=frozenset({2412, 5240}))
        with self.assertLogs("hnc_listener.service", "WARNING") as logs:
            s, stop, run = self.start(broker, card)
            try:
                await _until(lambda: _in_session(broker), "the session")
                broker.send(f"{BASE}/bssids/1/set", AP_5_TOPIC)
                await _until(lambda: json.loads(broker.last(f"{BASE}/info") or "{}")["state"] == "error", "the error state")
                await _until(lambda: self.health.exists() and not json.loads(self.health.read_text())["healthy"], "the unhealthy report")
            finally:
                stop.set()
                await run
        self.assertTrue(any(record.startswith("ERROR") for record in logs.output), "a listener that hears nothing says so")

    async def test_frames_the_kernel_drops_are_counted_as_dropped(self) -> None:
        broker = _Broker()
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        s, stop, run = self.start(broker)
        try:
            await _until(lambda: _in_session(broker), "the session")
            capture = _Capture.last
            assert capture is not None
            capture.lost = 40
            self.pass_time(60)
            await _until(lambda: json.loads(broker.last(f"{BASE}/health") or "{}").get("dropped_per_minute", 0) > 0, "the frames dropped")
            self.assertEqual(json.loads(broker.last(f"{BASE}/info") or "{}")["dropped"], 40)
        finally:
            stop.set()
            await run

    def test_the_capture_adds_what_the_kernel_dropped_since_it_was_last_asked(self) -> None:
        class Socket:
            def __init__(self) -> None:
                self.answers = [(900).to_bytes(4, "little") + (7).to_bytes(4, "little"),
                                (100).to_bytes(4, "little") + (5).to_bytes(4, "little"), b"\x00"]

            def getsockopt(self, level: int, option: int, size: int) -> bytes:
                if not self.answers:
                    raise OSError("the socket is closed")
                return self.answers.pop(0)

        capture = Capture("wl0", lambda events: None)
        self.assertEqual(capture.dropped(), 0, "a capture that is not open dropped nothing")
        capture._socket = Socket()  # type: ignore[assignment]
        self.assertEqual([capture.dropped() for _ in range(4)], [7, 12, 12, 12], "a short answer and a refusal add nothing")


class Health(Bench):
    async def test_a_steady_listener_publishes_its_health_once(self) -> None:
        broker = _Broker()
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        s, stop, run = self.start(broker)
        try:
            await _until(lambda: _in_session(broker), "the session")
            capture = _Capture.last
            assert capture is not None
            told = lambda: [json.loads(payload) for topic, payload in broker.published if topic == f"{BASE}/health"]  # noqa: E731
            sent = len(told())
            for _ in range(5):
                capture.frames += 1000
                self.pass_time(60)
                await asyncio.sleep(0.03)
            self.assertEqual(len(told()), sent + 1, "a thousand frames a minute, told once")
            capture.frames += 1100
            self.pass_time(60)
            await asyncio.sleep(0.03)
            self.assertEqual(len(told()), sent + 1, "a tenth more is no news")
            capture.frames += 2000
            self.pass_time(60)
            await _until(lambda: len(told()) == sent + 2, "twice as many frames")
            self.assertEqual(told()[-1]["frames_per_minute"], 2000)
        finally:
            stop.set()
            await run

    async def test_refused_clients_are_told_by_their_count(self) -> None:
        broker = _Broker()
        broker.send(f"{BASE}/bssids/1", AP_5_TOPIC)
        s, stop, run = self.start(broker)
        try:
            await _until(lambda: _in_session(broker), "the session")
            capture = _Capture.last
            assert capture is not None
            with self.assertLogs("hnc_listener.service", "WARNING") as logs:
                for n in range(NEW_CLIENTS_A_MINUTE + 25):
                    capture.deliver(ClientFrame(address(n), AP_5, 5240, -50))
                await _until(lambda: any("count=25" in line for line in logs.output), "the refusals")
            self.assertNotIn("02:00:5e", " ".join(logs.output), "no address in the logs")
            self.assertEqual(len(s._tracker.clients), NEW_CLIENTS_A_MINUTE)
        finally:
            stop.set()
            await run


class Removal(Bench):
    async def test_a_listener_taken_out_of_service_clears_what_it_retained(self) -> None:
        broker = _Broker()
        for topic, payload in ((f"{BASE}/status", "offline"), (f"{BASE}/info", "{}"), (f"{BASE}/bssids/1", AP_5_TOPIC),
                               (f"{BASE}/client/{CLIENT_TOPIC}/state", "home"), (f"{BASE}/client/{CLIENT_TOPIC}/attributes", "{}"),
                               (f"{BASE}/radio/{AP_5_TOPIC}/attributes", "{}"), (f"{BASE}/bssids/2", "")):
            broker.send(topic, payload)
        found = Service(self.config, card=_Card())  # type: ignore[arg-type]
        found._mqtt_client = lambda: broker  # type: ignore[method-assign,assignment,return-value]
        cleared = await found.withdraw()
        published = dict(broker.published)
        self.assertEqual(set(published.values()), {""}, "only clearings are published")
        self.assertEqual(cleared, len(published))
        for topic in (f"{BASE}/status", f"{BASE}/info", f"{BASE}/bssids/1", f"{BASE}/client/{CLIENT_TOPIC}/state",
                      f"{DISCOVERY}/client_{CLIENT_TOPIC}/config", f"homeassistant/sensor/hnc_listener_{LISTENER}/radio_{AP_5_TOPIC}/config",
                      f"homeassistant/sensor/hnc_listener_{LISTENER}/radio_{AP_5_TOPIC}_signal/config",
                      f"homeassistant/sensor/hnc_listener_{LISTENER}/status/config", f"homeassistant/text/hnc_listener_{LISTENER}/follow/config"):
            self.assertIn(topic, published)
        self.assertNotIn(f"{BASE}/bssids/2", published, "a topic that holds nothing is left alone")

    async def test_an_entity_known_by_its_discovery_alone_is_cleared_too(self) -> None:
        broker = _Broker()
        # An announcement interrupted after its discovery: the broker holds nothing else for this client.
        orphan = f"{DISCOVERY}/client_{CLIENT_2_TOPIC}/config"
        broker.send(orphan, "{}")
        broker.send(f"{BASE}/status", "offline")
        found = Service(self.config, card=_Card())  # type: ignore[arg-type]
        found._mqtt_client = lambda: broker  # type: ignore[method-assign,assignment,return-value]
        await found.withdraw()
        self.assertIn((orphan, ""), broker.published)
        self.assertIn(f"homeassistant/+/hnc_listener_{LISTENER}/+/config", broker.subscribed, "it asks the broker for its own discovery")

    def test_the_entry_point_names_the_removal_and_what_kept_it_from_running(self) -> None:
        environment = {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}
        with mock.patch.dict("os.environ", environment, clear=True), mock.patch.object(entry.sys, "argv", ["hnc-listener", "remove"]):
            with mock.patch.object(Service, "withdraw", mock.AsyncMock(return_value=3)):
                self.assertEqual(entry.main(), 0)
            with mock.patch.object(Service, "withdraw", mock.AsyncMock(side_effect=aiomqtt.MqttError("refused by broker.test"))), \
                    self.assertLogs("hnc_listener", "ERROR") as logs:
                self.assertEqual(entry.main(), commands.EXIT_BROKER)
            self.assertNotIn("broker.test", logs.output[0], "the broker is never named")
            with mock.patch.object(Service, "withdraw", mock.AsyncMock(side_effect=RadioError("the interface does not exist"))), \
                    self.assertLogs("hnc_listener", "ERROR"):
                self.assertEqual(entry.main(), commands.EXIT_CARD)
        with mock.patch.dict("os.environ", {}, clear=True), mock.patch.object(entry.sys, "argv", ["hnc-listener", "remove"]), \
                self.assertLogs("hnc_listener", "ERROR"):
            self.assertEqual(entry.main(), commands.EXIT_CONFIGURATION)


class LastWords(unittest.TestCase):
    def serve(self, failure: BaseException) -> tuple[int, list[str]]:
        environment = {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}
        with mock.patch.dict("os.environ", environment, clear=True), mock.patch.object(entry.sys, "argv", ["hnc-listener"]), \
                mock.patch.object(Service, "run", mock.AsyncMock(side_effect=failure)), \
                mock.patch.object(logging, "basicConfig"), self.assertLogs("hnc_listener", "ERROR") as logs:
            return entry.main(), logs.output

    def test_a_capture_that_cannot_be_opened_says_what_is_missing(self) -> None:
        code, lines = self.serve(CaptureError("the capture socket could not be opened (PermissionError)"))
        self.assertEqual(code, commands.EXIT_CAPTURE)
        self.assertEqual(len(lines), 1)
        self.assertIn("NET_RAW", lines[0])

    def test_an_unforeseen_error_is_one_line_with_its_type_and_its_place(self) -> None:
        def fail() -> None:
            raise ValueError("invalid literal for int() with base 10: 'a part of a topic'")

        try:
            service_module._rate_moved(fail(), 0)  # type: ignore[func-returns-value]
        except ValueError as raised:
            group = ExceptionGroup("unhandled errors in a TaskGroup", [raised, KeyError("02:00:5e:10:00:01")])
        code, lines = self.serve(group)
        self.assertEqual(code, commands.EXIT_UNFORESEEN)
        self.assertEqual(len(lines), 1, "one line, no traceback")
        self.assertIn("KeyError, ValueError", lines[0])
        self.assertNotIn("a part of a topic", lines[0], "never the text of the error")
        self.assertNotIn("02:00:5e", lines[0])

    def test_an_error_raised_in_the_listener_names_its_place(self) -> None:
        try:
            Service(load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}), card=_Card())._require_contract()  # type: ignore[arg-type]
        except RuntimeError as raised:
            self.assertRegex(commands._named(raised), r"^RuntimeError at service\.py:\d+$")


if __name__ == "__main__":
    unittest.main()
