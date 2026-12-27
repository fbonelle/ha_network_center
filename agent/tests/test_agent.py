"""The agent whole: who it says it is, what it is asked, and a Wi-Fi card that cannot listen."""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import ssl
import time
import unittest
from collections.abc import AsyncIterator
from dataclasses import replace
from ipaddress import IPv4Interface
from typing import Any
from unittest import mock

import aiohttp
import aiomqtt
from harness import AGENT, AGENT_BASE, BASE, DIRECT_KEY, HOST, WRITTEN_KEY, Broker, FakeCapture, FakeCard, KeepingBroker, connect, in_session, quicken, until
from hnc_agent import __version__
from hnc_agent.core import host as host_module
from hnc_agent.core import logs
from hnc_agent.core.config import load
from hnc_agent.core.host import Host, Neighbour
from hnc_agent.functions import arrivals, presence, sweep
from hnc_agent.functions.arrivals import Arrivals
from hnc_agent.functions.bonjour import Bonjour
from hnc_agent.functions.upnp import Upnp
from hnc_agent.service import Service
from hnc_agent.wifi import check, listener
from hnc_agent.wifi.capture import CaptureError
from hnc_agent.wifi.function import WifiFunction
from hnc_agent.wifi.radio import RadioError

WIFI = json.dumps({"functions": ["wifi"]})


class Bench(unittest.IsolatedAsyncioTestCase):
    """An agent started for each test, its own broker and the one of its listener."""

    def setUp(self) -> None:
        quicken(self)
        self.own, self.listening = KeepingBroker(), Broker()
        connect(self, self.listening, self.own)

    async def start(self, card: Any = None, *, listening: bool = False, **given: str) -> Service:
        """Run an agent until the end of the test; ``listening`` is one that was asked to listen before it restarted."""
        if listening:
            self.own.kept[f"{AGENT_BASE}/config"] = WIFI
        config = load({"MQTT_HOST": "broker.test", "HEALTH_FILE": "/nonexistent/health", **given})
        found, stop = Service(config, card=card), asyncio.Event()
        run = asyncio.create_task(found.run(stop))

        async def end() -> None:
            stop.set()
            await run

        self.addAsyncCleanup(end)
        await until(lambda: self.own.last(f"{AGENT_BASE}/status") == "online", "the session of the agent")
        return found

    def info(self) -> dict[str, Any]:
        """What the agent last said of itself."""
        return json.loads(self.own.last(f"{AGENT_BASE}/info") or "{}")

    def wifi(self) -> dict[str, Any]:
        """Where listening to the Wi-Fi stands."""
        return self.info().get("functions", {}).get("wifi", {})

    async def becomes(self, state: str, reason: str | None = None) -> None:
        await until(lambda: (self.wifi().get("state"), self.wifi().get("reason")) == (state, reason), f"{state} {reason}")


class Itself(Bench):
    async def test_an_agent_without_a_card_says_who_it_is_and_does_nothing(self) -> None:
        with self.assertLogs("hnc_agent", "INFO") as logs:
            await self.start(AGENT_NAME="Garage")
            await self.becomes("unavailable", "no_card")
        info = self.info()
        self.assertEqual((info["contract"], info["version"], info["name"], info["encrypted"]), (1, __version__, "Garage", False))
        self.assertEqual(info["networks"], [{"interface": "eth0", "mac": "02:00:5e:00:aa:01", "network": "192.168.1.0/24", "address": "192.168.1.5",
                                             "router": "192.168.1.1", "router_mac": "02:00:5e:00:bb:01"}])
        self.assertEqual(json.loads(self.own.kept[f"{AGENT_BASE}/config"]), {"functions": [], "followed": []})
        self.assertEqual(self.listening.sessions, 0, "no listener, no session of one")
        said = " ".join(logs.output)
        self.assertFalse([word for word in ("192.168", "02:00:5e", "Garage", AGENT, "broker.test") if word in said], "the log names nothing")
        self.assertFalse([line for line in logs.output if "no_card" in line and "WARNING" in line], "a card is optional")

    async def test_its_name_is_the_one_of_its_host_when_none_is_given(self) -> None:
        with mock.patch("socket.gethostname", return_value="demo-host"):
            await self.start()
        self.assertEqual(self.info()["name"], "demo-host")

    async def test_the_identifier_given_wins(self) -> None:
        connect(self, self.listening, self.own)
        config = load({"MQTT_HOST": "broker.test", "AGENT_ID": "02005e00cc01", "HEALTH_FILE": "/nonexistent/health"})
        found = Service(config)
        topics = await found.agent.introduce()
        self.assertEqual(topics and topics.base, "ha_network_center/agent/02005e00cc01")

    async def test_a_host_without_a_network_is_waited_for(self) -> None:
        answers = [Host(None, None, (), frozenset())] * 3
        with mock.patch.object(host_module, "_read", lambda: answers.pop() if answers else HOST), \
                mock.patch("hnc_agent.service.NETWORK_EVERY", 0.01), self.assertLogs("hnc_agent", "WARNING") as logs:
            await self.start()
        self.assertEqual(len([line for line in logs.output if "no network interface" in line]), 1, "told once")

    async def test_a_network_that_changes_is_told(self) -> None:
        with mock.patch("hnc_agent.agent.HOST_EVERY", 0.01):
            await self.start()
            with mock.patch.object(host_module, "_read", lambda: Host("eth0", HOST.uplink_mac, (), frozenset({"eth0"}))):
                await until(lambda: self.info()["networks"] == [], "the network that left")

    async def test_what_works_on_the_networks_of_the_host_follows_them(self) -> None:
        """An address that changes: every function of the network starts again on the new one, and the Wi-Fi listening goes on."""
        started: dict[str, list[tuple[str, ...]]] = {"mdns": [], "upnp": [], "dhcp": [], "ping": [], "wifi": []}
        silent = replace(HOST, networks=tuple(replace(network, router_mac=None) for network in HOST.networks))
        moved = replace(HOST, networks=tuple(replace(network, address=IPv4Interface("192.168.9.5/24")) for network in HOST.networks))

        def work(key: str) -> Any:
            async def run(function: Any, working: Any) -> None:
                started[key].append(tuple(str(network.address) for network in getattr(function, "_host", HOST).networks))
                working()
                await asyncio.Event().wait()
            return run

        async def allowed(_function: Any) -> None:
            return None

        with mock.patch("hnc_agent.agent.HOST_EVERY", 0.01), mock.patch.object(Bonjour, "run", work("mdns")), mock.patch.object(Upnp, "run", work("upnp")), \
                mock.patch.object(Arrivals, "run", work("dhcp")), mock.patch.object(arrivals, "holds", lambda _right: True), \
                mock.patch.object(presence.Presence, "run", work("ping")), mock.patch.object(presence, "_may_ping", lambda: True), \
                mock.patch.object(WifiFunction, "run", work("wifi")), mock.patch.object(WifiFunction, "check", allowed):
            self.own.kept[f"{AGENT_BASE}/config"] = json.dumps({"functions": list(started), "followed": []})
            with mock.patch.object(host_module, "_read", lambda: silent):
                await self.start()
                await until(lambda: all(started.values()), "every function at work")
            await until(lambda: self.info()["networks"][0].get("router_mac"), "a router heard at last")
            await asyncio.sleep(0.05)
            self.assertEqual({key: len(times) for key, times in started.items()}, dict.fromkeys(started, 1), "nothing starts again for it")
            with mock.patch.object(host_module, "_read", lambda: moved):
                await until(lambda: all(started[key][-1] == ("192.168.9.5/24",) for key in ("mdns", "upnp", "dhcp")), "the new address")
                await asyncio.sleep(0.05)
        self.assertEqual({key: len(times) for key, times in started.items()}, {"mdns": 2, "upnp": 2, "dhcp": 2, "ping": 2, "wifi": 1})

    async def test_nothing_is_said_twice(self) -> None:
        with mock.patch("hnc_agent.agent.HOST_EVERY", 0.005):
            found = await self.start()
            await self.becomes("unavailable", "no_card")
            self.assertAlmostEqual(self.info()["clock"], time.time(), delta=5)
            said = len(self.own.published)
            # The time that passes goes with what is new, and is no news by itself.
            found.agent._clock = lambda: time.time() + 60
            found.agent._changed.set()
            await asyncio.sleep(0.1)
        self.assertEqual(len(self.own.published), said)


class Asked(Bench):
    async def test_listening_starts_and_stops_as_asked(self) -> None:
        card = FakeCard()
        await self.start(card, WIFI_INTERFACE="wl0")
        await self.becomes("off")
        self.assertEqual((card.monitor, self.listening.sessions), ([], 0), "nothing is done with the card before it is asked")
        self.own.send(f"{AGENT_BASE}/config/set", WIFI)
        await self.becomes("on")
        await until(lambda: in_session(self.listening), "the session of the listener")
        self.assertEqual((self.wifi()["interface"], self.wifi()["listener"]), ("wl0", "02005e00ff01"))
        self.assertEqual(json.loads(self.own.kept[f"{AGENT_BASE}/config"])["functions"], ["wifi"], "what is applied is said")
        self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": []}))
        await self.becomes("off")
        self.assertEqual(card.monitor, ["enter", "leave"], "the card is given back")
        self.assertEqual(self.listening.published[-1], ("ha_network_center/listener/02005e00ff01/status", "offline"))
        self.own.send(f"{AGENT_BASE}/config/set", WIFI)
        await self.becomes("on")
        await until(lambda: self.listening.sessions == 2, "the listener again")

    async def test_an_agent_that_restarts_goes_on_without_being_asked_again(self) -> None:
        self.own.kept[f"{AGENT_BASE}/config"] = WIFI
        await self.start(FakeCard(), WIFI_INTERFACE="wl0")
        await self.becomes("on")

    async def test_an_order_that_does_not_follow_its_form_changes_nothing(self) -> None:
        await self.start(FakeCard(), WIFI_INTERFACE="wl0")
        self.own.send(f"{AGENT_BASE}/config/set", WIFI)
        await self.becomes("on")
        with self.assertLogs("hnc_agent", "WARNING") as logs:
            for payload in ("", "[]", "{", '{"functions": "wifi"}', '{"functions": [1]}', '{"functions": ["Wi Fi"]}', '{"followed": ["8.8.8"]}',
                            '{"followed": [1]}', json.dumps({"followed": ["192.168.1.9"] * 65}), "[" * 100_000, '{"functions": ' + " " * 20_000 + "[]}"):
                self.own.send(f"{AGENT_BASE}/config/set", payload)
            await until(lambda: len(logs.output) == 11, "every refusal")
        self.assertEqual(self.wifi()["state"], "on", "what holds stays")
        self.assertNotIn("8.8.8", " ".join(logs.output), "a refused order is never quoted")

    async def test_a_function_of_a_later_version_is_left_out(self) -> None:
        await self.start(FakeCard(), WIFI_INTERFACE="wl0")
        self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": ["wifi", "telepathy"]}))
        await self.becomes("on")
        self.assertEqual(json.loads(self.own.kept[f"{AGENT_BASE}/config"])["functions"], ["wifi"])

    async def test_an_order_to_forget_is_read_or_refused_whole(self) -> None:
        await self.start()
        with self.assertLogs("hnc_agent", "WARNING") as logs:
            for payload in ("", "{}", "[]", '["02:00:5E:10:00:01"]', '["02:00:5e:10:00:01", 4]'):
                self.own.send(f"{AGENT_BASE}/forget/set", payload)
            await until(lambda: len(logs.output) == 5, "every refusal")
        with self.assertLogs("hnc_agent", "INFO") as logs:
            self.own.send(f"{AGENT_BASE}/forget/set", '["02:00:5e:10:00:01"]')
            await until(lambda: any("count=1" in line for line in logs.output), "the order")
        self.assertNotIn("02:00:5e", " ".join(logs.output))


class UnfitCard(Bench):
    """A card that cannot listen stops the listener alone, says why, and is looked at again."""

    async def refused(self, card: FakeCard, reason: str) -> None:
        await self.start(card, WIFI_INTERFACE="wl0", listening=True)
        await self.becomes("unavailable", reason)
        self.assertEqual((card.monitor, self.listening.sessions), ([], 0), "the card is left as it was")

    async def test_each_thing_that_is_missing_has_its_word(self) -> None:
        class Odd(FakeCard):
            def __init__(self, **answers: object) -> None:
                super().__init__()
                for name, answer in answers.items():
                    setattr(self, name, mock.AsyncMock(return_value=answer) if name == "knows_monitor" else lambda answer=answer: answer)

        cases = ((Odd(exists=False), "missing"), (Odd(is_wifi=False), "not_wifi"), (Odd(blocked="hard"), "blocked_hard"),
                 (Odd(blocked="soft"), "blocked_soft"), (Odd(knows_monitor=False), "no_monitor"))
        for card, reason in cases:
            with self.subTest(reason=reason), self.assertRaises(check.Unavailable) as caught:
                await check.check_card(card, HOST)  # type: ignore[arg-type]
            self.assertEqual(caught.exception.reason, reason)
        await check.check_card(Odd(knows_monitor=None), HOST)  # type: ignore[arg-type]

    async def test_the_card_that_carries_the_network_is_refused(self) -> None:
        card = FakeCard()
        for found in (Host("wl0", "02:00:5e:00:ff:01", (), frozenset()), Host("eth0", None, (), frozenset({"eth0", "wl0"}))):
            with self.assertRaises(check.Unavailable) as caught:
                await check.check_card(card, found)  # type: ignore[arg-type]
            self.assertEqual(caught.exception.reason, "in_use", "listening would cut the agent off")

    async def test_the_rights_docker_does_not_give_are_named(self) -> None:
        with mock.patch.object(check, "holds", lambda wanted: False):
            await self.refused(FakeCard(), "no_rights")

    async def test_a_card_that_refuses_monitor_mode_leaves_the_agent_at_work(self) -> None:
        class Refusing(FakeCard):
            async def enter_monitor(self) -> None:
                raise RadioError("monitor mode: iw failed with status 237")

        with self.assertLogs("hnc_agent", "WARNING") as logs:
            found = await self.start(Refusing(), WIFI_INTERFACE="wl0", listening=True)
            await self.becomes("unavailable", "refused")
        self.assertIn("refused", " ".join(logs.output))
        self.assertTrue(found.agent.runners["wifi"].healthy, "a card that does not fit makes nobody unwell")

    async def test_a_capture_docker_does_not_allow_is_a_missing_right(self) -> None:
        class Closed(FakeCapture):
            def open(self, declared: frozenset[str]) -> None:
                raise CaptureError("the capture socket could not be opened (PermissionError)")

        card = FakeCard()
        with mock.patch.object(listener, "Capture", Closed):
            await self.start(card, WIFI_INTERFACE="wl0", listening=True)
            await self.becomes("unavailable", "no_rights")
        self.assertEqual(card.monitor[:2], ["enter", "leave"], "the card is given back")

    async def test_a_card_that_fits_at_last_listens_without_a_restart(self) -> None:
        card = FakeCard()
        with mock.patch.object(card, "exists", return_value=False):
            await self.start(card, WIFI_INTERFACE="wl0", listening=True)
            await self.becomes("unavailable", "missing")
        await self.becomes("on")

    async def test_it_is_looked_at_less_and_less_often_and_at_once_when_asked(self) -> None:
        card, looked = FakeCard(), []

        def missing() -> bool:
            looked.append(asyncio.get_running_loop().time())
            return False

        with mock.patch.object(card, "exists", side_effect=missing), mock.patch("hnc_agent.core.function.AGAIN_FIRST", 0.05), \
                mock.patch("hnc_agent.core.function.AGAIN_LONGEST", 3600.0):
            await self.start(card, WIFI_INTERFACE="wl0", listening=True)
            await until(lambda: len(looked) == 4, "three more looks")
            waits = [after - before for before, after in zip(looked, looked[1:], strict=False)]
            self.assertTrue(waits[0] < waits[1] < waits[2], waits)
            self.own.send(f"{AGENT_BASE}/check/set", "wifi")
            asked = asyncio.get_running_loop().time()
            await until(lambda: len(looked) == 5, "the look that was asked")
            self.assertLess(looked[4] - asked, 0.05)
        with self.assertLogs("hnc_agent", "WARNING"):
            self.own.send(f"{AGENT_BASE}/check/set", "telepathy")
            await asyncio.sleep(0.02)

    async def test_a_function_that_fails_unforeseen_is_tried_again_and_its_error_named_by_type(self) -> None:
        card = FakeCard()
        with mock.patch.object(card, "blocked", side_effect=ValueError("02:00:5e:00:ff:01")), self.assertLogs("hnc_agent", "ERROR") as logs:
            await self.start(card, WIFI_INTERFACE="wl0", listening=True)
            await self.becomes("unavailable", "failed")
        self.assertIn("ValueError", logs.output[0])
        self.assertNotIn("02:00:5e", " ".join(logs.output))
        await self.becomes("on")


class Found(Bench):
    """What a function finds leaves with the agent, and nothing of it stays once it is off."""

    def setUp(self) -> None:
        super().setUp()

        async def resolve(targets: list[str]) -> int:
            return len(targets)

        for patch in (mock.patch.object(sweep, "resolve_addresses", resolve), mock.patch.object(sweep, "CONFIRMED_AFTER", 0.0),
                      mock.patch.object(host_module, "_read_neighbours", lambda: [Neighbour("02:00:5e:00:00:10", "192.168.1.10", 0.0)])):
            patch.start()
            self.addCleanup(patch.stop)

    async def test_what_is_found_is_kept_by_the_broker_until_the_function_is_off(self) -> None:
        await self.start()
        self.assertEqual(set(self.info()["functions"]), {"sweep", "dhcp", "mdns", "upnp", "names", "ping", "wifi"})
        topic = f"{AGENT_BASE}/found/sweep"
        self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": ["sweep"]}))
        await until(lambda: "192.168.1.10" in self.own.kept.get(topic, ""), "the device found")
        found = json.loads(self.own.kept[topic])["devices"]
        self.assertEqual([(item["ip"], item["mac"]) for item in found], [("192.168.1.10", "02:00:5e:00:00:10")])
        self.assertEqual({key: value["state"] for key, value in self.info()["functions"].items() if value["state"] == "on"}, {"sweep": "on"})
        self.assertEqual([name for name in self.own.kept if "/found/" in name], [topic], "the others find nothing")
        self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": []}))
        await until(lambda: topic not in self.own.kept, "nothing left on the broker")
        self.assertEqual(self.info()["functions"]["sweep"]["state"], "off")

    async def test_what_is_set_applies_at_once_and_is_taken_back_after_a_restart(self) -> None:
        found = await self.start(FakeCard(), listening=True, WIFI_INTERFACE="wlan0", LOG_LEVEL="WARNING")
        await self.becomes("on")
        own = {"log_level": "WARNING", "sweep_every": 300, "ping_every": 60, "ask_every": 86_400, "wifi_dwell_ms": 1_000, "wifi_away_after": 900}
        self.assertEqual(self.info()["settings"], own, "the values of its own")
        self.addCleanup(logs.set_level, logs.current_level())
        asked = {"log_level": "DEBUG", "sweep_every": 900, "ping_every": 30, "ask_every": 3_600, "wifi_dwell_ms": 250, "wifi_away_after": 600}
        self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": ["wifi", "sweep"], "followed": [], "settings": asked}))
        await until(lambda: json.loads(self.own.kept[f"{AGENT_BASE}/config"]).get("settings") == asked, "what it applies")
        listening = found.wifi_function.listener
        assert listening is not None
        self.assertEqual((logs.current_level(), listening.state.config.dwell, listening.state.tracker.away_after), ("DEBUG", 0.25, 600.0))
        await until(lambda: self.info()["functions"]["sweep"].get("every") == 900, "the rhythm of the sweep")
        self.assertEqual({key: self.info()["functions"][key]["every"] for key in ("ping", "mdns", "upnp", "names")},
                         {"ping": 30, "mdns": 3_600, "upnp": 3_600, "names": 3_600})
        self.assertEqual(self.info()["settings"], own, "they stay its own")
        # The level its listener says in Home Assistant follows.
        await until(lambda: self.listening.last(f"{BASE}/log_level") == "DEBUG", "the level of the listener")
        # A level chosen there meanwhile is left alone by what changes something else.
        self.listening.send(f"{BASE}/log_level/set", "ERROR")
        await until(lambda: logs.current_level() == "ERROR", "the level chosen in Home Assistant")
        self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": ["wifi"], "followed": [], "settings": asked}))
        await until(lambda: json.loads(self.own.kept[f"{AGENT_BASE}/config"])["functions"] == ["wifi"], "the next order")
        self.assertEqual(logs.current_level(), "ERROR")

    async def test_a_setting_no_longer_asked_goes_back_to_its_own(self) -> None:
        self.own.kept[f"{AGENT_BASE}/config"] = json.dumps({"functions": [], "followed": [], "settings": {"sweep_every": 60, "log_level": "ERROR"}})
        self.addCleanup(logs.set_level, logs.current_level())
        await self.start()
        await until(lambda: self.info().get("functions", {}).get("sweep", {}).get("every") == 60, "taken back from the last run")
        self.assertEqual(logs.current_level(), "ERROR")
        for refused in ({"sweep_every": 1}, {"log_level": "LOUD"}, []):
            self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": ["dhcp"], "followed": [], "settings": refused}))
        self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": [], "followed": []}))
        await until(lambda: self.info()["functions"]["sweep"]["every"] == 300, "its own rhythm")
        self.assertEqual(json.loads(self.own.kept[f"{AGENT_BASE}/config"]), {"functions": [], "followed": []})
        self.assertEqual((logs.current_level(), self.info()["functions"]["dhcp"]["state"]), ("INFO", "off"), "a refused order changes nothing")

    async def test_a_device_removed_from_network_center_leaves_every_function(self) -> None:
        found = await self.start()
        self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": ["sweep"]}))
        topic = f"{AGENT_BASE}/found/sweep"
        await until(lambda: "192.168.1.10" in self.own.kept.get(topic, ""), "the device found")
        self.own.send(f"{AGENT_BASE}/forget/set", json.dumps(["02:00:5e:00:00:10"]))
        await until(lambda: json.loads(self.own.kept[topic]) == {"devices": []}, "the device erased")
        self.assertTrue(found.agent.runners["sweep"].on, "the function goes on")

    async def test_a_host_carried_to_another_home_leaves_there_what_it_found(self) -> None:
        """Two homes of the same addresses: what was found in one is taken back before the router of the other is told."""
        topic, elsewhere = f"{AGENT_BASE}/found/sweep", "02:00:5e:00:00:20"
        other = replace(HOST, networks=tuple(replace(network, router_mac="02:00:5e:00:bb:09") for network in HOST.networks))
        await self.start()
        self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": ["sweep"]}))
        await until(lambda: "192.168.1.10" in self.own.kept.get(topic, ""), "the device found")
        self.own.published.clear()
        with mock.patch("hnc_agent.agent.HOST_EVERY", 0.01), mock.patch.object(host_module, "_read", lambda: other), \
                mock.patch.object(host_module, "_read_neighbours", lambda: [Neighbour(elsewhere, "192.168.1.10", 0.0)]):
            # The next look at the host is a quarter of a minute away: a sweep reads it as well.
            self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": []}))
            self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": ["sweep"]}))
            await until(lambda: elsewhere in self.own.kept.get(topic, ""), "the device of the other home")
        self.assertEqual([item["mac"] for item in json.loads(self.own.kept[topic])["devices"]], [elsewhere])
        said = [(name.rpartition("/")[2], payload) for name, payload in self.own.published if name in (topic, f"{AGENT_BASE}/info")]
        told = next(index for index, (what, payload) in enumerate(said) if what == "info" and "02:00:5e:00:bb:09" in payload)
        self.assertIn(("sweep", ""), said[:told], "taken back first")
        self.assertFalse(any(elsewhere in payload for _what, payload in said[:told]), "nothing of the new one is told as standing on the former")

    async def test_the_addresses_to_follow_reach_the_ping(self) -> None:
        with mock.patch.object(presence, "_may_ping", lambda: True), mock.patch.object(presence.ping3, "ping", return_value=1.0) as asked:
            await self.start()
            self.own.send(f"{AGENT_BASE}/config/set", json.dumps({"functions": ["ping"], "followed": ["192.168.1.10", "8.8.8.8"]}))
            await until(lambda: '"alive":true' in self.own.kept.get(f"{AGENT_BASE}/found/ping", ""), "the answer")
        self.assertEqual({call.args[0] for call in asked.call_args_list}, {"192.168.1.10"})

    @contextlib.asynccontextmanager
    async def called(self, card: Any = None, *, kept: dict[str, str], **given: str) -> AsyncIterator[tuple[Service, aiohttp.ClientWebSocketResponse, dict[str, str]]]:
        """An agent that runs with a key, the session of Network Center with it, and what it said last on each topic."""
        with socket.create_server(("127.0.0.1", 0)) as free:
            port = free.getsockname()[1]
        config = load({"AGENT_KEY": WRITTEN_KEY, "AGENT_PORT": str(port), "HEALTH_FILE": "/nonexistent/health", **given})
        found, stop = Service(config, card=card), asyncio.Event()
        run = asyncio.create_task(found.run(stop))
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.set_psk_client_callback(lambda _hint: ("network-center", DIRECT_KEY))
        said: dict[str, str] = {}

        async def listen(opened: aiohttp.ClientWebSocketResponse) -> None:
            async for message in opened:
                topic, _, payload = message.data.partition("\n")
                said[topic] = payload

        try:
            async with aiohttp.ClientSession() as client:
                await until(lambda: found.link.reachable(0), "the port")
                async with client.ws_connect(f"wss://127.0.0.1:{port}/", ssl=context) as opened:
                    await opened.send_str("kept\n" + json.dumps(kept))
                    listening = asyncio.create_task(listen(opened))
                    yield found, opened, said
                await listening
        finally:
            stop.set()
            await run

    async def test_it_takes_its_orders_and_says_what_it_finds_over_a_direct_connection(self) -> None:
        kept = {f"{AGENT_BASE}/config": json.dumps({"functions": ["sweep"]})}
        async with self.called(kept=kept) as (found, opened, said):
            # What it was asked before it restarted goes on: the sweep finds its devices again.
            await until(lambda: "192.168.1.10" in said.get(f"{AGENT_BASE}/found/sweep", ""), "the device found")
            info = json.loads(said[f"{AGENT_BASE}/info"])
            self.assertEqual((info["encrypted"], said[f"{AGENT_BASE}/status"]), (True, "online"))
            await opened.send_str(f"{AGENT_BASE}/config/set\n" + json.dumps({"functions": []}))
            await until(lambda: said[f"{AGENT_BASE}/found/sweep"] == "", "nothing left of what is off")
        with self.assertLogs("hnc_agent", "INFO") as logs:
            self.assertEqual(await found.withdraw(), 0)
        self.assertIn("nothing on a broker", logs.output[0])

    async def test_its_wifi_listener_speaks_through_the_same_connection(self) -> None:
        listener = "ha_network_center/listener/02005e00ff01"
        kept = {f"{AGENT_BASE}/config": WIFI, f"{listener}/bssids/1": "02005e000001",
                f"{listener}/client/02005e000011/state": "not_home",
                f"{listener}/client/02005e000011/attributes": json.dumps({"mac": "02:00:5e:00:00:11", "bssid": "02:00:5e:00:00:01", "band": "5",
                                                                         "frequency": 5180, "last_seen_ts": round(time.time()) - 60})}
        async with self.called(FakeCard(), kept=kept, WIFI_INTERFACE="wl0") as (_found, opened, said):
            await until(lambda: said.get(f"{listener}/status") == "online", "the listener")
            self.assertEqual((said[f"{listener}/bssids/1"], said[f"{listener}/client/02005e000011/state"]), ("02005e000001", "not_home"),
                             "it takes back its lists and the clients it knew")
            await opened.send_str(f"{listener}/bssids/2/set\n02005e000002")
            await until(lambda: said.get(f"{listener}/bssids/2") == "02005e000002", "the list applied")
            await opened.send_str(f"{AGENT_BASE}/config/set\n" + json.dumps({"functions": []}))
            await until(lambda: said[f"{listener}/status"] == "offline", "the listener turned off")
            self.assertEqual(said[f"{AGENT_BASE}/status"], "online", "while the agent goes on")


class Lost(Bench):
    async def test_a_message_the_broker_lost_is_said_again(self) -> None:
        class Lossy(KeepingBroker):
            losing = False

            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                if self.losing:
                    raise aiomqtt.MqttError("lost")
                await super().publish(topic, payload, qos, retain)

        self.own = lossy = Lossy()
        connect(self, self.listening, lossy)
        await self.start(FakeCard(), WIFI_INTERFACE="wl0")
        await self.becomes("off")
        lossy.losing = True
        lossy.send(f"{AGENT_BASE}/config/set", WIFI)
        await until(lambda: in_session(self.listening), "the listener")
        lossy.losing = False
        lossy.drop()
        await self.becomes("on")

    async def test_a_message_a_slow_broker_did_not_take_is_said_again_in_the_session_that_stays_open(self) -> None:
        """The agent waited for the next change to say it again: with nothing else to tell, Network Center never knew."""
        class Slow(KeepingBroker):
            slow = False
            refused = 0

            async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
                if self.slow and topic == f"{AGENT_BASE}/info":
                    self.refused += 1
                    raise aiomqtt.MqttError("Operation timed out")
                await super().publish(topic, payload, qos, retain)

        self.own = slow = Slow()
        connect(self, self.listening, slow)
        await self.start(FakeCard(), WIFI_INTERFACE="wl0")
        await self.becomes("off")
        sessions = slow.sessions
        slow.slow = True
        slow.send(f"{AGENT_BASE}/config/set", WIFI)
        await until(lambda: in_session(self.listening), "the listener")
        await until(lambda: slow.refused >= 2, "the message said again while the broker is slow")
        self.assertEqual(self.wifi().get("state"), "off", "the broker still holds what it was told before")
        slow.slow = False
        await self.becomes("on")
        self.assertEqual(slow.sessions, sessions, "in the same session: nothing had to change for it to be said")
        refused = slow.refused
        await asyncio.sleep(0.05)
        self.assertEqual(slow.refused, refused, "and once it is received, it is not said again")


if __name__ == "__main__":
    unittest.main()
