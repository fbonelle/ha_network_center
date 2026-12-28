"""The service from the start of the card to its release, with a card, a capture and a broker that are not real."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import aiomqtt
from harness import Broker, FakeCapture, FakeCard, Running, RunningAgent, at_rest, in_session, quicken, settings, shortened, start, until, BASE, LISTENER, PREFIX
from hnc_agent import __main__ as entry
from hnc_agent import commands
from hnc_agent.core import health, logs
from hnc_agent.service import Service
from hnc_agent.wifi.frames import ClientFrame, RadioBeacon
from hnc_agent.wifi.tracker import Action, Change, Kind
from synthetic import AP_5, CLIENT, SSID


class Run(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.health = Path(folder.name) / "run" / "health"
        self.config = settings(HEALTH_FILE=str(self.health))
        # The loops of the service wait in seconds: the test shortens every wait.
        quicken(self)

    def start(self, broker: Broker, card: FakeCard) -> tuple[RunningAgent, asyncio.Event, asyncio.Task[None]]:
        return start(self, broker, card, self.config)

    async def test_a_run_announces_itself_follows_its_commands_and_gives_the_card_back(self) -> None:
        broker, card = Broker(), FakeCard()
        s, stop, run = self.start(broker, card)
        try:
            await until(lambda: in_session(broker), "the session")
            self.assertEqual(broker.last(f"{BASE}/status"), "online")
            self.assertEqual(json.loads(broker.last(f"{BASE}/info") or "{}")["state"], "idle", "nothing is declared yet")
            self.assertIn(f"{PREFIX}/bssids_1/config", [topic for topic, _ in broker.published])
            self.assertIn(f"{PREFIX}/follow/config", [topic for topic, _ in broker.published])
            self.assertEqual(card.monitor, ["enter"])
            capture = FakeCapture.last
            assert capture is not None
            self.assertTrue(capture.opened)

            # A slot written by Network Center: the capture keeps those frames and the card starts hopping.
            broker.send(f"{BASE}/bssids/1/set", "02005e000001")
            await until(lambda: capture.declared == frozenset({AP_5}), "the declared BSSID")
            await until(lambda: 5240 in card.tuned, "the first hop")
            self.assertEqual(json.loads(broker.last(f"{BASE}/info") or "{}")["state"], "listening")

            # Frames delivered by the capture are published as a radio, then as a client.
            capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"))
            capture.deliver(*[ClientFrame(CLIENT, AP_5, 5240, -55)] * 2)
            await until(lambda: broker.last(f"{BASE}/client/02005e100001/state") == "home", "the client")
            self.assertEqual(broker.last(f"{BASE}/radio/02005e000001/state"), "48")

            # Network Center removed two devices: what the broker holds of them is cleared, the one this run
            # never heard included, and the first is announced again only once it is heard.
            sent = len(broker.published)
            broker.send(f"{BASE}/forget/set", "ffffffffffff")
            broker.send(f"{BASE}/forget/set", "")
            broker.send(f"{BASE}/forget/set", "02005e100001 02005e100002")
            await until(lambda: broker.last(f"{BASE}/client/02005e100002/attributes") == "", "the forgotten clients")
            cleared = [topic for topic, payload in broker.published[sent:] if not payload]
            self.assertEqual(cleared, [topic for mac in ("02005e100001", "02005e100002") for topic in (
                f"homeassistant/device_tracker/hnc_listener_{LISTENER}/client_{mac}/config",
                f"{BASE}/client/{mac}/state", f"{BASE}/client/{mac}/attributes")], "refused lists clear nothing")
            self.assertEqual(s.wifi.state.tracker.clients, {})
            capture.deliver(*[ClientFrame(CLIENT, AP_5, 5240, -55)] * 2)
            await until(lambda: broker.last(f"{BASE}/client/02005e100001/state") == "home", "the client heard again")

            # The radio to follow, a payload that is no text, and a topic the service does not know.
            broker.send(f"{BASE}/follow/set", "02005e000001")
            await until(lambda: broker.last(f"{BASE}/follow") == "02005e000001", "the radio to follow")
            broker.send(f"{BASE}/bssids/2/set", None)
            broker.send(f"{BASE}/unknown", "x")

            # Home Assistant restarts: the discovery and the state are sent again.
            sent = len([topic for topic, _ in broker.published if topic == f"{PREFIX}/bssids_1/config"])
            broker.send("homeassistant/status", "offline")
            broker.send("homeassistant/status", "online")
            await until(lambda: len([t for t, _ in broker.published if t == f"{PREFIX}/bssids_1/config"]) == sent + 1,
                         "the discovery sent again")
            self.assertEqual(broker.last(f"{BASE}/client/02005e100001/state"), "home", "the clients are announced again")

            # The health file says the service is well, and the container check reads it.
            await until(self.health.exists, "the health file")
            self.assertTrue(json.loads(self.health.read_text())["healthy"])
            with mock.patch.dict(os.environ, {"HEALTH_FILE": str(self.health)}):
                self.assertEqual(health.check(), 0)
        finally:
            stop.set()
            await run
        self.assertEqual(card.monitor, ["enter", "leave"], "the card is given back")
        self.assertEqual(broker.published[-1], (f"{BASE}/status", "offline"), "its last message says that it stops")
        self.assertTrue(FakeCapture.last is not None and FakeCapture.last.closed)
        self.assertFalse(json.loads(self.health.read_text())["healthy"], "a stopped service no longer reads healthy")
        with mock.patch.dict(os.environ, {"HEALTH_FILE": str(self.health)}):
            self.assertEqual(health.check(), 1)

    async def test_a_broker_that_refuses_or_goes_away_is_tried_again(self) -> None:
        broker, card = Broker(fail_first=1), FakeCard()
        with self.assertLogs("hnc_agent", "WARNING") as logs:
            s, stop, run = self.start(broker, card)
            try:
                await until(lambda: broker.last(f"{BASE}/status") == "online", "the second attempt")
                self.assertEqual(broker.sessions, 2)
                self.assertIsNone(s.link.down_since)
                broker.drop()
                await until(lambda: broker.sessions == 3, "the session after the broker went away")
                await until(lambda: s.link.client is broker, "the new session")
            finally:
                stop.set()
                await run
        self.assertEqual(len([line for line in logs.output if "MqttError" in line]), 2, "each lost session is told by its type")
        self.assertNotIn("refused", " ".join(logs.output), "never by its text")

    async def test_a_frequency_the_card_refuses_is_left_out(self) -> None:
        broker, card = Broker(), FakeCard(refuse=frozenset({2412}))
        with self.assertLogs("hnc_agent", "WARNING"):
            s, stop, run = self.start(broker, card)
            try:
                await until(lambda: in_session(broker), "the session")
                broker.send(f"{BASE}/bssids/1/set", "02005e000001")
                await until(lambda: card.tuned.count(5240) >= 1 and s.wifi.state.listening == (5240,), "the plan without the refused frequency")
            finally:
                stop.set()
                await run
        self.assertNotIn(2412, card.tuned)

    async def test_a_capture_that_stopped_reads_as_an_error_and_as_unhealthy(self) -> None:
        broker, card = Broker(), FakeCard()
        s, stop, run = self.start(broker, card)
        try:
            await until(lambda: in_session(broker), "the session")
            capture = FakeCapture.last
            assert capture is not None
            capture.running = False
            await s.wifi.publisher.info()
            self.assertEqual(json.loads(broker.last(f"{BASE}/info") or "{}")["state"], "error")
            await until(lambda: self.health.exists() and not json.loads(self.health.read_text())["healthy"], "the unhealthy report")
        finally:
            stop.set()
            await run

    async def test_a_publication_the_broker_loses_is_not_an_error(self) -> None:
        class Lossy(Broker):
            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                raise aiomqtt.MqttError("lost")

        found, _ = at_rest(Lossy())
        with self.assertLogs("hnc_agent", "DEBUG") as logs:
            self.assertFalse(await found.wifi.publisher.publish("topic", "payload"), "the caller knows that nothing was received")
        self.assertIn("MqttError", logs.output[0])
        found.link.client = None
        self.assertFalse(await found.wifi.publisher.publish("topic", "payload"), "nor without a broker")

    async def test_a_broker_that_no_longer_answers_does_not_hold_the_stop(self) -> None:
        class Silent(Broker):
            leaving = False

            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                if self.leaving:
                    await asyncio.sleep(3600)
                await super().publish(topic, payload, qos, retain)

        broker = Silent()
        with shortened(GOODBYE=0.02):
            s, stop, run = self.start(broker, FakeCard())
            await until(lambda: in_session(broker), "the session")
            broker.leaving = True
            stop.set()
            await asyncio.wait_for(run, 2)
        self.assertNotIn((f"{BASE}/status", "offline"), broker.published)

    async def forgetting(self, heard_again: bool) -> tuple[Broker, Service, list[str]]:
        """A client forgotten while no broker is connected, then the broker back."""
        class Away(Broker):
            away = False

            async def __aenter__(self) -> Broker:
                if self.away:
                    self.sessions += 1
                    raise aiomqtt.MqttError("refused")
                return await super().__aenter__()

        broker, clock = Away(), [1_767_000_000.0]
        found, stop, run = start(self, broker, FakeCard(), self.config, forget_after=3600.0, clock=lambda: clock[0], elapsed=lambda: clock[0])
        topics = []
        try:
            with self.assertLogs("hnc_agent", "WARNING"):
                await until(lambda: in_session(broker), "the session")
                topics = found.wifi.state.require_contract().client_removal(CLIENT)
                broker.send(f"{BASE}/bssids/1/set", "02005e000001")
                capture = FakeCapture.last
                assert capture is not None
                await until(lambda: capture.declared == frozenset({AP_5}), "the declared BSSID")
                capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"))
                capture.deliver(*[ClientFrame(CLIENT, AP_5, 5240, -55)] * 2)
                await until(lambda: broker.last(topics[1]) == "home", "the client")
                # The broker goes away, and the client is silent for longer than it is remembered.
                broker.away = True
                broker.drop()
                await until(lambda: found.link.client is None, "the lost session")
                clock[0] += 7200.0
                await until(lambda: CLIENT not in found.wifi.state.tracker.clients, "the client forgotten")
                self.assertIn((Kind.CLIENT, CLIENT), found.wifi.publisher.removals, "its removal waits for a broker")
                self.assertEqual(broker.last(topics[0]) == "", False, "nothing could be sent")
                if heard_again:
                    capture.deliver(*[ClientFrame(CLIENT, AP_5, 5240, -50)] * 2)
                    await until(lambda: CLIENT in found.wifi.state.tracker.clients, "the client heard again")
                broker.away = False
                await until(lambda: found.link.client is broker and not found.wifi.publisher.removals, "the broker back and nothing left to remove")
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

    async def reconnected(self, kept: list[tuple[str, str]]) -> tuple[Broker, Service, list[str], int]:
        """Two clients announced, the session lost, then the broker back with only ``kept`` retained."""
        broker = Broker()
        found, stop, run = self.start(broker, FakeCard())
        try:
            await until(lambda: in_session(broker), "the session")
            topics = found.wifi.state.require_contract().client_removal(CLIENT)
            broker.send(f"{BASE}/bssids/1/set", "02005e000001")
            capture = FakeCapture.last
            assert capture is not None
            await until(lambda: capture.declared == frozenset({AP_5}), "the declared BSSID")
            capture.deliver(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"))
            for mac in (CLIENT, "02:00:5e:10:00:02"):
                capture.deliver(*[ClientFrame(mac, AP_5, 5240, -55)] * 2)
            await until(lambda: len(found.wifi.publisher.received) == 2, "both clients")
            already = len(broker.published)
            broker.drop()
            for topic, payload in kept:
                broker.send(topic, payload)
            await until(lambda: broker.sessions == 2 and any(item == (f"{BASE}/status", "online") for item in broker.published[already:]), "the session back")
            capture.deliver(*[ClientFrame(CLIENT, AP_5, 5240, -50)] * 2)
            await until(lambda: broker.last(topics[1]) == "home" and CLIENT in found.wifi.publisher.received, "the client heard again")
        finally:
            stop.set()
            await run
        return broker, found, topics, already

    async def test_a_client_removed_while_no_session_held_is_not_announced_from_memory(self) -> None:
        # Its messages were cleared from the broker meanwhile, and the command to forget it was lost.
        with self.assertLogs("hnc_agent", "INFO") as logs:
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
        self.assertEqual(len(found.wifi.publisher.received), 2)

    def offline_service(self, broker: Broker) -> Running:
        """A service with its contract and a broker, whose loops do not run: the test asks for each change."""
        return at_rest(broker)[0]

    async def test_a_client_heard_again_while_its_removal_is_published_keeps_its_announcement(self) -> None:
        # The clock asks for a removal, whose first message is still on its way when the capture
        # hears the client again and asks for its announcement.
        started, released = asyncio.Event(), asyncio.Event()

        class Slow(Broker):
            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                if payload == "" and not released.is_set():
                    started.set()
                    await released.wait()
                await super().publish(topic, payload, qos, retain)

        broker = Slow()
        found = self.offline_service(broker)
        topics = found.wifi.state.require_contract().client_removal(CLIENT)
        removal = Change(Kind.CLIENT, CLIENT, Action.REMOVE)
        announce = Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE)
        removing = asyncio.create_task(found.wifi.publisher.change(removal))
        await asyncio.wait_for(started.wait(), 2)
        now = time.time()
        found.wifi.state.tracker.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": now - 1}, now, home=True)
        announcing = asyncio.create_task(found.wifi.publisher.change(announce))
        await asyncio.sleep(0.02)
        self.assertEqual(broker.published, [], "the announcement waits for the removal to end")
        released.set()
        await asyncio.wait_for(asyncio.gather(removing, announcing), 2)
        self.assertEqual(found.wifi.publisher.removals, {}, "nothing is left to remove, and the removal did not fail on its own entry")
        self.assertNotEqual(broker.last(topics[0]), "", "the entity announced last stands")
        self.assertEqual(broker.last(topics[1]), "home")
        order = [payload == "" for topic, payload in broker.published if topic == topics[0]]
        self.assertEqual(order, [True, False], "the removal whole, then the announcement")

    async def test_a_removal_that_waited_behind_the_return_of_its_client_withdraws_nothing(self) -> None:
        broker = Broker()
        found = self.offline_service(broker)
        topics = found.wifi.state.require_contract().client_removal(CLIENT)
        now = time.time()
        # Forgotten, then heard again before the removal had its turn: the tracker holds the client.
        found.wifi.publisher.removals[Kind.CLIENT, CLIENT] = None
        found.wifi.state.tracker.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": now - 1}, now, home=True)
        await found.wifi.publisher.change(Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE))
        await found.wifi.publisher.change(Change(Kind.CLIENT, CLIENT, Action.REMOVE))
        self.assertNotIn((topics[0], ""), broker.published, "a client heard again is never withdrawn")
        self.assertEqual((broker.last(topics[1]), found.wifi.publisher.removals), ("home", {}))

    async def test_the_channel_plan_starts_as_soon_as_the_slots_are_taken_back(self) -> None:
        # The broker kept a slot, which it hands back once the channel plan has already started with
        # nothing declared. Nothing writes the slot again, since Home Assistant finds it as it wants it.
        broker, card = Broker(), FakeCard()
        with shortened(KEPT_QUIET=0.3), shortened(KEPT_LONGEST=0.6):
            _s, stop, run = self.start(broker, card)
            try:
                await asyncio.sleep(0.05)
                self.assertEqual(card.tuned, [], "nothing is declared yet: the plan waits")
                broker.send(f"{BASE}/bssids/1", "02005e000001")
                await until(lambda: in_session(broker), "the session")
                await until(lambda: 5240 in card.tuned, "the first hop, without waiting out the idle delay")
            finally:
                stop.set()
                await run

    async def test_a_removal_the_broker_loses_stays_to_send(self) -> None:
        class Lossy(Broker):
            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                if payload == "":
                    raise aiomqtt.MqttError("lost")
                await super().publish(topic, payload, qos, retain)

        found, _ = at_rest(Lossy())
        removal = Change(Kind.CLIENT, CLIENT, Action.REMOVE)
        with self.assertLogs("hnc_agent", "DEBUG"):
            await found.wifi.publisher.change(removal)
        self.assertEqual(list(found.wifi.publisher.removals), [(Kind.CLIENT, CLIENT)])
        found.link.client = Broker()  # type: ignore[assignment]
        await found.wifi.publisher.change(removal)
        self.assertEqual(found.wifi.publisher.removals, {})


class Client(unittest.TestCase):
    def service(self, **settings: str) -> Running:
        return at_rest(None, **settings)[0]

    def test_the_client_names_the_listener_and_leaves_its_last_will(self) -> None:
        with mock.patch.object(aiomqtt, "Client") as client, mock.patch.object(aiomqtt, "Will") as will:
            self.service().link.open()
        self.assertEqual(client.call_args.args, ("broker.test", 1883))
        self.assertEqual(client.call_args.kwargs["identifier"], f"hnc_listener_{LISTENER}")
        self.assertIsNone(client.call_args.kwargs["tls_context"])
        self.assertEqual(will.call_args.args, (f"{BASE}/status", "offline"))
        self.assertEqual(will.call_args.kwargs, {"qos": 1, "retain": True})

    def test_tls_is_checked_against_the_system_authorities(self) -> None:
        with mock.patch.object(aiomqtt, "Client") as client:
            self.service(MQTT_TLS="true").link.open()
        self.assertIsNotNone(client.call_args.kwargs["tls_context"])

    def test_a_service_that_has_not_started_has_no_contract(self) -> None:
        found, _ = at_rest(None)
        found.wifi.state.contract = None
        with self.assertRaises(RuntimeError):
            found.wifi.state.require_contract()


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
            with mock.patch.object(entry.sys, "argv", ["hnc_agent", "health"]), mock.patch.object(health, "check", return_value=answer):
                self.assertEqual(entry.main(), answer)

    def test_the_container_check_loads_nothing_of_the_service(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "health"
            health.write(path, True, round(time.time()))
            program = ("import runpy, sys\nsys.argv = ['hnc_agent', 'health']\n"
                       "try:\n    runpy.run_module('hnc_agent', run_name='__main__')\n"
                       "except SystemExit as end:\n    print(end.code, *sorted(sys.modules))\n")
            done = subprocess.run([sys.executable, "-c", program], capture_output=True, text=True, check=True, timeout=60,
                                  env={**os.environ, "HEALTH_FILE": str(path), "PYTHONPATH": str(Path(entry.__file__).parents[1])})
        code, *loaded = done.stdout.split()
        self.assertEqual(code, "0", "a fresh healthy report")
        self.assertEqual({name for name in loaded if name.startswith("hnc_agent")}, {"hnc_agent", "hnc_agent.core", "hnc_agent.core.health"})
        self.assertFalse({"asyncio", "aiomqtt", "pyroute2", "ssl"} & set(loaded), "it runs twice a minute, for ever")

    def test_the_health_file_is_written_wherever_its_folder_is(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "new" / "health"
            health.write(path, False, 12)
            self.assertEqual(json.loads(path.read_text(encoding="ascii")), {"healthy": False, "at": 12})

    def test_a_refused_configuration_ends_the_service_with_its_code(self) -> None:
        async def serve(environment: dict[str, str]) -> int:
            with mock.patch.dict(os.environ, environment, clear=True), contextlib.ExitStack() as stack:
                loop = asyncio.get_running_loop()
                stack.enter_context(mock.patch.object(loop, "add_signal_handler"))
                run = mock.AsyncMock()
                stack.enter_context(mock.patch.object(commands.Service, "run", run))
                stack.enter_context(mock.patch.object(commands.Service, "__init__", lambda self, config: None))
                return await commands._serve()

        valid = {"WIFI_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}
        with self.assertLogs("hnc_agent", "ERROR"):
            self.assertEqual(asyncio.run(serve({})), 2)
        self.assertEqual(asyncio.run(serve(valid)), 0)
        with mock.patch.object(entry.sys, "argv", ["hnc_agent"]), mock.patch.object(commands.logging, "basicConfig") as logging_setup, \
                mock.patch.dict(os.environ, {"LOG_LEVEL": "verbose"}), mock.patch.object(commands.asyncio, "run", return_value=0) as run:
            run.side_effect = lambda coroutine: (coroutine.close(), 0)[1]
            self.assertEqual(entry.main(), 0)
        self.addCleanup(logging.getLogger(logs.ROOT).setLevel, logging.NOTSET)
        self.assertEqual(logs.current_level(), "INFO", "an unknown level falls back to INFO")
        self.assertEqual(logging_setup.call_args.kwargs["level"], logging.WARNING, "the libraries stay at WARNING")


if __name__ == "__main__":
    unittest.main()
