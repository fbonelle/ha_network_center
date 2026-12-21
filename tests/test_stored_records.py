"""Records read back from the integration's own stores: decoded field by field, one at a time."""

from __future__ import annotations

from unittest import TestCase

from custom_components.ha_network_center.event import KINDS
from custom_components.ha_network_center.stored_records import decode_list, decode_pending_change, decode_queued_alert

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
