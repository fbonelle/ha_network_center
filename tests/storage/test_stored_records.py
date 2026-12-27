"""Records read back from the integration's own stores: decoded field by field, one at a time."""

from __future__ import annotations

from unittest import TestCase

from custom_components.ha_network_center.storage.journal import KINDS
from custom_components.ha_network_center.storage.stored_records import (
    decode_patterns,
    decode_address_state,
    decode_list,
    decode_pending_change,
)

LINE = {"kind": "discovery_run", "change_id": "c1", "occurred_at": "2026-12-20T10:00:00+00:00", "key": "entry", "name": "",
        "sources": ["dhcp"], "count": 41, "facts": {"found": 2}}


class PendingChangeTests(TestCase):
    def test_a_line_as_written_reads_back_whole_with_its_count_and_facts(self):
        record = decode_pending_change(LINE, KINDS)
        self.assertEqual(record, LINE)
        self.assertIsNot(record["facts"], LINE["facts"], "the record never shares a mapping with the stored document")

    def test_a_missing_or_mistyped_field_sets_the_line_aside(self):
        for broken in ({k: v for k, v in LINE.items() if k != "change_id"}, {**LINE, "sources": "dhcp"}, {**LINE, "sources": [3]},
                       {**LINE, "kind": "unknown_kind"}, {**LINE, "count": True}, {**LINE, "count": -1}, {**LINE, "facts": ["found"]},
                       {**LINE, "node": 7}, {**LINE, "occurred_at": 1.5}, {**LINE, "flags": "backbone"}, "line", None):
            self.assertIsNone(decode_pending_change(broken, KINDS), broken)

    def test_a_field_a_later_version_added_is_left_out_and_the_line_kept(self):
        record = decode_pending_change({**LINE, "severity": "high"}, KINDS)
        self.assertEqual(record, LINE)
        optional = decode_pending_change({**LINE, "node": None, "device": None, "before": {"ip": "a"}, "after": None,
                                          "flags": ["backbone"], "field": "band"}, KINDS)
        self.assertEqual((optional["before"], optional["flags"], optional["field"]), ({"ip": "a"}, ["backbone"], "band"))

    def test_a_list_keeps_what_it_can_read_and_counts_the_rest(self):
        self.assertEqual(decode_list([LINE, {"kind": "x"}, LINE], lambda raw: decode_pending_change(raw, KINDS)), ([LINE, LINE], 1))
        self.assertEqual(decode_list(None, lambda raw: raw), ([], 0), "nothing stored is nothing to set aside")
        self.assertEqual(decode_list({"a": 1}, lambda raw: raw), ([], 1), "a document of the wrong shape is set aside whole")


class PatternTests(TestCase):
    """What the daily search for recurring patterns kept, read back field by field."""

    LINE = {"kind": "recurring_latency", "facts": {"change_id": "c1", "occurred_at": "2026-12-27T08:05:00+00:00", "key": "demo", "node": None,
                                                 "name": "Home Assistant", "sources": ["sensor.latency"], "after": "16:00–20:00 · 2026-12-25"}}
    KEPT = {"day": "2026-12-27", "keys": ["latency/16"], "limits": [3, 2.0, 30], "pending": [LINE]}

    def test_what_was_written_reads_back_as_it_was_and_shares_nothing(self):
        read, rejected = decode_patterns(self.KEPT)
        self.assertEqual((read, rejected), (self.KEPT, 0))
        self.assertIsNot(read["pending"][0]["facts"], self.LINE["facts"])
        self.assertEqual(decode_patterns(None), ({}, 0), "nothing kept yet")
        self.assertEqual(decode_patterns({}), ({"pending": []}, 0))
        self.assertEqual(decode_patterns({"day": "2026-12-27", "keys": []}), ({"day": "2026-12-27", "keys": [], "pending": []}, 0),
                         "a file of a version that kept no thresholds")

    def test_a_line_that_cannot_be_written_is_set_aside_alone(self):
        sound = {"kind": "recurring_wan", "facts": {**self.LINE["facts"], "change_id": "c2"}}
        damaged = ("x", None, 5, {}, {"kind": "recurring_latency"}, {"kind": "recurring_latency", "facts": []}, {"kind": "ip_changed", "facts": self.LINE["facts"]},
                   {"kind": ["recurring_latency"], "facts": self.LINE["facts"]}, {**self.LINE, "facts": {**self.LINE["facts"], "sources": "sensor.latency"}},
                   {**self.LINE, "facts": {key: value for key, value in self.LINE["facts"].items() if key != "name"}},
                   {**self.LINE, "facts": {**self.LINE["facts"], "count": "many"}})
        read, rejected = decode_patterns({**self.KEPT, "pending": [*damaged, sound]})
        self.assertEqual((read["pending"], rejected), ([sound], len(damaged)), "the line behind them still leaves")
        # A field a later version added is left out, and the line kept: the Journal is told what this version knows.
        later = {"kind": "recurring_lan", "later": 1, "facts": {**self.LINE["facts"], "severity": "high", "kind": "other"}}
        self.assertEqual(decode_patterns({"pending": [later]}), ({"pending": [{"kind": "recurring_lan", "facts": self.LINE["facts"]}]}, 0))
        self.assertEqual(decode_patterns({"pending": "all of them"}), ({"pending": []}, 1))

    def test_a_day_patterns_or_thresholds_that_cannot_be_read_leave_nothing_to_compare_with(self):
        self.assertEqual(decode_patterns({**self.KEPT, "day": 20261227}), ({key: value for key, value in self.KEPT.items() if key != "day"}, 1))
        for field, value in (("keys", "latency/16"), ("keys", [16]), ("limits", "3"), ("limits", [3, "2", 30]), ("limits", [10 ** 400]), ("limits", [float("nan")])):
            read, rejected = decode_patterns({**self.KEPT, field: value})
            self.assertEqual((read["keys"], read["limits"], read["pending"], rejected), ([], [], [self.LINE], 1), (field, value))
        for whole in ("damaged", 3, [self.KEPT]):
            self.assertEqual(decode_patterns(whole), ({}, 1))


class AddressStateTests(TestCase):
    """The facts the address readings keep per equipment, read back one by one."""

    VALID = {"ip": "192.0.2.5", "ip_source": None, "ip_at": 100.0, "gave": ["arp"], "known_since": 50, "seen_at": 90.5,
             "gap": {"source": "tplink_router", "since": 60.0}, "trackers": ["device_tracker.synthetic"],
             "hostname": "synthetic-printer", "reverse_name": "printer", "reverse_at": 70, "snmp_description": "Synthetic",
             "probe_name": {"value": "printer", "source": "mdns"}, "manufacturer": {"value": "Example", "source": "oui"},
             "model": {"value": "X1", "source": "registry"},
             "backbone_change": {"at": 80.0, "before": "192.0.2.4", "after": "192.0.2.5"},
             "fixed_change": {"at": 81, "before": "192.0.2.3", "after": "192.0.2.5"},
             "identity_pending": {"before": "Example X1", "value": "Example X2", "since": 95.0, "sources": ["registry"]},
             "told_day": {"day": 20442, "count": 3}}

    def test_a_valid_state_is_read_as_written_and_shares_nothing(self):
        state, rejected = decode_address_state(self.VALID)
        self.assertEqual((state, rejected), (self.VALID, 0))
        self.assertIsNot(state["gave"], self.VALID["gave"])
        self.assertIsNot(state["gap"], self.VALID["gap"])

    def test_each_damaged_fact_is_set_aside_alone(self):
        damaged = {**self.VALID, "backbone_change": {"at": "yesterday", "before": "192.0.2.4", "after": "192.0.2.5"},
                   "gap": {"source": "tplink_router", "since": float("nan")}, "seen_at": True, "gave": "arp",
                   "manufacturer": {"value": "Example"}, "fixed_change": {"at": 81, "before": "192.0.2.3"}}
        state, rejected = decode_address_state(damaged)
        self.assertEqual(rejected, 6)
        self.assertEqual(set(self.VALID) - set(state),
                         {"backbone_change", "gap", "seen_at", "gave", "manufacturer", "fixed_change"})
        self.assertEqual(state["ip"], "192.0.2.5", "the address stays with its equipment")

    def test_a_whole_number_too_large_to_compute_with_is_set_aside_like_any_damaged_fact(self):
        # JSON writes such a number like any other, and checking that it is finite raised.
        huge = 10**400
        damaged = {**self.VALID, "ip_at": huge, "known_since": -huge, "gap": {"source": "arp", "since": huge},
                   "backbone_change": {"at": huge, "before": "192.0.2.4", "after": "192.0.2.5"}}
        state, rejected = decode_address_state(damaged)
        self.assertEqual(rejected, 4)
        self.assertEqual(set(self.VALID) - set(state), {"ip_at", "known_since", "gap", "backbone_change"})
        self.assertEqual(state["ip"], "192.0.2.5", "the address stays with its equipment")

    def test_an_identity_that_waits_and_the_count_of_the_day_are_read_field_by_field(self):
        state, _ = decode_address_state(self.VALID)
        self.assertIsNot(state["identity_pending"]["sources"], self.VALID["identity_pending"]["sources"])
        for damaged in ({"before": "Example X1", "value": "Example X2", "since": "soon", "sources": ["registry"]},
                        {"before": "Example X1", "value": "Example X2", "since": 95.0, "sources": "registry"},
                        {"before": None, "value": "Example X2", "since": 95.0, "sources": []}, {"value": "Example X2"}, "text"):
            state, rejected = decode_address_state({**self.VALID, "identity_pending": damaged})
            self.assertEqual((rejected, "identity_pending" in state, state["model"]), (1, False, self.VALID["model"]), damaged)
        for damaged in ({"day": 20442, "count": -1}, {"day": 20442.5, "count": 1}, {"day": 20442, "count": True},
                        {"day": 10**400, "count": 1}, {"day": 20442}, [20442, 1]):
            state, rejected = decode_address_state({**self.VALID, "told_day": damaged})
            self.assertEqual((rejected, "told_day" in state), (1, False), damaged)

    def test_unknown_facts_and_extra_fields_are_left_out_without_being_counted(self):
        state, rejected = decode_address_state({"ip": "192.0.2.5", "later": 1,
                                                "gap": {"source": "arp", "since": 1, "extra": 2}})
        self.assertEqual((state, rejected), ({"ip": "192.0.2.5", "gap": {"source": "arp", "since": 1}}, 0))

    def test_a_state_that_is_not_a_mapping_is_set_aside_whole(self):
        self.assertEqual(decode_address_state(["192.0.2.5"]), (None, 1))


class RestoreTests(TestCase):
    def test_the_discovery_lines_waiting_at_a_restart_keep_their_count_and_facts(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, MagicMock

        from custom_components.ha_network_center.runtime.inventory_monitor import InventoryMonitor

        monitor = InventoryMonitor.__new__(InventoryMonitor)
        monitor.store = SimpleNamespace(async_load=AsyncMock(return_value={
            "seen": [], "last": "2026-12-20T10:00:00+00:00", "count": 0,
            "pending": [LINE, {**LINE, "change_id": "c2", "sources": None}, {**LINE, "change_id": "c3", "future": 1}]}))
        monitor.pending, monitor.outputs, monitor.addresses = [], [], {}
        monitor.writes = MagicMock()
        with self.assertLogs("custom_components.ha_network_center.runtime.inventory_monitor", "WARNING") as logs:
            asyncio.run(InventoryMonitor.restore(monitor))
        self.assertEqual([item["change_id"] for item in monitor.pending], ["c1", "c3"])
        self.assertEqual(monitor.pending[0]["facts"], {"found": 2}, "a manual discovery keeps its figures across a restart")
        self.assertIn("count=1", logs.output[0])

    def test_a_damaged_output_of_the_discovery_is_set_aside_alone(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, MagicMock

        from custom_components.ha_network_center.runtime.inventory_monitor import InventoryMonitor

        told = {"kind": "notification", "id": "n", "phase": "ready", "names": ["a"]}
        event = {"kind": "device_discovered", "id": "e", "key": "k", "name": "a", "sources": ["arp"], "node_id": None}
        damaged = [{**record, field: value} for record in (told, event) for field in record for value in ([1], {"a": 1}, 5, True)
                   if (record, field) != (event, "node_id")]
        monitor = InventoryMonitor.__new__(InventoryMonitor)
        monitor.store = SimpleNamespace(async_load=AsyncMock(return_value={
            "seen": [], "last": "2026-12-20T10:00:00+00:00", "count": 0, "outputs": [*damaged, told, event]}))
        monitor.pending, monitor.outputs, monitor.addresses = [], [], {}
        monitor.writes = MagicMock()
        with self.assertLogs("custom_components.ha_network_center.runtime.inventory_monitor", "WARNING") as logs:
            asyncio.run(InventoryMonitor.restore(monitor))
        self.assertEqual(monitor.outputs, [told, event])
        self.assertIn(f"count={len(damaged)}", logs.output[0])

    def test_an_address_reading_that_failed_keeps_its_line_across_a_restart(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, MagicMock

        from custom_components.ha_network_center.addresses.monitor import AddressMonitor
        from custom_components.ha_network_center.storage.run_log import failure_line

        failed = failure_line("entry", "addresses", "arp", "OSError", True)
        monitor = AddressMonitor.__new__(AddressMonitor)
        monitor.store = SimpleNamespace(async_load=AsyncMock(return_value={"pending": [failed]}))
        monitor.probes, monitor.nodes, monitor.pending, monitor.reverse_counts = MagicMock(), {}, [], None
        monitor.writes = MagicMock()
        asyncio.run(AddressMonitor.restore(monitor))
        self.assertEqual([item["kind"] for item in monitor.pending], ["discovery_failed"],
                         "a failure waiting to be written at a restart is written after it")
