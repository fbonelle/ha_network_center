"""The settings of the container: what each variable gives, and what is refused by its name alone."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hnc_agent.core.config import ConfigError, load


class Settings(unittest.TestCase):
    def test_defaults(self) -> None:
        config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"})
        wifi = config.wifi
        assert wifi is not None
        self.assertEqual((config.broker.port, wifi.away_after, wifi.forget_after, wifi.dwell), (1883, 900.0, 604_800.0, 1.0))
        self.assertFalse(config.broker.tls)

    def test_password_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            secret = Path(folder) / "password"
            secret.write_text("synthetic\n", encoding="utf-8")
            config = load({"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "MQTT_PASSWORD_FILE": str(secret)})
        self.assertEqual(config.broker.password, "synthetic")

    def test_a_password_keeps_its_spaces(self) -> None:
        base = {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}
        self.assertEqual(load({**base, "MQTT_PASSWORD": "  synthetic secret "}).broker.password, "  synthetic secret ")
        self.assertIsNone(load({**base, "MQTT_PASSWORD": ""}).broker.password)
        with tempfile.TemporaryDirectory() as folder:
            secret = Path(folder) / "password"
            for written, read in (("  synthetic secret \n", "  synthetic secret "), (" synthetic\r\n", " synthetic"),
                                  ("synthetic", "synthetic"), ("synthetic\n\n", "synthetic\n"), ("\n", None)):
                with self.subTest(written=written):
                    secret.write_bytes(written.encode())
                    self.assertEqual(load({**base, "MQTT_PASSWORD_FILE": str(secret)}).broker.password, read,
                                     "only the line ending after the password is taken off")

    def test_a_language_is_recognised_whatever_its_case(self) -> None:
        base = {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}
        for written, read in (("pt-BR", "pt-BR"), ("pt-br", "pt-BR"), ("UK", "uk"), ("", "en")):
            with self.subTest(written=written):
                self.assertEqual(load({**base, "LISTENER_LANGUAGE": written}).language, read)

    def test_refusals_name_the_variable_only(self) -> None:
        cases = {
            "MQTT_HOST": {"LISTENER_INTERFACE": "wl0"},
            "WIFI_INTERFACE": {"WIFI_INTERFACE": "not an interface", "MQTT_HOST": "broker.test"},
            "AGENT_ID": {"AGENT_ID": "02:00:5E:00:00:01", "MQTT_HOST": "broker.test"},
            "AGENT_NAME": {"AGENT_NAME": "x" * 65, "MQTT_HOST": "broker.test"},
            "DISCOVERY_PREFIX": {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "DISCOVERY_PREFIX": "a/#"},
            "MQTT_PORT": {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "MQTT_PORT": "70000"},
            "AGENT_LANGUAGE": {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "LISTENER_LANGUAGE": "xx"},
            "MQTT_PASSWORD_FILE": {"LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "MQTT_PASSWORD_FILE": "/nonexistent/x"},
        }
        for variable, env in cases.items():
            with self.subTest(variable=variable), self.assertRaises(ConfigError) as caught:
                load(env)
            self.assertIn(variable, str(caught.exception))
            self.assertNotIn("70000", str(caught.exception))

    def test_without_a_card_the_agent_has_nothing_to_listen_with(self) -> None:
        self.assertIsNone(load({"MQTT_HOST": "broker.test"}).wifi, "listening is optional")

    def test_the_variables_of_the_listener_are_still_read(self) -> None:
        former = load({"LISTENER_INTERFACE": "wl0", "LISTENER_NAME": "Cellar", "LISTENER_LANGUAGE": "fr", "MQTT_HOST": "broker.test"})
        now = load({"WIFI_INTERFACE": "wl0", "AGENT_NAME": "Cellar", "AGENT_LANGUAGE": "fr", "MQTT_HOST": "broker.test"})
        self.assertEqual((former.wifi, former.name, former.language), (now.wifi, now.name, now.language))
        self.assertTrue(former.wifi_from_start, "a listener whose image changes goes on listening")
        self.assertFalse(now.wifi_from_start, "a new agent does nothing before it is asked")
        both = load({"WIFI_INTERFACE": "wl1", "LISTENER_INTERFACE": "wl0", "MQTT_HOST": "broker.test"})
        self.assertEqual(both.wifi and both.wifi.interface, "wl1", "the new name wins")


if __name__ == "__main__":
    unittest.main()
