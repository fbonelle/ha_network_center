"""The discovery payloads of the Wi-Fi listener, checked against Home Assistant's own MQTT schemas.

The listener is tested on its own (``listener/tests``), without Home Assistant. Here its
contract is loaded beside the exact Core the integration is qualified on, so that a payload
Home Assistant would refuse, or an option it no longer knows, fails a test.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest import TestCase

from homeassistant.components.mqtt import device_tracker, select, sensor, text

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "listener" / "src"))
from hnc_listener.contract import STATES, Contract  # noqa: E402
from hnc_listener.strings import LANGUAGES  # noqa: E402

LISTENER = "02005e00ff01"
RADIO, CLIENT = "02:00:5e:00:00:01", "02:00:5e:10:00:01"
SCHEMAS = {"sensor": sensor.DISCOVERY_SCHEMA, "text": text.DISCOVERY_SCHEMA, "device_tracker": device_tracker.DISCOVERY_SCHEMA,
           "select": select.DISCOVERY_SCHEMA}


def payloads(language: str) -> list[tuple[str, str]]:
    contract = Contract(LISTENER, "", language, "Wi-Fi listener (Docker)")
    return [contract.info_config(), *contract.health_configs(), contract.follow_config(), contract.log_level_config(), contract.analysis_config(),
            *contract.slot_configs(),
            contract.client_config(CLIENT), contract.radio_config(RADIO), *contract.radio_measure_configs(RADIO)]


class DiscoveryTests(TestCase):
    def validated(self, topic: str, payload: str) -> dict:
        component = topic.split("/")[1]
        # The origin belongs to the discovery message, not to the entity; a template is checked
        # by a running Home Assistant only, so the listener's two forms are compared as text below.
        config = {key: value for key, value in json.loads(payload).items() if key != "origin" and not key.endswith("_template")}
        return SCHEMAS[component]({**config, "platform": "mqtt"})

    def test_home_assistant_accepts_every_discovery_payload_in_every_language(self):
        for language in LANGUAGES:
            for topic, payload in payloads(language):
                with self.subTest(language=language, topic=topic):
                    config = self.validated(topic, payload)
                    component, _node, object_id = topic.split("/")[1:4]
                    self.assertEqual(config["default_entity_id"], f"{component}.hnc_listener_{LISTENER}_{object_id}",
                                     "an English identifier, the same in every language")
                    self.assertEqual(config["unique_id"], f"hnc_listener_{LISTENER}_{object_id}")
                    self.assertTrue(config["name"])

    def test_measures_are_sensors_with_a_state_class_and_the_state_names_its_options(self):
        found = {topic.split("/")[3]: self.validated(topic, payload) for topic, payload in payloads("en")}
        compact = RADIO.replace(":", "")
        self.assertEqual((found["status"]["device_class"], found["status"]["options"]), ("enum", list(STATES)))
        self.assertEqual(found[f"radio_{compact}_stations"]["state_class"], "measurement")
        self.assertEqual((found[f"radio_{compact}_utilization"]["state_class"], found[f"radio_{compact}_utilization"]["unit_of_measurement"]),
                         ("measurement", "%"))
        self.assertNotIn("state_class", found[f"radio_{compact}"], "a channel is no measurement")
        signal = found[f"radio_{compact}_signal"]
        self.assertEqual((signal["device_class"], signal["unit_of_measurement"], signal["state_class"]), ("signal_strength", "dBm", "measurement"))
        for leaf in ("frames", "dropped", "clients"):
            self.assertEqual(found[leaf]["state_class"], "measurement", leaf)

    def test_templates_read_the_fields_the_measures_publish(self):
        templates = {topic.split("/")[3]: json.loads(payload).get("value_template") for topic, payload in payloads("en")}
        compact = RADIO.replace(":", "")
        self.assertEqual((templates["status"], templates[f"radio_{compact}_stations"], templates[f"radio_{compact}_utilization"]),
                         ("{{ value_json.state }}", "{{ value_json.stations }}", "{{ value_json.utilization }}"))
        self.assertEqual((templates[f"radio_{compact}_signal"], templates["frames"], templates["dropped"], templates["clients"]),
                         ("{{ value_json.signal }}", "{{ value_json.frames_per_minute }}", "{{ value_json.dropped_per_minute }}",
                          "{{ value_json.clients }}"))
