"""The MQTT contract, the settings and the service around them."""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import re
import tempfile
import unittest
from collections.abc import AsyncIterator
from pathlib import Path

from hnc_listener import CONTRACT_VERSION
from hnc_listener.addresses import SLOT_PATTERN
from hnc_listener.config import ConfigError, load
from hnc_listener.contract import Contract, client_attributes, health_payload, info_payload, radio_attributes, radio_measures, radio_state
from hnc_listener.frames import ClientFrame, RadioBeacon
from hnc_listener.service import Service
from hnc_listener.strings import LANGUAGES, text
from hnc_listener.tracker import Client, Radio
from synthetic import AP_5, AP_6, AP_24, CLIENT, SSID

LISTENER = "02005e00ff01"
BASE = f"ha_network_center/listener/{LISTENER}"


def contract(language: str = "fr") -> Contract:
    return Contract(LISTENER, "", language, "Wi-Fi listener (Docker)")


class Topics(unittest.TestCase):
    def test_topics(self) -> None:
        c = contract()
        self.assertEqual(c.status_topic, f"{BASE}/status")
        self.assertEqual(c.slot_command_topic(2), f"{BASE}/bssids/2/set")
        self.assertEqual(c.client_topic(CLIENT, "state"), f"{BASE}/client/02005e100001/state")
        self.assertEqual(c.config_topic("text", "bssids_1"), f"homeassistant/text/hnc_listener_{LISTENER}/bssids_1/config")
        self.assertEqual((c.follow_topic, c.follow_command_topic), (f"{BASE}/follow", f"{BASE}/follow/set"))

    def test_follow_entity(self) -> None:
        topic, payload = contract().follow_config()
        config = json.loads(payload)
        self.assertEqual(topic, f"homeassistant/text/hnc_listener_{LISTENER}/follow/config")
        self.assertEqual(config["unique_id"], f"hnc_listener_{LISTENER}_follow")
        self.assertEqual(config["name"], "Radio à suivre")
        self.assertEqual((config["command_topic"], config["state_topic"]), (f"{BASE}/follow/set", f"{BASE}/follow"))
        self.assertEqual((config["pattern"], config["max"]), (SLOT_PATTERN, 255), "the BSSIDs of one radio, in the form of a slot")

    def test_slot_entity(self) -> None:
        topic, payload = contract().slot_config(1)
        config = json.loads(payload)
        self.assertTrue(topic.endswith("/bssids_1/config"))
        self.assertEqual(config["name"], "BSSID à écouter 1")
        self.assertEqual(config["pattern"], SLOT_PATTERN)
        self.assertEqual(config["max"], 255)
        self.assertEqual(config["device"]["identifiers"], [f"hnc_listener_{LISTENER}"])
        self.assertEqual(config["device"]["name"], "Écouteur Wi-Fi")
        re.compile(config["pattern"])

    def test_entity_identifiers_are_english_whatever_the_language(self) -> None:
        for language in LANGUAGES:
            c = contract(language)
            found = {
                json.loads(payload)["default_entity_id"]
                for _topic, payload in (c.info_config(), c.follow_config(), c.slot_config(2), c.client_config(CLIENT), c.radio_config(AP_5))
            }
            self.assertEqual(
                found,
                {
                    f"sensor.hnc_listener_{LISTENER}_status",
                    f"text.hnc_listener_{LISTENER}_follow",
                    f"text.hnc_listener_{LISTENER}_bssids_2",
                    f"device_tracker.hnc_listener_{LISTENER}_client_02005e100001",
                    f"sensor.hnc_listener_{LISTENER}_radio_{AP_5.replace(":", "")}",
                },
                language,
            )

    def test_the_state_sensor_names_its_states(self) -> None:
        config = json.loads(contract().info_config()[1])
        self.assertEqual((config["device_class"], config["options"]), ("enum", ["listening", "idle", "error"]))

    def test_client_tracker(self) -> None:
        config = json.loads(contract("en").client_config(CLIENT)[1])
        self.assertEqual(config["source_type"], "router")
        self.assertEqual((config["payload_home"], config["payload_not_home"]), ("home", "not_home"))
        self.assertEqual(config["unique_id"], f"hnc_listener_{LISTENER}_client_02005e100001")
        self.assertEqual(config["availability_topic"], f"{BASE}/status")

    def test_removals_clear_every_retained_topic(self) -> None:
        c = contract()
        self.assertEqual(len(c.client_removal(CLIENT)), 3)
        self.assertEqual(c.radio_removal(AP_5)[0], c.radio_config(AP_5)[0])
        cleared = set(c.radio_removal(AP_5))
        self.assertLessEqual({topic for topic, _ in c.radio_measure_configs(AP_5)}, cleared, "its load sensors go with it")
        self.assertIn(c.radio_topic(AP_5, "measures"), cleared)

    def test_load_sensors_of_a_radio(self) -> None:
        stations, utilization = (json.loads(payload) for _topic, payload in contract().radio_measure_configs(AP_5, signal=False))
        topics = [topic for topic, _ in contract().radio_measure_configs(AP_5, signal=False)]
        self.assertEqual(topics[0], f"homeassistant/sensor/hnc_listener_{LISTENER}/radio_02005e000001_stations/config")
        self.assertEqual(stations["unique_id"], f"hnc_listener_{LISTENER}_radio_02005e000001_stations")
        self.assertEqual(utilization["default_entity_id"], f"sensor.hnc_listener_{LISTENER}_radio_02005e000001_utilization")
        self.assertEqual((stations["name"], utilization["name"]),
                         (f"Radio {AP_5} clients annoncés", f"Radio {AP_5} occupation du canal"))
        for config, field in ((stations, "stations"), (utilization, "utilization")):
            self.assertEqual(config["state_topic"], f"{BASE}/radio/02005e000001/measures")
            self.assertEqual(config["value_template"], "{{ value_json." + field + " }}")
            self.assertEqual((config["state_class"], config["entity_category"]), ("measurement", "diagnostic"))
            self.assertEqual(config["availability_topic"], f"{BASE}/status")
        self.assertEqual(utilization["unit_of_measurement"], "%")
        self.assertNotIn("unit_of_measurement", stations, "a count has no unit")

    def test_signal_sensor_of_a_radio(self) -> None:
        (topic, payload), = contract().radio_measure_configs(AP_5, load=False)
        config = json.loads(payload)
        self.assertEqual(topic, f"homeassistant/sensor/hnc_listener_{LISTENER}/radio_02005e000001_signal/config")
        self.assertEqual((config["device_class"], config["unit_of_measurement"], config["state_class"]), ("signal_strength", "dBm", "measurement"))
        self.assertEqual((config["name"], config["value_template"]), (f"Radio {AP_5} signal reçu", "{{ value_json.signal }}"))
        self.assertEqual(config["state_topic"], f"{BASE}/radio/02005e000001/measures")
        self.assertEqual(len(contract().radio_measure_configs(AP_5)), 3)
        self.assertEqual(contract().radio_measure_configs(AP_5, load=False, signal=False), [])

    def test_health_sensors_of_the_listener(self) -> None:
        configs = {topic.split("/")[3]: json.loads(payload) for topic, payload in contract().health_configs()}
        self.assertEqual(list(configs), ["frames", "dropped", "clients"])
        self.assertEqual([config["name"] for config in configs.values()], ["Trames entendues", "Trames perdues", "Clients entendus"])
        self.assertEqual([config["value_template"] for config in configs.values()],
                         ["{{ value_json.frames_per_minute }}", "{{ value_json.dropped_per_minute }}", "{{ value_json.clients }}"])
        for object_id, config in configs.items():
            self.assertEqual(config["state_topic"], f"{BASE}/health")
            self.assertEqual((config["unique_id"], config["default_entity_id"]),
                             (f"hnc_listener_{LISTENER}_{object_id}", f"sensor.hnc_listener_{LISTENER}_{object_id}"))
            self.assertEqual((config["state_class"], config["entity_category"]), ("measurement", "diagnostic"))
        self.assertEqual((configs["frames"]["unit_of_measurement"], configs["dropped"]["unit_of_measurement"]), ("frames/min", "frames/min"))
        self.assertNotIn("unit_of_measurement", configs["clients"])

    def test_every_language_names_every_entity(self) -> None:
        for language in LANGUAGES:
            for key, values in (("device", {}), ("slot", {"n": 1}), ("status", {}), ("radio", {"bssid": AP_5}), ("client", {"mac": CLIENT}),
                                ("radio_stations", {"bssid": AP_5}), ("radio_utilization", {"bssid": AP_5}), ("follow", {}),
                                ("radio_signal", {"bssid": AP_5}), ("frames", {}), ("dropped", {}), ("clients", {})):
                with self.subTest(language=language, key=key):
                    self.assertTrue(text(language, key, **values))


class Payloads(unittest.TestCase):
    def test_client_attributes(self) -> None:
        client = Client(CLIENT, AP_5, 5240, -61, 1_767_000_000.4)
        radio = Radio(AP_5, 5240, SSID)
        attributes = json.loads(client_attributes(client, radio))
        self.assertEqual(attributes["contract"], CONTRACT_VERSION)
        self.assertEqual((attributes["band"], attributes["channel"], attributes["ssid"]), ("5", 48, SSID))
        self.assertEqual(attributes["last_seen_ts"], 1_767_000_000)
        self.assertTrue(attributes["last_seen"].endswith("+00:00"))
        self.assertIsNone(json.loads(client_attributes(client, None))["ssid"])
        heard = json.loads(client_attributes(Client(CLIENT, AP_5, 6135, -61, 1_767_000_000.4), None))
        self.assertEqual((heard["band"], heard["channel"], heard["frequency"]), ("6", 37, 6135), "a client heard on 6 GHz")

    def test_client_capabilities(self) -> None:
        unheard = json.loads(client_attributes(Client(CLIENT, AP_5, 5240, -61, 1_767_000_000), None))
        self.assertIsNone(unheard["capabilities"], "nothing until one of its requests to join was heard")
        said = Client(CLIENT, AP_5, 5240, -61, 1_767_000_000, standard="wifi4", bands=("2.4",), capabilities_at=1_766_900_000.4)
        self.assertEqual(json.loads(client_attributes(said, None))["capabilities"],
                         {"standard": "wifi4", "bands": ["2.4"], "heard": "2025-12-28T05:33:20+00:00", "heard_ts": 1_766_900_000})

    def test_radio(self) -> None:
        radio = Radio(AP_24, 2462, SSID, 11, 20, "wifi4", 1_767_000_000)
        self.assertEqual(radio_state(radio), "11")
        attributes = json.loads(radio_attributes(radio))
        self.assertEqual((attributes["band"], attributes["channel_width"]), ("2.4", 20))
        self.assertIsNone(json.loads(radio_attributes(Radio(AP_5, 5240)))["last_beacon"])
        six = json.loads(radio_attributes(Radio(AP_5, 6155, SSID, 37, 320, "wifi7", 1_767_000_000)))
        self.assertEqual((six["band"], six["channel"], six["channel_width"], six["standard"]), ("6", 37, 320, "wifi7"))

    def test_radio_protection_and_aids_to_roaming(self) -> None:
        unheard = json.loads(radio_attributes(Radio(AP_5, 5240)))
        self.assertEqual((unheard["security"], unheard["roaming"]), (None, None), "nothing read yet")
        heard = json.loads(radio_attributes(Radio(AP_5, 5240, SSID, 48, 80, "wifi6", 1_767_000_000, security="wpa2_wpa3", roaming=("k", "v"))))
        self.assertEqual((heard["security"], heard["roaming"]), ("wpa2_wpa3", ["k", "v"]))
        self.assertEqual(json.loads(radio_attributes(Radio(AP_5, 5240, roaming=())))["roaming"], [], "a radio that announces no aid")

    def test_radio_measures(self) -> None:
        told = json.loads(radio_measures(Radio(AP_5, 5240, load=(14, 78), load_announced=True)))
        self.assertEqual(told, {"contract": CONTRACT_VERSION, "stations": 14, "utilization": 78}, "no signal for a card that reports none")
        stale = json.loads(radio_measures(Radio(AP_5, 5240, load_announced=True, signal_announced=True)))
        self.assertEqual((stale["stations"], stale["utilization"], stale["signal"]), (None, None, None), "read as unknown by the sensors")
        heard = json.loads(radio_measures(Radio(AP_5, 5240, signal=-58, signal_announced=True)))
        self.assertEqual(heard, {"contract": CONTRACT_VERSION, "signal": -58}, "a radio that announces no load")

    def test_health(self) -> None:
        health = json.loads(health_payload(frames_per_minute=1240, dropped_per_minute=0, clients=7))
        self.assertEqual(health, {"contract": CONTRACT_VERSION, "frames_per_minute": 1240, "dropped_per_minute": 0, "clients": 7})

    def test_info(self) -> None:
        info = json.loads(info_payload(
            "listening", interface="wl0", declared=3, frequencies=[2412], usable=[2412, 2437, 5240, 5500], dropped=0))
        self.assertEqual(info["bands"], ["2.4"], "the bands listened to now")
        self.assertEqual(info["supported_bands"], ["2.4", "5"], "the bands the card can listen on")
        only = json.loads(info_payload("idle", interface="wl0", declared=0, frequencies=[], usable=[2412], dropped=0))
        self.assertEqual(only["supported_bands"], ["2.4"])
        three = json.loads(info_payload(
            "listening", interface="wl0", declared=3, frequencies=[6135], usable=[2412, 5240, 5955, 6135], dropped=0))
        self.assertEqual((three["bands"], three["supported_bands"]), (["6"], ["2.4", "5", "6"]),
                         "a card that may listen on 6 GHz names that band")
        self.assertEqual(info["state"], "listening")
        self.assertEqual((info["follow"], info["follow_since"], info["follow_since_ts"]), ("off", None, None))
        tuned = json.loads(info_payload("listening", interface="wl0", declared=3, frequencies=[5240], usable=[5240],
                                        dropped=0, follow="tuned", follow_since=1_767_000_000.4))
        self.assertEqual((tuned["follow"], tuned["follow_since"], tuned["follow_since_ts"]),
                         ("tuned", "2025-12-29T09:20:00+00:00", 1_767_000_000))
        off = json.loads(info_payload("listening", interface="wl0", declared=3, frequencies=[5240], usable=[5240],
                                      dropped=0, follow="off", follow_since=5.0))
        self.assertIsNone(off["follow_since"], "without a radio to follow there is nothing to date")


SCHEMA = Path(__file__).resolve().parent.parent / "contract.schema.json"


class Schema(unittest.TestCase):
    """Every payload the listener publishes follows the published schema."""

    def test_payloads_follow_the_schema(self) -> None:
        try:
            import jsonschema
        except ImportError:
            self.skipTest("jsonschema is installed in the test image only")
        validator = jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")), format_checker=jsonschema.FormatChecker())
        radio = Radio(AP_5, 5240, SSID, 48, 80, "wifi6", 1_767_000_000)
        payloads = [
            client_attributes(Client(CLIENT, AP_5, 5240, -61, 1_767_000_000), radio),
            client_attributes(Client(CLIENT, AP_5, 5240, -61, 1_767_000_000, standard="wifi6e", bands=("2.4", "5", "6"),
                                     capabilities_at=1_766_900_000), radio),
            client_attributes(Client(CLIENT, AP_5, 5240, -61, 1_767_000_000, bands=("5",), capabilities_at=1_766_900_000), radio),
            client_attributes(Client(CLIENT, AP_24, 2412, None, 1_767_000_000), None),
            radio_attributes(radio),
            radio_attributes(Radio(AP_24, 2462)),
            client_attributes(Client(CLIENT, AP_5, 6135, -70, 1_767_000_000), Radio(AP_5, 6135, SSID, 37, 160, "wifi6e")),
            radio_attributes(Radio(AP_5, 7115, SSID, 233, 20, "wifi6e", 1_767_000_000)),
            radio_attributes(Radio(AP_5, 5240, SSID, 48, 80, "wifi6", 1_767_000_000, security="wpa2_wpa3", roaming=("k", "v", "r"))),
            radio_attributes(Radio(AP_24, 2462, SSID, 11, 20, "wifi4", 1_767_000_000, security="open", roaming=())),
            radio_measures(Radio(AP_5, 5240, load=(14, 78), load_announced=True)),
            radio_measures(Radio(AP_5, 5240, load_announced=True, signal_announced=True)),
            radio_measures(Radio(AP_5, 5240, signal=-58, signal_announced=True)),
            health_payload(frames_per_minute=1240, dropped_per_minute=3, clients=7),
            info_payload("listening", interface="wl0", declared=1, frequencies=[6135], usable=[2412, 5240, 6135], dropped=0),
            info_payload("idle", interface="wl0", declared=0, frequencies=[], usable=[2412, 5240], dropped=0),
            info_payload("listening", interface="wl0", declared=2, frequencies=[2412, 5240], usable=[2412, 5240],
                         dropped=0, follow="searching", follow_since=1_767_000_000),
        ]
        for payload in payloads:
            with self.subTest(payload=payload[:40]):
                self.assertEqual([e.message for e in validator.iter_errors(json.loads(payload))], [])


class Settings(unittest.TestCase):
    def test_defaults(self) -> None:
        config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"})
        self.assertEqual((config.mqtt_port, config.away_after, config.forget_after, config.dwell), (1883, 900.0, 604_800.0, 1.0))
        self.assertFalse(config.mqtt_tls)

    def test_password_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            secret = Path(folder) / "password"
            secret.write_text("synthetic\n", encoding="utf-8")
            config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "MQTT_PASSWORD_FILE": str(secret)})
        self.assertEqual(config.mqtt_password, "synthetic")

    def test_a_password_keeps_its_spaces(self) -> None:
        base = {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}
        self.assertEqual(load({**base, "MQTT_PASSWORD": "  synthetic secret "}).mqtt_password, "  synthetic secret ")
        self.assertIsNone(load({**base, "MQTT_PASSWORD": ""}).mqtt_password)
        with tempfile.TemporaryDirectory() as folder:
            secret = Path(folder) / "password"
            for written, read in (("  synthetic secret \n", "  synthetic secret "), (" synthetic\r\n", " synthetic"),
                                  ("synthetic", "synthetic"), ("synthetic\n\n", "synthetic\n"), ("\n", None)):
                with self.subTest(written=written):
                    secret.write_bytes(written.encode())
                    self.assertEqual(load({**base, "MQTT_PASSWORD_FILE": str(secret)}).mqtt_password, read,
                                     "only the line ending after the password is taken off")

    def test_a_language_is_recognised_whatever_its_case(self) -> None:
        base = {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}
        for written, read in (("pt-BR", "pt-BR"), ("pt-br", "pt-BR"), ("UK", "uk"), ("", "en")):
            with self.subTest(written=written):
                self.assertEqual(load({**base, "LISTENER_LANGUAGE": written}).language, read)

    def test_refusals_name_the_variable_only(self) -> None:
        cases = {
            "LISTENER_INTERFACE": {"MQTT_HOST": "broker.test"},
            "MQTT_PORT": {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "MQTT_PORT": "70000"},
            "LISTENER_LANGUAGE": {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "LISTENER_LANGUAGE": "xx"},
            "MQTT_PASSWORD_FILE": {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "MQTT_PASSWORD_FILE": "/nonexistent/x"},
        }
        for variable, env in cases.items():
            with self.subTest(variable=variable), self.assertRaises(ConfigError) as caught:
                load(env)
            self.assertIn(variable, str(caught.exception))
            self.assertNotIn("70000", str(caught.exception))


class _Message:
    def __init__(self, topic: str, payload: str) -> None:
        self.topic, self.payload = topic, payload.encode()


class _Broker:
    """Records publications; serves retained messages to a restore."""

    def __init__(self, retained: list[tuple[str, str]] | None = None) -> None:
        self.published: list[tuple[str, str]] = []
        self.subscribed: list[str] = []
        self._retained = list(retained or [])

    async def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> None:
        assert retain
        self.published.append((topic, payload))

    async def subscribe(self, topic: str, qos: int = 0) -> None:
        self.subscribed.append(topic)

    async def unsubscribe(self, topic: str) -> None:
        self.subscribed.remove(topic)

    @property
    def messages(self) -> AsyncIterator[_Message]:
        async def stream() -> AsyncIterator[_Message]:
            for topic, payload in self._retained:
                yield _Message(topic, payload)
            await asyncio.sleep(3600)

        return stream()

    def last(self, topic: str) -> str | None:
        found = [p for t, p in self.published if t == topic]
        return found[-1] if found else None


class _Card:
    interface = "wl0"

    def __init__(self) -> None:
        self.tuned: list[int] = []

    async def tune(self, frequency: int, width: int = 20, centre: int | None = None) -> None:
        self.tuned.append(frequency)


class _Capture:
    running = True
    openings = 1
    frames = 0
    # Frames the kernel dropped, as the capture reports them.
    lost = 0

    def dropped(self) -> int:
        return self.lost

    def __init__(self) -> None:
        self.declared: frozenset[str] = frozenset()

    def set_declared(self, declared: frozenset[str]) -> None:
        self.declared = declared


def service(broker: _Broker, now: list[float]) -> tuple[Service, _Capture]:
    config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "HEALTH_FILE": "/nonexistent/health"})
    # One clock for the dates and the delays: the test moves both together.
    found = Service(config, card=_Card(), clock=lambda: now[0], elapsed=lambda: now[0])  # type: ignore[arg-type]
    capture = _Capture()
    found._config = dataclasses.replace(config, dwell=0.001)
    found._contract = contract("en")
    found._frequencies = (2412, 5240)
    found._capture = capture  # type: ignore[assignment]
    found._client = broker  # type: ignore[assignment]
    return found, capture


class ServiceFlow(unittest.IsolatedAsyncioTestCase):
    async def test_slot_change_filters_and_publishes(self) -> None:
        broker, now = _Broker(), [1000.0]
        s, capture = service(broker, now)
        await s._set_slot(1, "02005e000001 02005e000002")
        self.assertEqual(capture.declared, frozenset({AP_5, AP_24}))
        self.assertEqual(broker.last(f"{BASE}/bssids/1"), "02005e000001 02005e000002")
        info = json.loads(broker.last(f"{BASE}/info") or "{}")
        self.assertEqual((info["state"], info["declared"]), ("listening", 2))
        self.assertEqual(info["supported_bands"], ["2.4", "5"])
        await s._set_slot(1, "not a list")
        self.assertEqual(capture.declared, frozenset({AP_5, AP_24}))

    async def test_client_lifecycle_on_the_broker(self) -> None:
        broker, now = _Broker(), [1000.0]
        s, _ = service(broker, now)
        await s._set_slot(1, "02005e000001")
        for change in s._tracker.beacon(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"), now[0]):
            await s._publish_change(change)
        for change in s._tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -55), now[0]):
            await s._publish_change(change)
        client_base = f"{BASE}/client/02005e100001"
        self.assertEqual(broker.last(f"{client_base}/state"), "home")
        self.assertEqual(json.loads(broker.last(f"{client_base}/attributes") or "{}")["ssid"], SSID)
        self.assertEqual(broker.last(f"{BASE}/radio/02005e000001/state"), "48")
        sent = len(broker.published)
        for moment in (now[0] + 60, now[0] + 240):
            for change in [*s._tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -57), moment), *s._tracker.tick(moment)]:
                await s._publish_change(change)
        self.assertEqual(len(broker.published), sent, "a client that stays where it is publishes nothing")
        for change in s._tracker.tick(now[0] + 240 + s._config.away_after):
            await s._publish_change(change)
        self.assertEqual(broker.last(f"{client_base}/state"), "not_home")
        self.assertEqual(json.loads(broker.last(f"{client_base}/attributes") or "{}")["last_seen_ts"], now[0] + 240)
        for change in s._tracker.tick(now[0] + 240 + 7 * 86_400):
            await s._publish_change(change)
        self.assertEqual(broker.last(f"{client_base}/attributes"), "")
        self.assertEqual(broker.last(f"homeassistant/device_tracker/hnc_listener_{LISTENER}/client_02005e100001/config"), "")

    async def test_the_load_of_a_radio_on_the_broker(self) -> None:
        broker, now = _Broker(), [1000.0]
        s, _ = service(broker, now)
        await s._set_slot(1, "02005e000001")
        radio_base, prefix = f"{BASE}/radio/02005e000001", f"homeassistant/sensor/hnc_listener_{LISTENER}/radio_02005e000001"

        async def hear(stations: int, utilization: int, moment: float) -> None:
            heard = RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6", "wpa2", ("k",), stations, utilization)
            for change in [*s._tracker.beacon(heard, moment), *s._tracker.tick(moment)]:
                await s._publish_change(change)

        await hear(6, 41, 1000)
        attributes = json.loads(broker.last(f"{radio_base}/attributes") or "{}")
        self.assertEqual((attributes["security"], attributes["roaming"]), ("wpa2", ["k"]))
        self.assertTrue(broker.last(f"{prefix}_stations/config") and broker.last(f"{prefix}_utilization/config"))
        self.assertEqual(json.loads(broker.last(f"{radio_base}/measures") or "{}")["utilization"], 41)
        sent = len(broker.published)
        await hear(6, 43, 1030)
        self.assertEqual(len(broker.published), sent, "a load that hardly moves publishes nothing")
        await hear(14, 78, 1061)
        self.assertEqual(len(broker.published), sent + 1, "one message for both sensors, and no discovery again")
        self.assertEqual(json.loads(broker.last(f"{radio_base}/measures") or "{}")["stations"], 14)
        for change in s._tracker.tick(1061 + 300):
            await s._publish_change(change)
        self.assertIsNone(json.loads(broker.last(f"{radio_base}/measures") or "{}")["stations"], "no longer heard: unknown")
        # Home Assistant starts again: the discovery of the load sensors is sent again.
        broker.published.clear()
        await s._announce_all()
        self.assertTrue(broker.last(f"{prefix}_stations/config"))
        await s._set_slot(1, "")
        for leaf in ("stations", "utilization"):
            self.assertEqual(broker.last(f"{prefix}_{leaf}/config"), "", "removed with the radio")
        self.assertEqual(broker.last(f"{radio_base}/measures"), "")

    async def test_the_health_of_the_listener_on_the_broker(self) -> None:
        broker, now = _Broker(), [1000.0]
        s, capture = service(broker, now)
        await s._announce_all()
        for leaf in ("frames", "dropped", "clients"):
            self.assertTrue(broker.last(f"homeassistant/sensor/hnc_listener_{LISTENER}/{leaf}/config"), leaf)
        self.assertEqual(json.loads(broker.last(f"{BASE}/health") or "{}"),
                         {"contract": CONTRACT_VERSION, "frames_per_minute": 0, "dropped_per_minute": 0, "clients": 0})
        self.assertNotIn("clients", json.loads(broker.last(f"{BASE}/info") or "{}"), "a count that moves is a sensor, not an attribute")
        await s._set_slot(1, "02005e000001")
        for change in s._tracker.client_frame(ClientFrame(CLIENT, AP_5, 5240, -55), now[0]):
            await s._publish_change(change)
        # Half a minute later: 620 frames heard and 3 dropped read as a number a minute.
        capture.frames, s._dropped[0], now[0] = 620, 3, 1030.0
        s._measure_rates(now[0])
        await s._publish_health()
        self.assertEqual(json.loads(broker.last(f"{BASE}/health") or "{}"),
                         {"contract": CONTRACT_VERSION, "frames_per_minute": 1240, "dropped_per_minute": 6, "clients": 1})
        s._measure_rates(now[0])
        self.assertEqual(s._rates, (1240, 6), "measured twice at the same moment, the rates stand")
        # A capture opened again counts from zero: nothing is counted backwards.
        capture.frames, now[0] = 10, 1090.0
        s._measure_rates(now[0])
        self.assertEqual(s._rates, (0, 0))

    async def test_restore_takes_back_the_last_run(self) -> None:
        now = [10_000.0]
        retained = [
            (f"{BASE}/bssids/1", "02005e000001 02005e000003"),
            (f"{BASE}/bssids/3", "garbage"),
            (f"{BASE}/follow", "02005e000001"),
            (f"{BASE}/client/02005e100001/state", "home"),
            (f"{BASE}/client/02005e100001/attributes", json.dumps({"bssid": AP_5, "frequency": 5240, "last_seen_ts": 100})),
            (f"{BASE}/client/02005e100002/attributes", json.dumps({"bssid": AP_5, "frequency": 5240, "last_seen_ts": 9_990})),
            (f"{BASE}/client/02005e100002/state", "not_home"),
            (f"{BASE}/client/zzzz/attributes", "{}"),
            (f"{BASE}/radio/02005e000002/attributes", json.dumps({"frequency": 2462})),
            (f"{BASE}/radio/02005e000001/attributes", "not json"),
            (f"{BASE}/radio/02005e000003/measures", json.dumps({"stations": 6, "utilization": 41})),
            (f"{BASE}/radio/02005e000003/attributes", json.dumps({"frequency": 6135, "last_beacon_ts": 9_990})),
            (f"{BASE}/radio/02005e000002/measures", "[]"),
        ]
        broker = _Broker(retained)
        s, capture = service(broker, now)
        removals = await s._restore(broker)  # type: ignore[arg-type]
        self.assertEqual(capture.declared, frozenset({AP_5, AP_6}))
        self.assertEqual(s.followed, frozenset({AP_5}), "the radio to follow is taken back with the slots")
        self.assertEqual(s._tracker.radios[AP_6].load, (6, 41), "the load told before, whichever of its two messages came first")
        self.assertTrue(s._tracker.clients[CLIENT].home, "left present, it stays present whatever the age of its attributes")
        self.assertFalse(s._tracker.clients["02:00:5e:10:00:02"].home, "left away, it stays away")
        # The radio kept for a BSSID no longer declared is removed from the broker.
        self.assertEqual([(c.key, c.action.value) for c in removals], [(AP_24, "remove")])
        self.assertEqual(broker.subscribed, [])

    async def test_a_radio_to_follow_is_kept_and_refused_like_a_slot(self) -> None:
        broker, now = _Broker(), [1000.0]
        s, _ = service(broker, now)
        await s._set_slot(1, "02005e000001")
        await s._set_follow("02005e000001 02005e000002")
        self.assertEqual(broker.last(f"{BASE}/follow"), "02005e000001 02005e000002")
        self.assertEqual(s.followed, frozenset({AP_5}), "only a declared BSSID can be followed: the frames of the others are not kept")
        with self.assertLogs("hnc_listener.service", "WARNING"):
            await s._set_follow("02:00:5e:00:00:01")
        self.assertEqual(s._follow, frozenset({AP_5, AP_24}), "a value that is no slot changes nothing")
        await s._set_follow("")
        self.assertEqual((broker.last(f"{BASE}/follow"), s.followed), ("", frozenset()))

    async def test_the_card_stays_on_the_followed_radio_and_searches_it_once_silent(self) -> None:
        broker, now = _Broker(), [1000.0]
        s, _ = service(broker, now)
        card: _Card = s._card  # type: ignore[assignment]
        await s._set_slot(1, "02005e000001 02005e000002")
        await s._set_follow("02005e000001")
        loop = asyncio.create_task(s._hop_loop())

        async def info() -> dict[str, object]:
            await asyncio.sleep(0.05)
            return json.loads(broker.last(f"{BASE}/info") or "{}")

        try:
            # Never heard: every frequency is searched, pass after pass.
            searching = await info()
            self.assertEqual((searching["follow"], searching["follow_since_ts"], searching["frequencies"]),
                             ("searching", 1000, [2412, 5240]))
            self.assertGreater(card.tuned.count(2412), 1, "a search that found nothing starts again")
            # The other radio heard changes nothing; the followed one ends the search where it is.
            s._tracker.beacon(RadioBeacon(AP_24, 2412, SSID, 1, 20, "wifi4"), now[0])
            self.assertEqual((await info())["follow"], "searching")
            now[0] = 1010.0
            for change in s._tracker.beacon(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"), now[0]):
                await s._publish_change(change)
            tuned = await info()
            self.assertEqual((tuned["follow"], tuned["follow_since_ts"], tuned["frequencies"]), ("tuned", 1010, [5240]))
            card.tuned.clear()
            await asyncio.sleep(0.05)
            self.assertEqual((card.tuned, s._tuned), ([], (5240, 80)), "it stays on that frequency, as wide as the radio announces")
            # Thirty seconds without a beacon: the radio is searched again.
            now[0] = 1041.0
            lost = await info()
            self.assertEqual((lost["follow"], lost["follow_since_ts"]), ("searching", 1041))
            self.assertIn(2412, card.tuned)
            # Without a radio to follow, the card shares its time again.
            now[0] = 1050.0
            s._tracker.beacon(RadioBeacon(AP_5, 5240, SSID, 48, 80, "wifi6"), now[0])
            s._tracker.beacon(RadioBeacon(AP_24, 2412, SSID, 1, 20, "wifi4"), now[0])
            await s._set_follow("")
            shared = await info()
            self.assertEqual((shared["follow"], shared["follow_since"]), ("off", None))
        finally:
            loop.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await loop

    async def test_a_beacon_heard_beside_its_channel_names_where_the_radio_is(self) -> None:
        s, _ = service(_Broker(), [1000.0])
        self.assertEqual(s._home_frequency(Radio(AP_24, 2417, SSID, 1)), 2412, "received on channel 2, announced on channel 1")
        self.assertEqual(s._home_frequency(Radio(AP_24, 2417, SSID, 3)), 2417, "a channel the card cannot listen on changes nothing")
        self.assertEqual(s._home_frequency(Radio(AP_5, 5240, SSID, None)), 5240)
        s._frequencies = (2412, 5240, 6135, 6155)
        self.assertEqual(s._home_frequency(Radio(AP_5, 6155, SSID, 37)), 6135, "a 6 GHz beacon repeated beside its primary channel")

    async def test_nothing_is_published_without_a_broker(self) -> None:
        broker, now = _Broker(), [1000.0]
        s, _ = service(broker, now)
        s._client = None
        await s._set_slot(1, "02005e000001")
        self.assertEqual(broker.published, [])


if __name__ == "__main__":
    unittest.main()
