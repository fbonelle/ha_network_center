"""The settings of the container: what each variable gives, and what is refused by its name alone."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hnc_agent.core.config import ConfigError, load


class Settings(unittest.TestCase):
    def test_defaults(self) -> None:
        config = load({"WIFI_INTERFACE": "wl0", "MQTT_HOST": "broker.test"})
        wifi = config.wifi
        assert wifi is not None
        self.assertEqual((config.broker.port, wifi.away_after, wifi.forget_after, wifi.dwell), (1883, 900.0, 604_800.0, 1.0))
        self.assertFalse(config.broker.tls)

    def test_password_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            secret = Path(folder) / "password"
            secret.write_text("synthetic\n", encoding="utf-8")
            config = load({"WIFI_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "MQTT_PASSWORD_FILE": str(secret)})
        self.assertEqual(config.broker.password, "synthetic")

    def test_a_password_keeps_its_spaces(self) -> None:
        base = {"WIFI_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}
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
        base = {"WIFI_INTERFACE": "wl0", "MQTT_HOST": "broker.test"}
        for written, read in (("pt-BR", "pt-BR"), ("pt-br", "pt-BR"), ("UK", "uk"), ("", "en")):
            with self.subTest(written=written):
                self.assertEqual(load({**base, "AGENT_LANGUAGE": written}).language, read)

    def test_refusals_name_the_variable_only(self) -> None:
        cases = {
            "MQTT_HOST": {"WIFI_INTERFACE": "wl0"},
            "WIFI_INTERFACE": {"WIFI_INTERFACE": "not an interface", "MQTT_HOST": "broker.test"},
            "AGENT_ID": {"AGENT_ID": "02:00:5E:00:00:01", "MQTT_HOST": "broker.test"},
            "AGENT_NAME": {"AGENT_NAME": "x" * 65, "MQTT_HOST": "broker.test"},
            "DISCOVERY_PREFIX": {"WIFI_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "DISCOVERY_PREFIX": "a/#"},
            "MQTT_PORT": {"WIFI_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "MQTT_PORT": "70000"},
            "AGENT_LANGUAGE": {"WIFI_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "AGENT_LANGUAGE": "xx"},
            "MQTT_PASSWORD_FILE": {"WIFI_INTERFACE": "wl0", "MQTT_HOST": "broker.test", "MQTT_PASSWORD_FILE": "/nonexistent/x"},
        }
        for variable, env in cases.items():
            with self.subTest(variable=variable), self.assertRaises(ConfigError) as caught:
                load(env)
            self.assertIn(variable, str(caught.exception))
            self.assertNotIn("70000", str(caught.exception))

    def test_without_a_card_the_agent_has_nothing_to_listen_with(self) -> None:
        self.assertIsNone(load({"MQTT_HOST": "broker.test"}).wifi, "listening is optional")


if __name__ == "__main__":
    unittest.main()

    def test_a_key_makes_the_connection_direct(self) -> None:
        key = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"
        config = load({"AGENT_KEY": key, "MQTT_HOST": "broker.test"})
        assert config.direct is not None
        self.assertEqual((config.direct.port, config.direct.key, config.broker), (28_473, bytes(range(32)), None), "the broker is not used then")
        self.assertNotIn("key", repr(config.direct), "a key is never written")
        with tempfile.TemporaryDirectory() as folder:
            secret = Path(folder) / "key"
            secret.write_text(f" {key} \n", encoding="utf-8")
            config = load({"AGENT_KEY_FILE": str(secret), "AGENT_PORT": "30000"})
        assert config.direct is not None
        self.assertEqual((config.direct.port, config.direct.key), (30_000, bytes(range(32))))

    def test_a_key_that_is_none_is_refused_without_being_quoted(self) -> None:
        for given in ({"AGENT_KEY": "secret"}, {"AGENT_KEY": "A" * 44}, {"AGENT_KEY_FILE": "/nonexistent/key"},
                      {"AGENT_KEY": "A" * 43, "AGENT_KEY_FILE": "/x"}, {"AGENT_KEY": "A" * 43, "AGENT_PORT": "0"}, {}):
            with self.subTest(given=sorted(given)), self.assertRaises(ConfigError) as refused:
                load(given)
            self.assertNotIn("secret", str(refused.exception))
        self.assertIn("AGENT_KEY for a direct connection", str(refused.exception))
