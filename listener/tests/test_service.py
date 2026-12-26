"""The service from the start of the card to its release, with a card, a capture and a broker that are not real."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import AsyncIterator, Callable
from pathlib import Path
from typing import Any
from unittest import mock

import aiomqtt

from hnc_listener import __main__ as entry
from hnc_listener import commands, health, logs
from hnc_listener import service as service_module
from hnc_listener.capture import Event
from hnc_listener.config import load
from hnc_listener.frames import ClientFrame, RadioBeacon
from hnc_listener.radio import RadioError
from hnc_listener.service import Service
from synthetic import AP_5, CLIENT, SSID

LISTENER = "02005e00ff01"
BASE = f"ha_network_center/listener/{LISTENER}"
PREFIX = f"homeassistant/text/hnc_listener_{LISTENER}"


class _Message:
    def __init__(self, topic: str, payload: str | bytes | None) -> None:
        self.topic = topic
        self.payload = payload.encode() if isinstance(payload, str) else payload


class _Broker:
    """A broker session: it records what is published and delivers the commands it is given."""

    def __init__(self, fail_first: int = 0) -> None:
        self.published: list[tuple[str, str]] = []
        self.subscribed: list[str] = []
        self.sessions = 0
        self._fail = fail_first
        self._inbox: asyncio.Queue[_Message | None] = asyncio.Queue()

    async def __aenter__(self) -> _Broker:
        self.sessions += 1
        if self.sessions <= self._fail:
            raise aiomqtt.MqttError("refused")
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None

    async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        self.published.append((topic, payload))

    async def subscribe(self, topic: str, qos: int = 0) -> None:
        self.subscribed.append(topic)

    async def unsubscribe(self, topic: str) -> None:
        self.subscribed.remove(topic)

    def send(self, topic: str, payload: str | bytes | None) -> None:
        self._inbox.put_nowait(_Message(topic, payload))

    def drop(self) -> None:
        """End the session, as a broker that goes away does."""
        self._inbox.put_nowait(None)

    @property
    def messages(self) -> AsyncIterator[_Message]:
        async def stream() -> AsyncIterator[_Message]:
            while (message := await self._inbox.get()) is not None:
                yield message
            raise aiomqtt.MqttError("connection lost")

        return stream()

    def last(self, topic: str) -> str | None:
        found = [payload for name, payload in self.published if name == topic]
        return found[-1] if found else None


class _Card:
    def __init__(self, refuse: frozenset[int] = frozenset(), broken: bool = False, widest: int = 160) -> None:
        self.tuned: list[int] = []
        # Every tuning as it was asked (frequency, width, centre), and the widest channel the card accepts.
        self.asked: list[tuple[int, int, int | None]] = []
        self._widest = widest
        self.monitor: list[str] = []
        self._refuse, self._broken = refuse, broken

    def mac(self) -> str:
        return "02:00:5e:00:ff:01"

    async def frequencies(self) -> tuple[int, ...]:
        if self._broken:
            raise RadioError("the card lists no frequency")
        return (2412, 5240)

    async def enter_monitor(self) -> None:
        self.monitor.append("enter")

    async def leave_monitor(self) -> None:
        self.monitor.append("leave")

    async def tune(self, frequency: int, width: int = 20, centre: int | None = None) -> None:
        self.asked.append((frequency, width, centre))
        if frequency in self._refuse or width > self._widest:
            raise RadioError("refused")
        self.tuned.append(frequency)


class _Capture:
    """Stands for the raw socket: the test delivers the frames itself."""

    last: _Capture | None = None

    def __init__(self, interface: str, deliver: Callable[[list[Event]], None]) -> None:
        self._deliver, self.running, self.opened, self.closed = deliver, False, False, False
        self.openings = 0
        self.frames = 0
        # Frames the kernel dropped, as the capture reports them; how many times it was opened.
        self.lost = 0
        self.opens = 0
        self.declared: frozenset[str] = frozenset()
        type(self).last = self

    def deliver(self, *events: Event) -> None:
        """What one reading of the card says."""
        self._deliver(list(events))

    def open(self, declared: frozenset[str]) -> None:
        self.declared, self.running, self.opened = declared, True, True
        self.openings += 1
        self.opens += 1

    def dropped(self) -> int:
        return self.lost

    def set_declared(self, declared: frozenset[str]) -> None:
        self.declared = declared

    def close(self) -> None:
        self.running, self.closed = False, True


def _in_session(broker: _Broker) -> bool:
    """Whether the service has restored its last run and now listens to its commands."""
    return f"{BASE}/bssids/1/set" in broker.subscribed


async def _until(condition: Callable[[], Any], what: str) -> None:
    for _ in range(400):
        if condition():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("never happened: " + what)


class Run(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.health = Path(folder.name) / "run" / "health"
        config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "HEALTH_FILE": str(self.health)})
        self.config = dataclasses.replace(config, dwell=0.001)
        # The loops of the service wait in seconds: the test shortens every wait.
        for name, value in (("_TICK", 0.01), ("_HEALTH_EVERY", 0.01), ("_RESTORE_QUIET", 0.01), ("_RESTORE_LONGEST", 0.05),
                            ("_RECONNECT_FIRST", 0.01), ("_RECONNECT_LONGEST", 0.02), ("Capture", _Capture)):
            patch = mock.patch.object(service_module, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def start(self, broker: _Broker, card: _Card) -> tuple[Service, asyncio.Event, asyncio.Task[None]]:
        found = Service(self.config, card=card)  # type: ignore[arg-type]
        found._mqtt_client = lambda: broker  # type: ignore[method-assign,assignment,return-value]
        stop = asyncio.Event()
        return found, stop, asyncio.create_task(found.run(stop))

    async def test_a_run_announces_itself_follows_its_commands_and_gives_the_card_back(self) -> None:
        broker, card = _Broker(), _Card()
        s, stop, run = self.start(broker, card)
        try:
            await _until(lambda: _in_session(broker), "the session")
            self.assertEqual(broker.last(f"{BASE}/status"), "online")
            self.assertEqual(json.loads(broker.last(f"{BASE}/info") or "{}")["state"], "idle", "nothing is declared yet")
            self.assertIn(f"{PREFIX}/bssids_1/config", [topic for topic, _ in broker.published])
            self.assertIn(f"{PREFIX}/follow/config", [topic for topic, _ in broker.published])
            self.assertEqual(card.monitor, ["enter"])
            capture = _Capture.last
            assert capture is not None
            self.assertTrue(capture.opened)

            # A slot written by Network Center: the capture keeps those frames and the card starts hopping.
            broker.send(f"{BASE}/bssids/1/set", "02005e000001")
            await _until(lambda: capture.declared == frozenset({AP_5}), "the declared BSSID")
            await _until(lambda: 5240 in card.tuned, "the first hop")
            self.assertEqual(json.loads(broker.last(f"{BASE}/info") or "{}")["state"], "listening")

            # Frames delivered by the capture are published as a radio, then as a client.
            capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"))
            capture.deliver(ClientFrame(CLIENT, AP_5, 5240, -55))
            await _until(lambda: broker.last(f"{BASE}/client/02005e100001/state") == "home", "the client")
            self.assertEqual(broker.last(f"{BASE}/radio/02005e000001/state"), "48")

            # Network Center removed two devices: what the broker holds of them is cleared, the one this run
            # never heard included, and the first is announced again only once it is heard.
            sent = len(broker.published)
            broker.send(f"{BASE}/forget/set", "ffffffffffff")
            broker.send(f"{BASE}/forget/set", "")
            broker.send(f"{BASE}/forget/set", "02005e100001 02005e100002")
            await _until(lambda: broker.last(f"{BASE}/client/02005e100002/attributes") == "", "the forgotten clients")
            cleared = [topic for topic, payload in broker.published[sent:] if not payload]
            self.assertEqual(cleared, [topic for mac in ("02005e100001", "02005e100002") for topic in (
                f"homeassistant/device_tracker/hnc_listener_{LISTENER}/client_{mac}/config",
                f"{BASE}/client/{mac}/state", f"{BASE}/client/{mac}/attributes")], "refused lists clear nothing")
            self.assertEqual(s._tracker.clients, {})
            capture.deliver(ClientFrame(CLIENT, AP_5, 5240, -55))
            await _until(lambda: broker.last(f"{BASE}/client/02005e100001/state") == "home", "the client heard again")

            # The radio to follow, a payload that is no text, and a topic the service does not know.
            broker.send(f"{BASE}/follow/set", "02005e000001")
            await _until(lambda: broker.last(f"{BASE}/follow") == "02005e000001", "the radio to follow")
            broker.send(f"{BASE}/bssids/2/set", None)
            broker.send(f"{BASE}/unknown", "x")

            # Home Assistant restarts: the discovery and the state are sent again.
            sent = len([topic for topic, _ in broker.published if topic == f"{PREFIX}/bssids_1/config"])
            broker.send("homeassistant/status", "offline")
            broker.send("homeassistant/status", "online")
            await _until(lambda: len([t for t, _ in broker.published if t == f"{PREFIX}/bssids_1/config"]) == sent + 1,
                         "the discovery sent again")
            self.assertEqual(broker.last(f"{BASE}/client/02005e100001/state"), "home", "the clients are announced again")

            # The health file says the service is well, and the container check reads it.
            await _until(self.health.exists, "the health file")
            self.assertTrue(json.loads(self.health.read_text())["healthy"])
            with mock.patch.dict(os.environ, {"HEALTH_FILE": str(self.health)}):
                self.assertEqual(health.check(), 0)
        finally:
            stop.set()
            await run
        self.assertEqual(card.monitor, ["enter", "leave"], "the card is given back")
        self.assertEqual(broker.published[-1], (f"{BASE}/status", "offline"), "its last message says that it stops")
        self.assertTrue(_Capture.last is not None and _Capture.last.closed)
        self.assertFalse(json.loads(self.health.read_text())["healthy"], "a stopped service no longer reads healthy")
        with mock.patch.dict(os.environ, {"HEALTH_FILE": str(self.health)}):
            self.assertEqual(health.check(), 1)

    async def test_a_broker_that_refuses_or_goes_away_is_tried_again(self) -> None:
        broker, card = _Broker(fail_first=1), _Card()
        with self.assertLogs("hnc_listener.service", "WARNING") as logs:
            s, stop, run = self.start(broker, card)
            try:
                await _until(lambda: broker.last(f"{BASE}/status") == "online", "the second attempt")
                self.assertEqual(broker.sessions, 2)
                self.assertIsNone(s._mqtt_down_since)
                broker.drop()
                await _until(lambda: broker.sessions == 3, "the session after the broker went away")
                await _until(lambda: s._client is broker, "the new session")
            finally:
                stop.set()
                await run
        self.assertEqual(len([line for line in logs.output if "MqttError" in line]), 2, "each lost session is told by its type")
        self.assertNotIn("refused", " ".join(logs.output), "never by its text")

    async def test_a_frequency_the_card_refuses_is_left_out(self) -> None:
        broker, card = _Broker(), _Card(refuse=frozenset({2412}))
        with self.assertLogs("hnc_listener.service", "WARNING"):
            s, stop, run = self.start(broker, card)
            try:
                await _until(lambda: _in_session(broker), "the session")
                broker.send(f"{BASE}/bssids/1/set", "02005e000001")
                await _until(lambda: card.tuned.count(5240) >= 1 and s._listening == (5240,), "the plan without the refused frequency")
            finally:
                stop.set()
                await run
        self.assertNotIn(2412, card.tuned)

    async def test_a_capture_that_stopped_reads_as_an_error_and_as_unhealthy(self) -> None:
        broker, card = _Broker(), _Card()
        s, stop, run = self.start(broker, card)
        try:
            await _until(lambda: _in_session(broker), "the session")
            capture = _Capture.last
            assert capture is not None
            capture.running = False
            await s._publish_info()
            self.assertEqual(json.loads(broker.last(f"{BASE}/info") or "{}")["state"], "error")
            await _until(lambda: self.health.exists() and not json.loads(self.health.read_text())["healthy"], "the unhealthy report")
        finally:
            stop.set()
            await run

    async def test_a_card_that_cannot_be_prepared_stops_the_service(self) -> None:
        found = Service(self.config, card=_Card(broken=True))  # type: ignore[arg-type]
        with self.assertLogs("hnc_listener.service", "ERROR"), self.assertRaises(RadioError):
            await found.run(asyncio.Event())

    async def test_a_publication_the_broker_loses_is_not_an_error(self) -> None:
        class Lossy(_Broker):
            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                raise aiomqtt.MqttError("lost")

        found = Service(self.config, card=_Card())  # type: ignore[arg-type]
        found._client = Lossy()  # type: ignore[assignment]
        with self.assertLogs("hnc_listener.service", "DEBUG") as logs:
            self.assertFalse(await found._publish("topic", "payload"), "the caller knows that nothing was received")
        self.assertIn("MqttError", logs.output[0])
        found._client = None
        self.assertFalse(await found._publish("topic", "payload"), "nor without a broker")

    async def test_a_broker_that_no_longer_answers_does_not_hold_the_stop(self) -> None:
        class Silent(_Broker):
            leaving = False

            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                if self.leaving:
                    await asyncio.sleep(3600)
                await super().publish(topic, payload, qos, retain)

        broker = Silent()
        with mock.patch.object(service_module, "_GOODBYE", 0.02):
            s, stop, run = self.start(broker, _Card())
            await _until(lambda: _in_session(broker), "the session")
            broker.leaving = True
            stop.set()
            await asyncio.wait_for(run, 2)
        self.assertNotIn((f"{BASE}/status", "offline"), broker.published)

    async def forgetting(self, heard_again: bool) -> tuple[_Broker, Service, list[str]]:
        """A client forgotten while no broker is connected, then the broker back."""
        class Away(_Broker):
            away = False

            async def __aenter__(self) -> _Broker:
                if self.away:
                    self.sessions += 1
                    raise aiomqtt.MqttError("refused")
                return await super().__aenter__()

        broker, clock = Away(), [1_767_000_000.0]
        found = Service(dataclasses.replace(self.config, forget_after=3600.0), card=_Card(), clock=lambda: clock[0],  # type: ignore[arg-type]
                        elapsed=lambda: clock[0])
        found._mqtt_client = lambda: broker  # type: ignore[method-assign,assignment,return-value]
        stop = asyncio.Event()
        run = asyncio.create_task(found.run(stop))
        topics = []
        try:
            with self.assertLogs("hnc_listener.service", "WARNING"):
                await _until(lambda: _in_session(broker), "the session")
                topics = found._require_contract().client_removal(CLIENT)
                broker.send(f"{BASE}/bssids/1/set", "02005e000001")
                capture = _Capture.last
                assert capture is not None
                await _until(lambda: capture.declared == frozenset({AP_5}), "the declared BSSID")
                capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"))
                capture.deliver(ClientFrame(CLIENT, AP_5, 5240, -55))
                await _until(lambda: broker.last(topics[1]) == "home", "the client")
                # The broker goes away, and the client is silent for longer than it is remembered.
                broker.away = True
                broker.drop()
                await _until(lambda: found._client is None, "the lost session")
                clock[0] += 7200.0
                await _until(lambda: CLIENT not in found._tracker.clients, "the client forgotten")
                self.assertIn((service_module.Kind.CLIENT, CLIENT), found._removals, "its removal waits for a broker")
                self.assertEqual(broker.last(topics[0]) == "", False, "nothing could be sent")
                if heard_again:
                    capture.deliver(ClientFrame(CLIENT, AP_5, 5240, -50))
                    await _until(lambda: CLIENT in found._tracker.clients, "the client heard again")
                broker.away = False
                await _until(lambda: found._client is broker and not found._removals, "the broker back and nothing left to remove")
        finally:
            stop.set()
            await run
        return broker, found, topics

    async def test_a_removal_the_broker_did_not_receive_is_sent_by_the_next_session(self) -> None:
        broker, _found, topics = await self.forgetting(heard_again=False)
        self.assertEqual([broker.last(topic) for topic in topics], ["", "", ""], "the entity and its retained messages are cleared")

    async def test_a_client_heard_again_before_the_broker_is_back_is_not_removed(self) -> None:
        broker, _found, topics = await self.forgetting(heard_again=True)
        self.assertNotIn((topics[0], ""), broker.published, "its entity is never withdrawn")
        self.assertEqual(broker.last(topics[1]), "home")

    async def reconnected(self, kept: list[tuple[str, str]]) -> tuple[_Broker, Service, list[str], int]:
        """Two clients announced, the session lost, then the broker back with only ``kept`` retained."""
        broker = _Broker()
        found, stop, run = self.start(broker, _Card())
        try:
            await _until(lambda: _in_session(broker), "the session")
            topics = found._require_contract().client_removal(CLIENT)
            broker.send(f"{BASE}/bssids/1/set", "02005e000001")
            capture = _Capture.last
            assert capture is not None
            await _until(lambda: capture.declared == frozenset({AP_5}), "the declared BSSID")
            capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"))
            for mac in (CLIENT, "02:00:5e:10:00:02"):
                capture.deliver(ClientFrame(mac, AP_5, 5240, -55))
            await _until(lambda: len(found._received) == 2, "both clients")
            already = len(broker.published)
            broker.drop()
            for topic, payload in kept:
                broker.send(topic, payload)
            await _until(lambda: broker.sessions == 2 and any(item == (f"{BASE}/status", "online") for item in broker.published[already:]), "the session back")
            capture.deliver(ClientFrame(CLIENT, AP_5, 5240, -50))
            await _until(lambda: broker.last(topics[1]) == "home" and CLIENT in found._received, "the client heard again")
        finally:
            stop.set()
            await run
        return broker, found, topics, already

    async def test_a_client_removed_while_no_session_held_is_not_announced_from_memory(self) -> None:
        # Its messages were cleared from the broker meanwhile, and the command to forget it was lost.
        with self.assertLogs("hnc_listener.service", "INFO") as logs:
            broker, _found, topics, already = await self.reconnected([(f"{BASE}/bssids/1", "02005e000001"),
                                                                     (f"{BASE}/client/02005e100002/state", "home")])
        said = [payload != "" for topic, payload in broker.published[already:] if topic == topics[0]]
        self.assertEqual(said, [False, True], "cleared once more, then announced only once it was heard")
        online = broker.published.index((f"{BASE}/status", "online"), already)
        self.assertFalse(any(topic == topics[0] and payload for topic, payload in broker.published[already:online]), "never from memory")
        self.assertTrue(any("while the broker was out of reach: count=1" in line for line in logs.output))
        self.assertNotIn(CLIENT, "".join(logs.output))

    async def test_a_broker_that_lost_everything_is_told_everything_again(self) -> None:
        broker, found, topics, already = await self.reconnected([])
        online = broker.published.index((f"{BASE}/status", "online"), already)
        self.assertTrue(any(topic == topics[0] and payload for topic, payload in broker.published[already:online]))
        self.assertEqual(len(found._received), 2)

    def offline_service(self, broker: _Broker) -> Service:
        """A service with its contract and a broker, whose loops do not run: the test asks for each change."""
        found = Service(self.config, card=_Card())  # type: ignore[arg-type]
        found._contract = service_module.Contract(LISTENER, "Listener", "en", "Wi-Fi listener (Docker)", "homeassistant")
        found._client = broker  # type: ignore[assignment]
        return found

    async def test_a_client_heard_again_while_its_removal_is_published_keeps_its_announcement(self) -> None:
        # The clock asks for a removal, whose first message is still on its way when the capture
        # hears the client again and asks for its announcement.
        started, released = asyncio.Event(), asyncio.Event()

        class Slow(_Broker):
            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                if payload == "" and not released.is_set():
                    started.set()
                    await released.wait()
                await super().publish(topic, payload, qos, retain)

        broker = Slow()
        found = self.offline_service(broker)
        topics = found._require_contract().client_removal(CLIENT)
        removal = service_module.Change(service_module.Kind.CLIENT, CLIENT, service_module.Action.REMOVE)
        announce = service_module.Change(service_module.Kind.CLIENT, CLIENT, service_module.Action.ANNOUNCE)
        removing = asyncio.create_task(found._publish_change(removal))
        await asyncio.wait_for(started.wait(), 2)
        now = time.time()
        found._tracker.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": now - 1}, now, home=True)
        announcing = asyncio.create_task(found._publish_change(announce))
        await asyncio.sleep(0.02)
        self.assertEqual(broker.published, [], "the announcement waits for the removal to end")
        released.set()
        await asyncio.wait_for(asyncio.gather(removing, announcing), 2)
        self.assertEqual(found._removals, {}, "nothing is left to remove, and the removal did not fail on its own entry")
        self.assertNotEqual(broker.last(topics[0]), "", "the entity announced last stands")
        self.assertEqual(broker.last(topics[1]), "home")
        order = [payload == "" for topic, payload in broker.published if topic == topics[0]]
        self.assertEqual(order, [True, False], "the removal whole, then the announcement")

    async def test_a_removal_that_waited_behind_the_return_of_its_client_withdraws_nothing(self) -> None:
        broker = _Broker()
        found = self.offline_service(broker)
        topics = found._require_contract().client_removal(CLIENT)
        now = time.time()
        # Forgotten, then heard again before the removal had its turn: the tracker holds the client.
        found._removals[service_module.Kind.CLIENT, CLIENT] = None
        found._tracker.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": now - 1}, now, home=True)
        await found._publish_change(service_module.Change(service_module.Kind.CLIENT, CLIENT, service_module.Action.ANNOUNCE))
        await found._publish_change(service_module.Change(service_module.Kind.CLIENT, CLIENT, service_module.Action.REMOVE))
        self.assertNotIn((topics[0], ""), broker.published, "a client heard again is never withdrawn")
        self.assertEqual((broker.last(topics[1]), found._removals), ("home", {}))

    async def test_the_channel_plan_starts_as_soon_as_the_slots_are_taken_back(self) -> None:
        # The broker kept a slot, which it hands back once the channel plan has already started with
        # nothing declared. Nothing writes the slot again, since Home Assistant finds it as it wants it.
        broker, card = _Broker(), _Card()
        with mock.patch.object(service_module, "_RESTORE_QUIET", 0.3), mock.patch.object(service_module, "_RESTORE_LONGEST", 0.6):
            _s, stop, run = self.start(broker, card)
            try:
                await asyncio.sleep(0.05)
                self.assertEqual(card.tuned, [], "nothing is declared yet: the plan waits")
                broker.send(f"{BASE}/bssids/1", "02005e000001")
                await _until(lambda: _in_session(broker), "the session")
                await _until(lambda: 5240 in card.tuned, "the first hop, without waiting out the idle delay")
            finally:
                stop.set()
                await run

    async def test_a_removal_the_broker_loses_stays_to_send(self) -> None:
        class Lossy(_Broker):
            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                if payload == "":
                    raise aiomqtt.MqttError("lost")
                await super().publish(topic, payload, qos, retain)

        found = Service(self.config, card=_Card())  # type: ignore[arg-type]
        found._contract = service_module.Contract(LISTENER, "Listener", "en", "Wi-Fi listener (Docker)", "homeassistant")
        found._client = Lossy()  # type: ignore[assignment]
        removal = service_module.Change(service_module.Kind.CLIENT, CLIENT, service_module.Action.REMOVE)
        with self.assertLogs("hnc_listener.service", "DEBUG"):
            await found._publish_change(removal)
        self.assertEqual(list(found._removals), [(service_module.Kind.CLIENT, CLIENT)])
        found._client = _Broker()  # type: ignore[assignment]
        await found._publish_change(removal)
        self.assertEqual(found._removals, {})


class Client(unittest.TestCase):
    def service(self, **settings: str) -> Service:
        config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", **settings})
        found = Service(config, card=_Card())  # type: ignore[arg-type]
        found._contract = service_module.Contract(LISTENER, "", "en", "Wi-Fi listener (Docker)")
        return found

    def test_the_client_names_the_listener_and_leaves_its_last_will(self) -> None:
        with mock.patch.object(aiomqtt, "Client") as client, mock.patch.object(aiomqtt, "Will") as will:
            self.service()._mqtt_client()
        self.assertEqual(client.call_args.args, ("broker.test", 1883))
        self.assertEqual(client.call_args.kwargs["identifier"], f"hnc_listener_{LISTENER}")
        self.assertIsNone(client.call_args.kwargs["tls_context"])
        self.assertEqual(will.call_args.args, (f"{BASE}/status", "offline"))
        self.assertEqual(will.call_args.kwargs, {"qos": 1, "retain": True})

    def test_tls_is_checked_against_the_system_authorities(self) -> None:
        with mock.patch.object(aiomqtt, "Client") as client:
            self.service(MQTT_TLS="true")._mqtt_client()
        self.assertIsNotNone(client.call_args.kwargs["tls_context"])

    def test_a_service_that_has_not_started_has_no_contract(self) -> None:
        found = Service(load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}), card=_Card())  # type: ignore[arg-type]
        with self.assertRaises(RuntimeError):
            found._require_contract()


class Health(unittest.TestCase):
    def check(self, content: str | None) -> int:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "health"
            if content is not None:
                path.write_text(content, encoding="ascii")
            with mock.patch.dict(os.environ, {"HEALTH_FILE": str(path)}):
                return health.check()

    def test_the_container_check_reads_a_fresh_healthy_report_only(self) -> None:
        now = round(time.time())
        self.assertEqual(self.check(json.dumps({"healthy": True, "at": now})), 0)
        self.assertEqual(self.check(json.dumps({"healthy": True, "at": now - 120})), 1, "a stuck service stops writing")
        self.assertEqual(self.check(json.dumps({"healthy": False, "at": now})), 1)
        self.assertEqual(self.check("not json"), 1)
        self.assertEqual(self.check(json.dumps([1])), 1)
        self.assertEqual(self.check(None), 1, "no report yet")

    def test_the_entry_point_answers_the_health_command(self) -> None:
        for answer in (0, 1):
            with mock.patch.object(entry.sys, "argv", ["hnc_listener", "health"]), mock.patch.object(health, "check", return_value=answer):
                self.assertEqual(entry.main(), answer)

    def test_the_container_check_loads_nothing_of_the_service(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "health"
            health.write(path, True, round(time.time()))
            program = ("import runpy, sys\nsys.argv = ['hnc_listener', 'health']\n"
                       "try:\n    runpy.run_module('hnc_listener', run_name='__main__')\n"
                       "except SystemExit as end:\n    print(end.code, *sorted(sys.modules))\n")
            done = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, check=True, timeout=60,
                                  env={**os.environ, "HEALTH_FILE": str(path), "PYTHONPATH": str(Path(entry.__file__).parents[1])})
        code, *loaded = done.stdout.split()
        self.assertEqual(code, "0", "a fresh healthy report")
        self.assertEqual({name for name in loaded if name.startswith("hnc_listener")}, {"hnc_listener", "hnc_listener.health"})
        self.assertFalse({"asyncio", "aiomqtt", "pyroute2", "ssl"} & set(loaded), "it runs twice a minute, for ever")

    def test_the_health_file_is_written_wherever_its_folder_is(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "new" / "health"
            health.write(path, False, 12)
            self.assertEqual(json.loads(path.read_text(encoding="ascii")), {"healthy": False, "at": 12})

    def test_a_refused_configuration_and_a_refused_card_end_the_service_with_their_code(self) -> None:
        async def serve(environment: dict[str, str], card_error: bool) -> int:
            with mock.patch.dict(os.environ, environment, clear=True), contextlib.ExitStack() as stack:
                loop = asyncio.get_running_loop()
                stack.enter_context(mock.patch.object(loop, "add_signal_handler"))
                run = mock.AsyncMock(side_effect=RadioError("no card") if card_error else None)
                stack.enter_context(mock.patch.object(commands.Service, "run", run))
                stack.enter_context(mock.patch.object(commands.Service, "__init__", lambda self, config: None))
                return await commands._serve()

        valid = {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}
        with self.assertLogs("hnc_listener", "ERROR"):
            self.assertEqual(asyncio.run(serve({}, False)), 2)
        self.assertEqual(asyncio.run(serve(valid, True)), 1)
        self.assertEqual(asyncio.run(serve(valid, False)), 0)
        with mock.patch.object(entry.sys, "argv", ["hnc_listener"]), mock.patch.object(commands.logging, "basicConfig") as logging_setup, \
                mock.patch.dict(os.environ, {"LOG_LEVEL": "verbose"}), mock.patch.object(commands.asyncio, "run", return_value=0) as run:
            run.side_effect = lambda coroutine: (coroutine.close(), 0)[1]
            self.assertEqual(entry.main(), 0)
        self.addCleanup(logging.getLogger(logs.ROOT).setLevel, logging.NOTSET)
        self.assertEqual(logs.current_level(), "INFO", "an unknown level falls back to INFO")
        self.assertEqual(logging_setup.call_args.kwargs["level"], logging.WARNING, "the libraries stay at WARNING")


if __name__ == "__main__":
    unittest.main()
