"""The MQTT contract, the settings and the service around them."""

from __future__ import annotations

import asyncio
import json
import re
import tempfile
import unittest
from collections.abc import AsyncIterator
from pathlib import Path

from hnc_listener import CONTRACT_VERSION
from hnc_listener.addresses import SLOT_PATTERN
from hnc_listener.config import ConfigError, load
from hnc_listener.contract import Contract, client_attributes, info_payload, radio_attributes, radio_state
from hnc_listener.frames import ClientFrame, RadioBeacon
from hnc_listener.service import Service
from hnc_listener.strings import LANGUAGES, text
from hnc_listener.tracker import Client, Radio
from synthetic import AP_5, AP_24, CLIENT, SSID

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

    def test_every_language_names_every_entity(self) -> None:
        for language in LANGUAGES:
            for key, values in (("device", {}), ("slot", {"n": 1}), ("status", {}), ("radio", {"bssid": AP_5}), ("client", {"mac": CLIENT})):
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

    def test_radio(self) -> None:
        radio = Radio(AP_24, 2462, SSID, 11, 20, "wifi4", 1_767_000_000)
        self.assertEqual(radio_state(radio), "11")
        attributes = json.loads(radio_attributes(radio))
        self.assertEqual((attributes["band"], attributes["channel_width"]), ("2.4", 20))
        self.assertIsNone(json.loads(radio_attributes(Radio(AP_5, 5240)))["last_beacon"])

    def test_info(self) -> None:
        info = json.loads(info_payload(
            "listening", interface="wl0", declared=3, frequencies=[2412], usable=[2412, 2437, 5240, 5500], clients=2, dropped=0))
        self.assertEqual(info["bands"], ["2.4"], "the bands listened to now")
        self.assertEqual(info["supported_bands"], ["2.4", "5"], "the bands the card can listen on")
        only = json.loads(info_payload("idle", interface="wl0", declared=0, frequencies=[], usable=[2412], clients=0, dropped=0))
        self.assertEqual(only["supported_bands"], ["2.4"])
        self.assertEqual(info["state"], "listening")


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
            client_attributes(Client(CLIENT, AP_24, 2412, None, 1_767_000_000), None),
            radio_attributes(radio),
            radio_attributes(Radio(AP_24, 2462)),
            info_payload("idle", interface="wl0", declared=0, frequencies=[], usable=[2412, 5240], clients=0, dropped=0),
        ]
        for payload in payloads:
            with self.subTest(payload=payload[:40]):
                self.assertEqual([e.message for e in validator.iter_errors(json.loads(payload))], [])


class Settings(unittest.TestCase):
    def test_defaults(self) -> None:
        config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"})
        self.assertEqual((config.mqtt_port, config.away_after, config.forget_after, config.dwell), (1883, 300.0, 604_800.0, 0.25))
        self.assertFalse(config.mqtt_tls)

    def test_password_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            secret = Path(folder) / "password"
            secret.write_text("synthetic\n", encoding="utf-8")
            config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "MQTT_PASSWORD_FILE": str(secret)})
        self.assertEqual(config.mqtt_password, "synthetic")

    def test_refusals_name_the_variable_only(self) -> None:
        cases = {
            "LISTENER_INTERFACE": {"MQTT_HOST": "broker.test"},
            "MQTT_PORT": {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "MQTT_PORT": "70000"},
            "LISTENER_LANGUAGE": {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "LISTENER_LANGUAGE": "pt"},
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


class _Capture:
    running = True

    def __init__(self) -> None:
        self.declared: frozenset[str] = frozenset()

    def set_declared(self, declared: frozenset[str]) -> None:
        self.declared = declared


def service(broker: _Broker, now: list[float]) -> tuple[Service, _Capture]:
    config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "HEALTH_FILE": "/nonexistent/health"})
    found = Service(config, card=_Card(), clock=lambda: now[0])  # type: ignore[arg-type]
    capture = _Capture()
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
        for change in s._tracker.tick(now[0] + 540):
            await s._publish_change(change)
        self.assertEqual(broker.last(f"{client_base}/state"), "not_home")
        self.assertEqual(json.loads(broker.last(f"{client_base}/attributes") or "{}")["last_seen_ts"], now[0] + 240)
        for change in s._tracker.tick(now[0] + 240 + 7 * 86_400):
            await s._publish_change(change)
        self.assertEqual(broker.last(f"{client_base}/attributes"), "")
        self.assertEqual(broker.last(f"homeassistant/device_tracker/hnc_listener_{LISTENER}/client_02005e100001/config"), "")

    async def test_restore_takes_back_the_last_run(self) -> None:
        now = [10_000.0]
        retained = [
            (f"{BASE}/bssids/1", "02005e000001"),
            (f"{BASE}/bssids/3", "garbage"),
            (f"{BASE}/client/02005e100001/state", "home"),
            (f"{BASE}/client/02005e100001/attributes", json.dumps({"bssid": AP_5, "frequency": 5240, "last_seen_ts": 100})),
            (f"{BASE}/client/02005e100002/attributes", json.dumps({"bssid": AP_5, "frequency": 5240, "last_seen_ts": 9_990})),
            (f"{BASE}/client/02005e100002/state", "not_home"),
            (f"{BASE}/client/zzzz/attributes", "{}"),
            (f"{BASE}/radio/02005e000002/attributes", json.dumps({"frequency": 2462})),
            (f"{BASE}/radio/02005e000001/attributes", "not json"),
        ]
        broker = _Broker(retained)
        s, capture = service(broker, now)
        removals = await s._restore(broker)  # type: ignore[arg-type]
        self.assertEqual(capture.declared, frozenset({AP_5}))
        self.assertTrue(s._tracker.clients[CLIENT].home, "left present, it stays present whatever the age of its attributes")
        self.assertFalse(s._tracker.clients["02:00:5e:10:00:02"].home, "left away, it stays away")
        # The radio kept for a BSSID no longer declared is removed from the broker.
        self.assertEqual([(c.key, c.action.value) for c in removals], [(AP_24, "remove")])
        self.assertEqual(broker.subscribed, [])

    async def test_nothing_is_published_without_a_broker(self) -> None:
        broker, now = _Broker(), [1000.0]
        s, _ = service(broker, now)
        s._client = None
        await s._set_slot(1, "02005e000001")
        self.assertEqual(broker.published, [])


if __name__ == "__main__":
    unittest.main()
