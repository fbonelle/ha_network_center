"""Thresholds an administrator may change: defaults, ranges, coherent pairs, storage and backup."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock
from uuid import UUID

import probatio as vol
from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.panel import declaration_commands, settings_commands
from custom_components.ha_network_center.const import REFUSED_PROPOSALS
from custom_components.ha_network_center.model.thresholds import (
    AVAILABILITY_FAIR_PERCENT, AVAILABILITY_GOOD_PERCENT, BURST_MIN_CLIENTS, DEFAULTS, LATENCY_FAILED_MS, ORDERED,
    RECURRING_LATENCY_FACTOR, RESPONSE_FAST_MS, RESPONSE_SLOW_MS, SIGNAL_FAIR_DBM, SIGNAL_GOOD_DBM, SPEC, THRESHOLDS,
    catalogue, changed, refusal, resolve, updated,
)
from custom_components.ha_network_center.panel.backup import backup_thresholds, restored_options

NODE = str(UUID(int=1))


# The catalogue the browser fixtures answer the panel with: written from the backend's, never by hand.
FIXTURE = Path(__file__).resolve().parents[2] / "frontend" / "tests" / "threshold-catalogue.js"


def fixture_source() -> str:
    """The script the browser fixtures load: the catalogue and the ordered pairs, as the backend describes them."""
    return ("// Written from custom_components/ha_network_center/model/thresholds.py by tests/test_thresholds.py\n"
            "// (UPDATE_FIXTURES=1 writes it again): the fixtures answer the panel with the backend's own catalogue.\n"
            f"window.thresholdCatalogue = {json.dumps(catalogue(), indent=1)};\n"
            f"window.thresholdOrdered = {json.dumps([list(pair) for pair in ORDERED])};\n")


class ThresholdTests(unittest.TestCase):
    def test_the_browser_fixtures_answer_with_the_backend_catalogue(self):
        if os.environ.get("UPDATE_FIXTURES"):
            FIXTURE.write_text(fixture_source(), encoding="utf-8")
        self.assertEqual(FIXTURE.read_text(encoding="utf-8"), fixture_source(),
                         "frontend/tests/threshold-catalogue.js is out of date: run this test with UPDATE_FIXTURES=1")

    def test_every_default_is_in_its_range_and_the_defaults_are_coherent(self):
        for key, spec in SPEC.items():
            with self.subTest(key=key):
                self.assertTrue(spec.low <= spec.default <= spec.high)
        self.assertIsNone(refusal(DEFAULTS))
        self.assertEqual(resolve(None), dict(DEFAULTS))
        self.assertEqual(set(catalogue()), set(SPEC))
        self.assertEqual(catalogue()[SIGNAL_GOOD_DBM], {"default": -60, "min": -90, "max": -30, "decimals": 0})
        for lower, higher in ORDERED:
            self.assertIn(lower, SPEC)
            self.assertIn(higher, SPEC)

    def test_a_stored_value_out_of_range_or_of_the_wrong_kind_falls_back_to_its_default(self):
        stored = {SIGNAL_GOOD_DBM: -55, BURST_MIN_CLIENTS: 1, RESPONSE_FAST_MS: "20", LATENCY_FAILED_MS: True,
                  AVAILABILITY_GOOD_PERCENT: 99.95, "unknown": 3, RECURRING_LATENCY_FACTOR: float("nan"), RESPONSE_SLOW_MS: 150.5}
        values = resolve(stored)
        self.assertEqual(values[SIGNAL_GOOD_DBM], -55)
        self.assertEqual(values[AVAILABILITY_GOOD_PERCENT], 100.0, "one decimal is kept")
        for key in (BURST_MIN_CLIENTS, RESPONSE_FAST_MS, LATENCY_FAILED_MS, RECURRING_LATENCY_FACTOR, RESPONSE_SLOW_MS):
            self.assertEqual(values[key], DEFAULTS[key], key)
        self.assertNotIn("unknown", values)
        self.assertEqual(resolve("damaged"), dict(DEFAULTS))

    def test_a_stored_pair_that_contradicts_itself_falls_back_to_its_defaults(self):
        values = resolve({SIGNAL_GOOD_DBM: -80, SIGNAL_FAIR_DBM: -75, RESPONSE_FAST_MS: 50})
        self.assertEqual((values[SIGNAL_GOOD_DBM], values[SIGNAL_FAIR_DBM]), (DEFAULTS[SIGNAL_GOOD_DBM], DEFAULTS[SIGNAL_FAIR_DBM]))
        self.assertEqual(values[RESPONSE_FAST_MS], 50, "the other thresholds keep their value")
        # Two pairs share a value: restoring one may not break the other.
        self.assertIsNone(refusal(resolve({RESPONSE_SLOW_MS: 4000, LATENCY_FAILED_MS: 500, RESPONSE_FAST_MS: 900})))

    def test_changes_are_applied_all_or_none_and_only_what_differs_is_stored(self):
        stored, reason = updated({}, {SIGNAL_GOOD_DBM: -55, RESPONSE_SLOW_MS: 100})
        self.assertEqual((stored, reason), ({SIGNAL_GOOD_DBM: -55}, None), "a value equal to its default is not stored")
        stored, reason = updated(stored, {SIGNAL_GOOD_DBM: None, AVAILABILITY_GOOD_PERCENT: 99.9})
        self.assertEqual((stored, reason), ({AVAILABILITY_GOOD_PERCENT: 99.9}, None), "null restores a default")
        self.assertEqual(updated({}, {"colour": 3}), (None, "unknown:colour"))
        self.assertEqual(updated({}, {BURST_MIN_CLIENTS: 1}), (None, f"range:{BURST_MIN_CLIENTS}"))
        self.assertEqual(updated({}, {BURST_MIN_CLIENTS: 2.5}), (None, f"range:{BURST_MIN_CLIENTS}"), "a count is whole")
        self.assertEqual(updated({}, {SIGNAL_GOOD_DBM: -72}), (None, f"order:{SIGNAL_FAIR_DBM}:{SIGNAL_GOOD_DBM}"))
        self.assertEqual(updated({}, {RESPONSE_FAST_MS: 100}), (None, f"order:{RESPONSE_FAST_MS}:{RESPONSE_SLOW_MS}"))
        self.assertEqual(updated({}, {AVAILABILITY_FAIR_PERCENT: 99}),
                         (None, f"order:{AVAILABILITY_FAIR_PERCENT}:{AVAILABILITY_GOOD_PERCENT}"))
        self.assertEqual(updated({}, {LATENCY_FAILED_MS: 500, RESPONSE_SLOW_MS: 600}),
                         (None, f"order:{RESPONSE_SLOW_MS}:{LATENCY_FAILED_MS}"))
        self.assertEqual(changed({**DEFAULTS, BURST_MIN_CLIENTS: 5}), {BURST_MIN_CLIENTS: 5})

    def test_a_backup_carries_the_changed_thresholds_and_an_older_one_keeps_the_current_ones(self):
        self.assertEqual(backup_thresholds({SIGNAL_GOOD_DBM: -55}), {SIGNAL_GOOD_DBM: -55})
        self.assertEqual(backup_thresholds({}), {})
        for damaged in ({SIGNAL_GOOD_DBM: -200}, {SIGNAL_GOOD_DBM: None}, {SIGNAL_GOOD_DBM: -72}, {"colour": 1}, [1]):
            with self.subTest(damaged=damaged), self.assertRaises(vol.Invalid):
                backup_thresholds(damaged)
        current = {THRESHOLDS: {SIGNAL_GOOD_DBM: -55}, "status_animations": True}
        self.assertEqual(restored_options(current, {"status_animations": False}, 0),
                         {THRESHOLDS: {SIGNAL_GOOD_DBM: -55}, "status_animations": False})
        self.assertNotIn(THRESHOLDS, restored_options(current, {THRESHOLDS: None}, 0), "a backup that carries them decides")


def entry_with(options=None, nodes=(), **runtime):
    stored = SimpleNamespace(state=ConfigEntryState.LOADED, options=dict(options or {}), data={"nodes": list(nodes)},
                             runtime_data=SimpleNamespace(**runtime), entry_id="entry")
    hass = MagicMock()
    hass.config_entries.async_entries.return_value = [stored]

    def update(entry, options=None, **_):
        entry.options = options

    hass.config_entries.async_update_entry.side_effect = update
    connection = MagicMock()
    connection.user.is_admin = True
    return hass, stored, connection


class ThresholdCommandTests(unittest.TestCase):
    def test_the_form_reads_the_values_with_the_default_and_the_range_of_each(self):
        hass, _entry, connection = entry_with({THRESHOLDS: {SIGNAL_GOOD_DBM: -55}})
        settings_commands.read_thresholds.__wrapped__(hass, connection, {"id": 1})
        result = connection.send_result.call_args.args[1]
        self.assertEqual(result["values"][SIGNAL_GOOD_DBM], -55)
        self.assertEqual(result["values"][SIGNAL_FAIR_DBM], DEFAULTS[SIGNAL_FAIR_DBM])
        self.assertEqual(result["catalogue"][SIGNAL_GOOD_DBM]["default"], -60)
        self.assertIn([SIGNAL_FAIR_DBM, SIGNAL_GOOD_DBM], result["ordered"])

    def test_thresholds_are_saved_all_or_none_and_a_stale_form_is_refused(self):
        hass, entry, connection = entry_with()
        handler = settings_commands.set_thresholds.__wrapped__
        handler(hass, connection, {"id": 1, "values": {SIGNAL_GOOD_DBM: -55.0, RESPONSE_SLOW_MS: 150.0},
                                   "previous": {SIGNAL_GOOD_DBM: -60.0, RESPONSE_SLOW_MS: 100.0}})
        self.assertEqual(entry.options[THRESHOLDS], {SIGNAL_GOOD_DBM: -55, RESPONSE_SLOW_MS: 150})
        self.assertIsInstance(entry.options[THRESHOLDS][SIGNAL_GOOD_DBM], int)
        self.assertEqual(connection.send_result.call_args.args[1]["values"][SIGNAL_GOOD_DBM], -55)
        # Another administrator changed the value meanwhile.
        handler(hass, connection, {"id": 2, "values": {SIGNAL_GOOD_DBM: -50.0}, "previous": {SIGNAL_GOOD_DBM: -60.0}})
        self.assertEqual(connection.send_error.call_args.args[1], "settings_changed")
        # A contradiction refuses the whole set, with its reason.
        handler(hass, connection, {"id": 3, "values": {SIGNAL_GOOD_DBM: -72.0, RESPONSE_SLOW_MS: 200.0},
                                   "previous": {SIGNAL_GOOD_DBM: -55.0, RESPONSE_SLOW_MS: 150.0}})
        self.assertEqual(connection.send_error.call_args.args[1:], ("invalid_thresholds", f"order:{SIGNAL_FAIR_DBM}:{SIGNAL_GOOD_DBM}"))
        self.assertEqual(entry.options[THRESHOLDS][RESPONSE_SLOW_MS], 150)
        # Restoring a default stores nothing for it, and an unchanged set writes nothing.
        handler(hass, connection, {"id": 4, "values": {SIGNAL_GOOD_DBM: None}, "previous": {SIGNAL_GOOD_DBM: -55.0}})
        self.assertEqual(entry.options[THRESHOLDS], {RESPONSE_SLOW_MS: 150})
        writes = hass.config_entries.async_update_entry.call_count
        handler(hass, connection, {"id": 5, "values": {RESPONSE_SLOW_MS: 150.0}, "previous": {RESPONSE_SLOW_MS: 150.0}})
        self.assertEqual(hass.config_entries.async_update_entry.call_count, writes)

    def test_a_refused_wifi_proposal_is_kept_with_its_record_and_can_be_offered_again(self):
        hass, entry, connection = entry_with(nodes=[{"node_id": NODE, "name": "Synthetic access point"}])
        handler = declaration_commands.refuse_wifi_proposal.__wrapped__
        handler(hass, connection, {"id": 1, "node_id": NODE, "ssid": "Synthetic guests", "refused": True})
        handler(hass, connection, {"id": 2, "node_id": NODE, "ssid": "Synthetic", "bssid": "02:00:00:00:00:0a", "refused": True})
        handler(hass, connection, {"id": 3, "node_id": NODE, "ssid": "Synthetic guests", "refused": True})
        self.assertEqual(entry.options[REFUSED_PROPOSALS], [[NODE, "Synthetic", "02:00:00:00:00:0a"], [NODE, "Synthetic guests", None]])
        handler(hass, connection, {"id": 4, "node_id": NODE, "ssid": "Synthetic guests", "refused": False})
        self.assertEqual(entry.options[REFUSED_PROPOSALS], [[NODE, "Synthetic", "02:00:00:00:00:0a"]])
        handler(hass, connection, {"id": 5, "node_id": str(UUID(int=9)), "ssid": "Synthetic", "refused": True})
        self.assertEqual(connection.send_error.call_args.args[1], "not_found")
        # A network name is at most 32 octets, as on a declared radio, and an equipment keeps a bounded list.
        name = dict(declaration_commands.refuse_wifi_proposal._ws_schema.schema)["ssid"]
        self.assertEqual(name("é" * 16), "é" * 16)
        for refused in ("é" * 17, "x" * 33, "", "line\nbreak"):
            with self.subTest(name=refused), self.assertRaises(vol.Invalid):
                name(refused)
        entry.options = {REFUSED_PROPOSALS: [[NODE, f"Synthetic {index}", None] for index in range(declaration_commands.MAX_REFUSALS)]
                         + [[str(UUID(int=2)), "Other", None]]}
        handler(hass, connection, {"id": 6, "node_id": NODE, "ssid": "One more", "refused": True})
        self.assertEqual(connection.send_error.call_args.args[:2], (6, "too_many"))
        self.assertEqual(len(entry.options[REFUSED_PROPOSALS]), declaration_commands.MAX_REFUSALS + 1)
        # Withdrawing a refusal always works, and frees a place.
        handler(hass, connection, {"id": 7, "node_id": NODE, "ssid": "Synthetic 0", "refused": False})
        handler(hass, connection, {"id": 8, "node_id": NODE, "ssid": "One more", "refused": True})
        self.assertIn([NODE, "One more", None], entry.options[REFUSED_PROPOSALS])

    def test_the_history_a_lower_retention_would_remove_is_counted_before_it_is_saved(self):
        journal = SimpleNamespace(would_remove=MagicMock(return_value=7), resolved=[object()] * 12)
        hass, _entry, connection = entry_with(journal=journal)
        settings_commands.retention_preview.__wrapped__(hass, connection, {"id": 1, "incident_retention_days": 3,
                                                                     "incident_history_limit": 50})
        self.assertEqual(connection.send_result.call_args.args[1], {"removed": 7, "kept": 12})
        self.assertEqual(journal.would_remove.call_args.args[1:], (3, 50))


class RuntimeThresholdTests(unittest.TestCase):
    def runtime(self):
        from unittest.mock import patch

        from custom_components.ha_network_center.runtime.coordinator import Runtime
        from custom_components.ha_network_center.model.topology import Topology

        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            runtime = Runtime(MagicMock(), Topology([]), "synthetic-entry", None)
        runtime.request_refresh = MagicMock()
        return runtime

    def test_changed_thresholds_apply_from_the_next_reading_and_assembled_days_are_read_again(self):
        runtime = self.runtime()
        self.assertEqual(runtime.thresholds, dict(DEFAULTS))
        runtime.journal_days[("2026-12-01", None)] = {"entries": []}
        runtime.journal_recent[("today", None)] = (0.0, {})
        runtime.quality_cache[(7, ())] = (0.0, {})
        with self.assertLogs("custom_components.ha_network_center.runtime.option_updates", "INFO") as logs:
            runtime.apply_supervision_options({THRESHOLDS: {BURST_MIN_CLIENTS: 5, SIGNAL_GOOD_DBM: -55}})
        self.assertIn("changed=2", "".join(logs.output))
        self.assertEqual((runtime.thresholds[BURST_MIN_CLIENTS], runtime.attachments.limits[BURST_MIN_CLIENTS]), (5, 5))
        self.assertEqual((runtime.journal_days, runtime.journal_recent, runtime.quality_cache), ({}, {}, {}))
        runtime.request_refresh.assert_called_once_with(None)
        # The same thresholds again change nothing, and a damaged option reads as the defaults.
        runtime.request_refresh.reset_mock()
        runtime.journal_days[("2026-12-01", None)] = {"entries": []}
        runtime.apply_supervision_options({THRESHOLDS: {BURST_MIN_CLIENTS: 5, SIGNAL_GOOD_DBM: -55}})
        runtime.request_refresh.assert_not_called()
        self.assertEqual(len(runtime.journal_days), 1)
        runtime.apply_supervision_options({THRESHOLDS: "damaged"})
        self.assertEqual(runtime.thresholds, dict(DEFAULTS))

    def test_refused_proposals_are_read_from_the_options_and_damaged_ones_are_set_aside(self):
        runtime = self.runtime()
        runtime.apply_supervision_options({REFUSED_PROPOSALS: [[NODE, "Synthetic", None], [NODE, "Guests", "02:00:00:00:00:0a"],
                                                               [NODE, "Short"], "x", [1, "Synthetic", None], [NODE, "Synthetic", 3]]})
        self.assertEqual(runtime.refused_proposals, {(NODE, "Synthetic", None), (NODE, "Guests", "02:00:00:00:00:0a")})
        runtime.request_refresh.assert_called_once_with(None)

    def test_a_changed_time_zone_drops_the_days_kept_assembled(self):
        runtime = self.runtime()
        runtime.journal_days[("2026-12-01", None)] = {"entries": []}
        runtime.quality_cache[(7, ())] = (0.0, {})
        runtime.forget_assembled_days()
        self.assertEqual((runtime.journal_days, runtime.quality_cache), ({}, {}))


if __name__ == "__main__":
    unittest.main()
