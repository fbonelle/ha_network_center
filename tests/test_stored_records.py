"""Records read back from the integration's own stores: decoded field by field, one at a time."""

from __future__ import annotations

from unittest import TestCase

from custom_components.ha_network_center.event import KINDS
from custom_components.ha_network_center.stored_records import (
    decode_address_state,
    decode_list,
    decode_pending_change,
    decode_queued_alert,
)

LINE = {"kind": "discovery_run", "change_id": "c1", "occurred_at": "2026-12-20T10:00:00+00:00", "key": "entry", "name": "",
        "sources": ["dhcp"], "count": 41, "facts": {"found": 2}}
ABSENCE = {"origin": None, "node": "n1", "elapsed": None, "at": "2026-12-20T10:00:00+00:00", "source": "ping", "minutes": 10,
           "target": "notify.phone", "recovery": False, "quiet": False, "phase": "ready"}
GROUP = {"kind": "group", "target": None, "notification_id": "id", "purpose": "address", "origin": "address", "title": "Router",
         "message": "192.0.2.1 → 192.0.2.2", "at": "2026-12-20T10:00:00+00:00", "phase": "sending"}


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


class QueuedAlertTests(TestCase):
    def test_both_kinds_of_notification_read_back_as_written(self):
        self.assertEqual(decode_queued_alert(ABSENCE, {"n1"}), ABSENCE)
        self.assertEqual(decode_queued_alert(GROUP, ()), GROUP)
        self.assertEqual(decode_queued_alert({**ABSENCE, "elapsed": 3600.5, "failures": 2}, {"n1"})["failures"], 2)

    def test_an_absence_alert_needs_its_equipment_and_fields_of_the_right_type(self):
        for broken in ({**ABSENCE, "node": "gone"}, {**ABSENCE, "minutes": "10"}, {**ABSENCE, "minutes": True},
                       {**ABSENCE, "elapsed": "1h"}, {**ABSENCE, "elapsed": float("nan")}, {**ABSENCE, "phase": "sent"},
                       {**ABSENCE, "phase": ["ready"]}, {**ABSENCE, "phase": {}}, {**ABSENCE, "node": ["n1"]}, {**GROUP, "kind": ["group"]},
                       {**ABSENCE, "recovery": "yes"}, {**ABSENCE, "target": 3}, {**ABSENCE, "failures": "2"},
                       {k: v for k, v in ABSENCE.items() if k != "source"}):
            self.assertIsNone(decode_queued_alert(broken, {"n1"}), broken)

    def test_a_rule_notification_needs_its_text_and_a_known_purpose(self):
        for broken in ({**GROUP, "title": None}, {**GROUP, "purpose": "sms"}, {**GROUP, "origin": 4},
                       {k: v for k, v in GROUP.items() if k != "message"}):
            self.assertIsNone(decode_queued_alert(broken, ()), broken)
        older = {k: v for k, v in GROUP.items() if k not in ("purpose", "origin")}
        self.assertEqual(decode_queued_alert(older, ()), older, "a notification queued by an earlier version is still sent")

    def test_a_field_a_later_version_added_is_left_out_and_the_alert_kept(self):
        self.assertEqual(decode_queued_alert({**ABSENCE, "channel": "push"}, {"n1"}), ABSENCE)
        self.assertEqual(decode_queued_alert({**GROUP, "channel": "push"}, ()), GROUP)


class AddressStateTests(TestCase):
    """The facts the address readings keep per equipment, read back one by one."""

    VALID = {"ip": "192.0.2.5", "ip_source": None, "ip_at": 100.0, "gave": ["arp"], "known_since": 50, "seen_at": 90.5,
             "gap": {"source": "tplink_router", "since": 60.0}, "trackers": ["device_tracker.synthetic"],
             "hostname": "synthetic-printer", "reverse_name": "printer", "reverse_at": 70, "snmp_description": "Synthetic",
             "probe_name": {"value": "printer", "source": "mdns"}, "manufacturer": {"value": "Example", "source": "oui"},
             "model": {"value": "X1", "source": "registry"},
             "backbone_change": {"at": 80.0, "before": "192.0.2.4", "after": "192.0.2.5"},
             "fixed_change": {"at": 81, "before": "192.0.2.3", "after": "192.0.2.5"}}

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

        from custom_components.ha_network_center.inventory_monitor import InventoryMonitor

        monitor = InventoryMonitor.__new__(InventoryMonitor)
        monitor.store = SimpleNamespace(async_load=AsyncMock(return_value={
            "seen": [], "last": "2026-12-20T10:00:00+00:00", "count": 0,
            "pending": [LINE, {**LINE, "change_id": "c2", "sources": None}, {**LINE, "change_id": "c3", "future": 1}]}))
        monitor.pending, monitor.outputs, monitor.addresses = [], [], {}
        monitor.writes = MagicMock()
        with self.assertLogs("custom_components.ha_network_center.inventory_monitor", "WARNING") as logs:
            asyncio.run(InventoryMonitor.restore(monitor))
        self.assertEqual([item["change_id"] for item in monitor.pending], ["c1", "c3"])
        self.assertEqual(monitor.pending[0]["facts"], {"found": 2}, "a manual discovery keeps its figures across a restart")
        self.assertIn("count=1", logs.output[0])

    def test_a_damaged_output_of_the_discovery_is_set_aside_alone(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, MagicMock

        from custom_components.ha_network_center.inventory_monitor import InventoryMonitor

        told = {"kind": "notification", "id": "n", "phase": "ready", "names": ["a"]}
        event = {"kind": "device_discovered", "id": "e", "key": "k", "name": "a", "sources": ["arp"], "node_id": None}
        damaged = [{**record, field: value} for record in (told, event) for field in record for value in ([1], {"a": 1}, 5, True)
                   if (record, field) != (event, "node_id")]
        monitor = InventoryMonitor.__new__(InventoryMonitor)
        monitor.store = SimpleNamespace(async_load=AsyncMock(return_value={
            "seen": [], "last": "2026-12-20T10:00:00+00:00", "count": 0, "outputs": [*damaged, told, event]}))
        monitor.pending, monitor.outputs, monitor.addresses = [], [], {}
        monitor.writes = MagicMock()
        with self.assertLogs("custom_components.ha_network_center.inventory_monitor", "WARNING") as logs:
            asyncio.run(InventoryMonitor.restore(monitor))
        self.assertEqual(monitor.outputs, [told, event])
        self.assertIn(f"count={len(damaged)}", logs.output[0])

    def test_an_address_reading_that_failed_keeps_its_line_across_a_restart(self):
        import asyncio
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, MagicMock

        from custom_components.ha_network_center.addresses import AddressMonitor
        from custom_components.ha_network_center.run_log import failure_line

        failed = failure_line("entry", "addresses", "arp", "OSError", True)
        monitor = AddressMonitor.__new__(AddressMonitor)
        monitor.store = SimpleNamespace(async_load=AsyncMock(return_value={"pending": [failed]}))
        monitor.probes, monitor.nodes, monitor.pending, monitor.reverse_counts = MagicMock(), {}, [], None
        monitor.writes = MagicMock()
        asyncio.run(AddressMonitor.restore(monitor))
        self.assertEqual([item["kind"] for item in monitor.pending], ["discovery_failed"],
                         "a failure waiting to be written at a restart is written after it")
