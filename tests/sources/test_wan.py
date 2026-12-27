"""Validate WAN and power observations without external network access."""

import unittest
from datetime import UTC, datetime
from types import SimpleNamespace

from custom_components.ha_network_center.sources.measurements import measurement
from custom_components.ha_network_center.sources.wan import read_wan, wan_entities


def state(value, *, domain="sensor", age=0, **attributes):
    return SimpleNamespace(
        state=value, domain=domain, attributes=attributes,
        last_reported=datetime.fromtimestamp(1000 - age, UTC),
    )


class WanTests(unittest.TestCase):
    def test_defaults_and_expiration(self):
        report = read_wan({}, {}, 1000)
        self.assertEqual(report["status"], "not_configured")
        self.assertEqual(report["metrics"], {})
        settings = {"wan_connectivity_entity": "binary_sensor.wan", "wan_connectivity_max_age": 100}
        states = {"binary_sensor.wan": state("off", domain="binary_sensor", age=100, device_class="connectivity")}
        self.assertEqual(read_wan(states, settings, 1000)["quality"]["connectivity"], "stale")
        self.assertEqual(read_wan(states, settings, 999)["status"], "offline")

    def test_a_connectivity_sensor_that_publishes_on_change_holds_while_it_is_available(self):
        settings = {"wan_connectivity_entity": "binary_sensor.wan", "wan_connectivity_max_age": 300}

        class States(dict):
            pushed: str | None = "local"

            def publishes_on_change(self, entity_id):
                return self.pushed

        for value, status in (("on", "online"), ("off", "offline")):
            with self.subTest(value=value):
                states = States({"binary_sensor.wan": state(value, domain="binary_sensor", age=3 * 3600, device_class="connectivity")})
                self.assertEqual(read_wan(states, settings, 1000)["status"], status, "written once, hours ago: it still holds")
                states.pushed = "cloud"
                self.assertEqual(read_wan(states, settings, 1000)["status"], status)
                states.pushed = None
                report = read_wan(states, settings, 1000)
                self.assertEqual((report["status"], report["quality"]["connectivity"]), ("unknown", "stale"), "read on a schedule, it is old")
        gone = States({"binary_sensor.wan": state("unavailable", domain="binary_sensor", age=10, device_class="connectivity")})
        self.assertEqual(read_wan(gone, settings, 1000)["status"], "unknown", "unavailable, it says nothing")

    def test_report_keeps_valid_zero_and_converts_units(self):
        report = read_wan({
            "sensor.download": state("10", unit_of_measurement="MB/s"),
            "sensor.upload": state("0", unit_of_measurement="kbit/s"),
            "sensor.latency": state("0.023", unit_of_measurement="s"),
        }, {
            "wan_download_entity": "sensor.download", "wan_upload_entity": "sensor.upload",
            "wan_latency_entity": "sensor.latency",
        }, 1000)
        self.assertEqual(report["metrics"]["download"], {"value": 80, "unit": "Mbit/s"})
        self.assertEqual(report["metrics"]["upload"]["value"], 0)
        self.assertEqual(report["metrics"]["latency"], {"value": 23, "unit": "ms"})

    def test_a_latency_of_five_seconds_or_more_is_a_failed_measurement(self):
        # A probe that timed out reports its wait: 30 min is no round trip, nor is 5 s and its usual few milliseconds.
        settings = {"wan_latency_entity": "sensor.latency"}
        for waited in ("1800000", "5032"):
            failed = read_wan({"sensor.latency": state(waited, unit_of_measurement="ms")}, settings, 1000)
            self.assertEqual(failed["quality"]["latency"], "failed_measurement", waited)
            self.assertNotIn("latency", failed["metrics"])
        self.assertEqual(measurement(state("4.999", unit_of_measurement="s"), "latency", 1000, 300), (4_999, "observed"))
        self.assertEqual(measurement(state("5", unit_of_measurement="s"), "latency", 1000, 300), (None, "failed_measurement"))

    def test_missing_unavailable_restored_or_incompatible_are_not_zero(self):
        for value, reason in (
            (None, "missing"),
            (state("unavailable"), "unavailable"),
            (state("10", restored=True, unit_of_measurement="W"), "restored"),
            (state("10", unit_of_measurement="kWh"), "incompatible_unit"),
            (state("nan", unit_of_measurement="W"), "invalid_value"),
            (state("-10", unit_of_measurement="W"), "invalid_value"),
        ):
            with self.subTest(reason=reason):
                self.assertEqual(measurement(value, "power", 1000, 300), (None, reason))

    def test_access_type_and_line_entities(self):
        settings = {"wan_connectivity_entity": "binary_sensor.wan",
                    "wan_line_entities": ["sensor.fibre_rx", "sensor.fibre_tx"]}
        states = {"binary_sensor.wan": state("on", domain="binary_sensor", device_class="connectivity", link_type=" XGS-PON ")}
        report = read_wan(states, settings, 1000)
        self.assertEqual(report["access"], "xgs-pon")
        self.assertEqual(report["line_entities"], ["sensor.fibre_rx", "sensor.fibre_tx"])
        self.assertEqual(wan_entities(settings), {"binary_sensor.wan", "sensor.fibre_rx", "sensor.fibre_tx"})
        for value in (None, 7, "", "   "):
            with self.subTest(value=value):
                states["binary_sensor.wan"] = state("on", domain="binary_sensor", device_class="connectivity", link_type=value)
                self.assertIsNone(read_wan(states, settings, 1000)["access"])
        self.assertIsNone(read_wan({}, {}, 1000)["access"])
        self.assertEqual(read_wan({}, {}, 1000)["line_entities"], [])
