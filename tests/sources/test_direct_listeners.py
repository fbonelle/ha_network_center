"""A Wi-Fi listener reached through its agent reads as the same one on a broker: same messages, no entity."""

from __future__ import annotations

import asyncio
import json
import random
import re
import sys
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from homeassistant.core import State

from custom_components.ha_network_center.inventory import listener_forget
from custom_components.ha_network_center.inventory.listener_forget import withdraw_listener
from custom_components.ha_network_center.sources import listeners
from custom_components.ha_network_center.sources.channel_analysis import read_analysis
from custom_components.ha_network_center.sources.direct_listeners import OBJECTS_LIMIT, DirectListener
from custom_components.ha_network_center.sources.listeners import (
    COMMAND_ROOT,
    ListenerCache,
    ListenerClearing,
    ListenerIndex,
    ListenerSlots,
    client_capabilities,
    declared_bssids,
    direct_listeners,
    heard_clients,
    heard_radios,
    last_heard,
    listener_rows,
    tell_listener,
)

from .test_listeners import LISTENER, PHONE, UP_5, entry, house, registry

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent" / "src"))
from hnc_agent.wifi.airtime import Occupancy  # noqa: E402
from hnc_agent.wifi.contract import Contract, analysis_payload, health_payload, info_payload  # noqa: E402

BASE = f"ha_network_center/listener/{LISTENER}/"
CLIENT, RADIO = PHONE.replace(":", ""), UP_5.replace(":", "")


def messages(state="listening", home="home"):
    """What a listener says when a session opens, by the end of each topic."""
    now = listeners.time.time()
    return {
        "info": info_payload(state, interface="wl0", declared=4, frequencies=[2412, 5240], usable=[2412, 5240], widths=[20, 80], dropped=0),
        "health": health_payload(frames_per_minute=1240, dropped_per_minute=0, clients=1),
        "analysis": analysis_payload("done", dwell=3, expected=120, started=now - 200, finished=now - 60, channels=(Occupancy(2412, 22, 14, None, 55, 3),)),
        "bssids/1": RADIO, "bssids/2": "", "bssids/3": "", "bssids/4": "", "follow": "",
        f"client/{CLIENT}/state": home,
        f"client/{CLIENT}/attributes": json.dumps({"mac": PHONE, "bssid": UP_5, "band": "5", "last_seen_ts": now - 5,
                                                   "capabilities": {"standard": "wifi6", "bands": ["2.4", "5"], "heard_ts": now - 500}}),
        f"radio/{RADIO}/state": "48",
        f"radio/{RADIO}/attributes": json.dumps({"bssid": UP_5, "band": "5", "channel": 48, "channel_width": 80, "standard": "wifi6", "last_beacon_ts": now - 1}),
        f"radio/{RADIO}/measures": json.dumps({"stations": 6, "utilization": 41, "signal": -52}),
        "status": "online",
    }


class DirectCase(TestCase):
    def setUp(self):
        self.connected = True
        self.send = AsyncMock()
        self.listener = DirectListener(LISTENER, lambda: self.connected, self.send)
        self.hass = MagicMock()
        self.hass.states.get.return_value = None
        self.devices = MagicMock(async_get=lambda _: None)
        self.topology = house(CLIENT={"mac_addresses": [PHONE], "assigned_router_id": None})
        self.radios = self.topology.declared_radios.radios

    def say(self, **changed):
        for what, payload in messages(**changed).items():
            self.listener.take(what, payload)

    def index(self, *entities):
        return ListenerIndex.read(registry(*entities), [self.listener])


class Same(DirectCase):
    def on_a_broker(self, state="listening", home="home"):
        """The same messages as Home Assistant's MQTT integration makes entities of them."""
        said = messages(state=state, home=home)
        info, analysis, health, measures = (json.loads(said[key]) for key in ("info", "analysis", "health", f"radio/{RADIO}/measures"))
        attributes = {key: json.loads(said[f"{key}/attributes"]) for key in (f"client/{CLIENT}", f"radio/{RADIO}")}
        found = {"status": (info["state"], info), "analysis": (analysis["state"], analysis), "frames": (health["frames_per_minute"], {}),
                 "dropped": (health["dropped_per_minute"], {}), "clients": (health["clients"], {}), "follow": ("", {}),
                 **{f"bssids_{n}": (said[f"bssids/{n}"], {}) for n in range(1, 5)}, f"client_{CLIENT}": (home, attributes[f"client/{CLIENT}"]),
                 f"radio_{RADIO}": ("48", attributes[f"radio/{RADIO}"]), **{f"radio_{RADIO}_{key}": (value, {}) for key, value in measures.items()}}
        entities = [entry(f"sensor.x_{name}", name) for name in found]
        states = {f"sensor.x_{name}": State(f"sensor.x_{name}", str(value), told) for name, (value, told) in found.items()}
        return ListenerIndex.read(registry(*entities)), Obj(states=states)

    def test_everything_read_of_it_is_what_a_broker_would_have_given(self):
        for state, home in (("listening", "home"), ("listening", "not_home"), ("idle", "home"), ("error", "not_home")):
            with self.subTest(state=state, home=home):
                self.say(state=state, home=home)
                now, (known, hass) = listeners.time.time(), self.on_a_broker(state, home)
                direct = self.index()
                for read in (heard_clients, lambda index, states, radios, at=now: last_heard(index, states, radios, at)):
                    here, there = (read(index, source.states, self.radios) for index, source in ((direct, self.hass), (known, hass)))
                    self.assertEqual({mac: (heard.bssid, heard.band_ghz) for mac, heard in here.items()}, {mac: (heard.bssid, heard.band_ghz) for mac, heard in there.items()})
                self.assertEqual(client_capabilities(direct, self.hass.states)[PHONE]["bands"], client_capabilities(known, hass.states)[PHONE]["bands"])
                self.assertEqual(heard_radios(direct, self.hass.states, self.radios), heard_radios(known, hass.states, self.radios))
                rows = [listener_rows(source, index, self.devices, self.topology)[0] for source, index in ((self.hass, direct), (hass, known))]
                self.assertEqual(*rows)
                self.assertEqual(*(read_analysis(source, index, now)[0].channels for source, index in ((self.hass, direct), (hass, known))))

    def test_one_that_leaves_the_broker_is_read_directly_and_the_others_stay(self):
        self.say()
        index = self.index(entry("sensor.old_status", "status"), entry("sensor.other_status", "status", listener="020000000003"))
        self.assertEqual((sorted(index.listeners), index.listeners["020000000003"].status), (sorted([LISTENER, "020000000003"]), "sensor.other_status"))
        self.assertTrue(index.listeners[LISTENER].status.startswith("wifi_listener."))
        self.assertIsNone(index.over(self.hass.states).get("wifi_listener.020000000003_status"))
        cache = ListenerCache(lambda: [self.listener])
        self.assertEqual(list(cache.get(registry(), 0.0).listeners), [LISTENER])

    def test_the_contract_names_every_topic_read_here(self):
        contract = Contract(LISTENER, "", "en", "Wi-Fi listener (Docker)")
        named = {contract.info_topic, contract.health_topic, contract.analysis_topic, contract.follow_topic, contract.status_topic,
                 *(contract.slot_topic(n) for n in range(1, 5)), *(contract.client_topic(PHONE, leaf) for leaf in ("state", "attributes")),
                 *(contract.radio_topic(UP_5, leaf) for leaf in ("state", "attributes", "measures"))}
        self.assertEqual({BASE + what for what in messages()}, named)


class Itself(DirectCase):
    def test_it_is_unavailable_while_it_or_its_agent_is_away(self):
        self.say()
        status = self.listener.entity_id("status")
        self.assertEqual(self.listener.get(status).state, "listening")
        self.connected = False
        away = self.listener.get(status)
        self.assertEqual((away.state, self.listener.get(status) is away), ("unavailable", True), "since one time, whenever it is read")
        self.assertEqual(heard_clients(self.index(), self.hass.states, self.radios), {})
        self.connected = True
        self.listener.take("status", "offline")
        self.assertEqual(self.listener.get(status).state, "unavailable")
        self.listener.take("status", "online")
        self.assertEqual(self.listener.get(status).state, "listening")
        self.assertIsNone(self.listener.get(self.listener.entity_id("nothing")))

    def test_what_is_taken_back_is_gone(self):
        self.say()
        for leaf in ("state", "attributes"):
            self.listener.take(f"client/{CLIENT}/{leaf}", "")
        for leaf in ("state", "attributes", "measures"):
            self.listener.take(f"radio/{RADIO}/{leaf}", "")
        self.assertEqual({name for name in self.listener.objects() if name.startswith(("client_", "radio_"))}, set())
        self.listener.take("bssids/1", "")
        self.assertEqual(self.listener.get(self.listener.entity_id("bssids_1")).state, "", "an empty list is a list")

    def test_a_removed_client_is_erased(self):
        self.say()
        self.assertEqual(self.listener.clients(), {PHONE})
        self.listener.forget([PHONE, "02:00:00:00:00:99"])
        self.assertEqual(self.listener.clients(), set())

    def test_the_presence_of_a_client_reads_as_its_tracker_would(self):
        now = listeners.time.time()
        self.assertIsNone(self.listener.presence([PHONE], now, 300))
        self.say()
        said = self.listener.presence(["02:00:00:00:00:99", PHONE], now + 9000, 300)
        self.assertEqual((said["quality"], said["home"], said["current"]), ("observed", True, True), "it holds while the listener listens")
        self.say(home="not_home")
        self.assertEqual(self.listener.presence([PHONE], now, 300)["home"], False)
        gone = self.listener.presence([PHONE], now + 9000, 300)
        self.assertEqual((gone["quality"], gone["gone"], "home" in gone), ("stale", True, False))
        self.say(state="idle")
        self.assertEqual(self.listener.presence([PHONE], now, 300)["quality"], "listener_idle")
        self.connected = False
        self.assertEqual(self.listener.presence([PHONE], now, 300)["quality"], "agent_offline")

    def test_whatever_it_is_told_nothing_fails_and_it_stays_bounded(self):
        chance = random.Random(2026)
        whats = [*messages(), "log_level", "client/x/state", "radio/0/attributes", "bssids/9", "client", "", "strange/thing"]
        payloads = [*messages().values(), "", "null", "[]", "{", "[" * 100_000, "x" * 300, "1e999", '{"state":3}', '{"state":"' + "y" * 300 + '"}', '{"signal":true}', "\x00"]
        for _ in range(3000):
            self.listener.take(chance.choice(whats), chance.choice(payloads))
            index = self.index()
            heard_clients(index, self.hass.states, self.radios)
            heard_radios(index, self.hass.states, self.radios)
            listener_rows(self.hass, index, self.devices, self.topology)
        for number in range(OBJECTS_LIMIT + 50):
            self.listener.take(f"client/{number:012x}/state", "home")
        self.assertLessEqual(len(self.listener.objects()), OBJECTS_LIMIT)

    def test_a_runtime_without_agents_has_none(self):
        self.assertEqual(tuple(direct_listeners(None)), ())
        self.assertEqual(direct_listeners(Obj(agent_watch=Obj(direct_listeners=lambda: (self.listener,)))), (self.listener,))


class Told(IsolatedAsyncioTestCase, DirectCase):
    async def test_its_lists_are_written_through_its_agent(self):
        tasks = []
        self.hass.async_create_task.side_effect = lambda work, eager_start: tasks.append(asyncio.ensure_future(work)) or tasks[-1]
        self.say()
        slots = ListenerSlots(self.hass)
        slots.reconcile(self.index(), self.topology, True, 1000.0)
        await asyncio.gather(*tasks)
        self.assertEqual([call.args for call in self.send.await_args_list], [(BASE + "bssids/1/set", " ".join(declared_bssids(self.topology, {2.4, 5.0})))])
        self.hass.services.async_call.assert_not_called()
        self.send.side_effect = ConnectionError("private")
        with self.assertLogs(listeners.__name__, "WARNING") as logs:
            slots.reconcile(self.index(), self.topology, False, 2000.0)
            await asyncio.gather(*tasks)
        self.assertNotIn("private", "".join(logs.output))

    async def test_an_order_goes_to_the_broker_without_a_direct_listener(self):
        self.hass.services.async_call = AsyncMock()
        await tell_listener(self.hass, None, "a/set", "x")
        self.hass.services.async_call.assert_awaited_once_with("mqtt", "publish", {"topic": "a/set", "payload": "x", "qos": 1, "retain": False}, blocking=True)

    async def test_a_pause_keeps_it_empty_as_it_speaks(self):
        cleared, timer = [], MagicMock()
        clearing = ListenerClearing(self.hass, lambda index, _after: cleared.append(list(index.direct)), lambda: None, self.index)
        clearing.told()
        self.assertEqual(cleared, [], "nothing while the watch is not armed")
        with patch.object(listeners, "async_track_state_change_event"), patch.object(listeners, "async_call_later", return_value=timer) as later:
            clearing.arm()
            self.say()
            clearing.told()
            self.assertEqual((cleared[-1], later.call_count), ([LISTENER], 1), "it holds a list: it is looked at again")
            self.listener.take("bssids/1", "")
            clearing.told()
            timer.assert_called_once()
            clearing.disarm()


class Withdrawn(IsolatedAsyncioTestCase):
    def setUp(self):
        self.hass = MagicMock()
        self.hass.config_entries.async_entries.return_value = [Obj(options={"discovery_prefix": "ha"})]
        self.hass.services.async_call = AsyncMock()
        self.known = registry(entry("sensor.listener_status", "status"), entry("select.listener_log_level", "log_level"),
                              entry("device_tracker.phone", f"client_{CLIENT}"), entry("sensor.radio", f"radio_{RADIO}"),
                              entry("sensor.radio_signal", f"radio_{RADIO}_signal"), entry("text.slot", "bssids_1"),
                              entry("sensor.other", "status", listener="020000000003"))
        self.enterContext(patch.object(listener_forget.er, "async_get", side_effect=lambda _: self.known))
        self.enterContext(patch.object(listener_forget, "FIRST_SECONDS", 0.02))
        self.enterContext(patch.object(listener_forget, "NEXT_SECONDS", 0.02))
        # What the broker keeps, given back once somebody asks for it.
        self.broker, self.stopped = {}, MagicMock()

        async def subscribe(_hass, topic, received, qos, encoding):
            for name, payload in self.broker.items():
                if name.startswith(topic.removesuffix("#")):
                    received(Obj(topic=name, payload=payload, retain=True))
            received(Obj(topic=f"{COMMAND_ROOT}/{LISTENER}/live", payload=b"x", retain=False))
            return self.stopped

        self.enterContext(patch("homeassistant.components.mqtt.async_subscribe", subscribe))

    async def test_what_an_attempt_cut_short_left_is_found_by_the_next_one(self):
        # The discovery went, and with it the entities: only the broker names what stays.
        self.known = registry()
        left = [f"{COMMAND_ROOT}/{LISTENER}/client/{CLIENT}/state", f"{COMMAND_ROOT}/{LISTENER}/radio/{RADIO}/measures"]
        self.broker = {**dict.fromkeys(left, b"x"), f"{COMMAND_ROOT}/020000000003/status": b"online"}
        self.assertTrue(await withdraw_listener(self.hass, LISTENER))
        sent = [call.args[2]["topic"] for call in self.hass.services.async_call.await_args_list]
        self.assertTrue(set(left) <= set(sent))
        self.assertTrue(all(topic.startswith(f"{COMMAND_ROOT}/{LISTENER}/") for topic in sent), "nothing of another listener")
        self.assertEqual(sent[-1], f"{COMMAND_ROOT}/{LISTENER}/status")
        self.stopped.assert_called_once()

    async def test_a_broker_that_cannot_be_read_is_cleared_of_what_is_known(self):
        with patch("homeassistant.components.mqtt.async_subscribe", side_effect=KeyError("private")):
            self.assertTrue(await withdraw_listener(self.hass, LISTENER))
        self.assertGreater(self.hass.services.async_call.await_count, 5)

    async def test_nothing_of_it_stays_on_the_broker(self):
        self.assertTrue(await withdraw_listener(self.hass, LISTENER))
        sent = [call.args[2] for call in self.hass.services.async_call.await_args_list]
        self.assertTrue(all(item["payload"] == "" and item["retain"] for item in sent))
        contract = Contract(LISTENER, "", "en", "Wi-Fi listener (Docker)", "ha")
        expected = {contract.info_config()[0], contract.log_level_config()[0], contract.slot_config(1)[0], contract.config_topic("sensor", f"radio_{RADIO}"),
                    contract.config_topic("sensor", f"radio_{RADIO}_signal"), *contract.client_removal(PHONE), contract.info_topic, contract.health_topic,
                    contract.follow_topic, contract.analysis_topic, contract.log_level_topic, *(contract.slot_topic(n) for n in range(1, 5)),
                    *(contract.radio_topic(UP_5, leaf) for leaf in ("state", "attributes", "measures")), contract.status_topic}
        self.assertEqual({item["topic"] for item in sent}, expected)
        self.assertEqual(sent[-1]["topic"], contract.status_topic)

    async def test_an_entity_named_beside_the_contract_makes_no_topic(self):
        """A topic is built from what an entity is called: a level, a wildcard or a space written there would name another one."""
        forged = ("client_+", "client_#", f"client_{CLIENT}/../x", "radio_aa/bb", "status/#", "client_ 0", "Client_0", "x" * 65, "", f"radio_{RADIO}\n")
        before = self.known
        self.assertTrue(await withdraw_listener(self.hass, LISTENER))
        expected = [call.args[2]["topic"] for call in self.hass.services.async_call.await_args_list]
        self.hass.services.async_call.reset_mock()
        self.known = registry(*before.entities.values(), *(entry(f"sensor.forged_{number}", name) for number, name in enumerate(forged)))
        self.assertTrue(await withdraw_listener(self.hass, LISTENER))
        sent = [call.args[2]["topic"] for call in self.hass.services.async_call.await_args_list]
        self.assertEqual(sent, expected, "what follows the contract is cleared as before, and nothing else is written")
        self.assertTrue(all(re.fullmatch(r"[a-z0-9_/]+", topic) for topic in sent))

    async def test_without_an_entity_nothing_is_sent_and_a_broker_out_of_reach_is_told(self):
        self.assertTrue(await withdraw_listener(self.hass, "020000000009"))
        self.hass.services.async_call.assert_not_called()
        self.hass.services.async_call.side_effect = OSError("private")
        with self.assertLogs(listener_forget.__name__, "WARNING") as logs:
            self.assertFalse(await withdraw_listener(self.hass, LISTENER))
        self.assertNotIn("private", "".join(logs.output))
