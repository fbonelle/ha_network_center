"""WebSocket commands: refusals, stale answers and the copies kept between identical reads.

Each command is called as Home Assistant would call it after its schema has validated the
message, with an administrator connection that records what the panel would receive.
"""

import asyncio
import inspect
import unittest
from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch
from uuid import UUID

from homeassistant.config_entries import ConfigEntryState
from homeassistant.util import dt as dt_util
import probatio as vol

from custom_components.ha_network_center.history import readings
from custom_components.ha_network_center.panel import inventory_commands, report_commands, websocket_api

NODE = UUID(int=1)
OTHER = UUID(int=2)


def connection():
    target = MagicMock()
    target.user.is_admin = True
    return target


def setup(**runtime_fields):
    """A loaded entry with one configured equipment and a runtime holding the given fields."""
    runtime = SimpleNamespace(revision=4, topology=SimpleNamespace(nodes={NODE: object()}), agent_watch=SimpleNamespace(elsewhere=lambda macs: None),
                              get_snapshot=lambda: {"revision": 4}, **runtime_fields)
    entry = SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=runtime, entry_id="synthetic",
                            data={"nodes": [{"node_id": str(NODE), "name": "Synthetic router"}]}, options={})
    hass = SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda domain: [entry],
                                                          async_update_entry=MagicMock()),
                           config=SimpleNamespace(components={"recorder"}, time_zone="UTC"))
    return hass, entry, runtime


def errors(target):
    return [call.args[:2] for call in target.send_error.call_args_list]


class MaintenanceTests(unittest.TestCase):
    def test_maintenance_needs_a_loaded_entry_and_a_known_equipment(self):
        hass, entry, runtime = setup(set_maintenance=MagicMock(), maintenance_answers={})
        target = connection()
        websocket_api.set_maintenance(hass, target, {"id": 1, "enabled": True, "node_id": str(OTHER)})
        self.assertEqual(errors(target), [(1, "not_found")])
        runtime.set_maintenance.assert_not_called()
        target = connection()
        websocket_api.set_maintenance(hass, target, {"id": 2, "enabled": True, "node_id": str(NODE), "duration_seconds": 900})
        runtime.set_maintenance.assert_called_once_with(True, NODE, duration=900, extend=None)
        target.send_result.assert_called_once_with(2, {"revision": 4, "undo": next(iter(runtime.maintenance_answers))})
        # The whole network has no equipment to check.
        target = connection()
        websocket_api.set_maintenance(hass, target, {"id": 3, "enabled": False})
        self.assertEqual(runtime.set_maintenance.call_args, call(False, duration=None, extend=None))

    def test_several_equipment_are_all_paused_or_none_is(self):
        hass, entry, runtime = setup(set_maintenance=MagicMock(), maintenance_answers={})
        target = connection()
        websocket_api.set_maintenance(hass, target, {"id": 1, "enabled": True, "node_ids": [str(NODE), str(OTHER)], "duration_seconds": 900})
        self.assertEqual(errors(target), [(1, "not_found")])
        runtime.set_maintenance.assert_not_called()
        runtime.topology.nodes[OTHER] = object()
        target = connection()
        websocket_api.set_maintenance(hass, target, {"id": 2, "enabled": True, "node_ids": [str(NODE), str(OTHER)], "extend_seconds": 3600})
        self.assertEqual(runtime.set_maintenance.call_args_list, [call(True, NODE, OTHER, duration=None, extend=3600)])
        target.send_result.assert_called_once_with(2, {"revision": 4, "undo": next(iter(runtime.maintenance_answers))})

    def test_a_change_is_undone_once_and_only_while_nothing_else_changed_it(self):
        hass, entry, runtime = setup(set_maintenance=MagicMock(return_value="change"), maintenance_answers={}, undo_maintenance=MagicMock(return_value=False))
        target = connection()
        websocket_api.set_maintenance(hass, target, {"id": 1, "enabled": True})
        token = target.send_result.call_args.args[1]["undo"]

        def undo(token):
            target = connection()
            websocket_api.undo_maintenance(hass, target, {"id": 2, "token": token})
            return errors(target) or target.send_result.call_args.args

        self.assertEqual(undo("0" * 32), [(2, "not_found")])
        self.assertEqual(undo(token), [(2, "settings_changed")])
        runtime.undo_maintenance.assert_called_once_with("change")
        runtime.undo_maintenance.return_value = True
        self.assertEqual([undo(token), undo(token)], [(2, {}), [(2, "not_found")]])

    def test_a_scope_and_an_end_are_named_once(self):
        schema = websocket_api.set_maintenance._ws_schema
        message = {"id": 1, "type": "ha_network_center/set_maintenance", "enabled": True}
        for extra in ({"node_ids": []}, {"node_ids": [str(NODE), str(NODE)]}, {"node_id": str(NODE), "node_ids": [str(NODE)]},
                      {"duration_seconds": 60, "extend_seconds": 60}, {"extend_seconds": 0}, {"extend_seconds": 604_801}):
            with self.subTest(extra=extra), self.assertRaises(vol.Invalid):
                schema({**message, **extra})
        schema({**message, "node_ids": [str(NODE)], "extend_seconds": 604_800})


class PlacementTests(unittest.TestCase):
    def test_a_placement_needs_a_destination_a_source_and_a_bounded_list(self):
        hass, _, _ = setup()
        target = connection()
        websocket_api.place_clients(hass, target, {"id": 1, "target": str(OTHER), "mode": "wifi", "text": "a"})
        target2 = connection()
        websocket_api.place_clients(hass, target2, {"id": 2, "target": str(NODE), "mode": "wifi"})
        target3 = connection()
        websocket_api.place_clients(hass, target3, {"id": 3, "target": str(NODE), "mode": "wifi", "text": "a\n" * 1001})
        self.assertEqual(errors(target) + errors(target2) + errors(target3),
                         [(1, "invalid_placement"), (2, "invalid_placement"), (3, "invalid_placement")])
        hass.config_entries.async_update_entry.assert_not_called()

    def test_a_pasted_list_is_matched_without_a_destination_and_places_nothing(self):
        hass, entry, _ = setup()
        entry.data = {"nodes": [{"node_id": str(NODE), "name": "Synthetic router"},
                                {"node_id": str(OTHER), "name": "Synthetic plug", "ip": "192.0.2.20"}]}
        target = connection()
        with patch("homeassistant.helpers.device_registry.async_get"):
            websocket_api.match_pasted_clients(hass, target, {"id": 4, "text": "192.0.2.20\n192.0.2.20\nnobody"})
        (identifier, result), _ = target.send_result.call_args
        self.assertEqual(identifier, 4)
        self.assertEqual([(row["line"], row["status"], row.get("node")) for row in result["rows"]],
                         [(1, "matched", str(OTHER)), (2, "duplicate", str(OTHER)), (3, "unknown", None)])
        long = connection()
        websocket_api.match_pasted_clients(hass, long, {"id": 5, "text": "a\n" * 1001})
        self.assertEqual(errors(long), [(5, "invalid_placement")])
        hass.config_entries.async_update_entry.assert_not_called()


class OptionsFormTests(unittest.IsolatedAsyncioTestCase):
    async def test_the_panel_opens_only_known_equipment_and_reports_empty_steps(self):
        hass, _, _ = setup()
        hass.config_entries.options = SimpleNamespace(async_init=AsyncMock(return_value={"type": "form", "flow_id": "f1", "step_id": "node"}))
        request = inspect.unwrap(websocket_api.open_equipment_options)
        target = connection()
        await request(hass, target, {"id": 1, "target": str(OTHER)})
        self.assertEqual(errors(target), [(1, "unknown_node")])
        target = connection()
        await request(hass, target, {"id": 2, "target": str(NODE)})
        target.send_result.assert_called_once_with(2, "f1")
        # A step with nothing to offer ends its flow at once; a record whose settings changed too.
        hass.config_entries.options.async_init.return_value = {"type": "abort"}
        target = connection()
        await request(hass, target, {"id": 3, "target": "detect_trackers"})
        target2 = connection()
        await request(hass, target2, {"id": 4, "target": str(NODE)})
        self.assertEqual(errors(target) + errors(target2), [(3, "settings_unavailable"), (4, "settings_changed")])


class DiagnosticTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_diagnostic_runs_once_at_a_time_on_a_known_equipment(self):
        hass, _, runtime = setup(diagnostic_lock=asyncio.Lock(), snapshot={"nodes": [{"node_id": str(NODE)}]})
        request = inspect.unwrap(inventory_commands.diagnose_equipment)
        target = connection()
        await request(hass, target, {"id": 1, "node_id": str(OTHER)})
        self.assertEqual(errors(target), [(1, "unknown_node")])
        await runtime.diagnostic_lock.acquire()
        target = connection()
        await request(hass, target, {"id": 2, "node_id": str(NODE)})
        self.assertEqual(errors(target), [(2, "busy")])
        runtime.diagnostic_lock.release()
        target = connection()
        with patch("custom_components.ha_network_center.addresses.on_demand.diagnose", AsyncMock(return_value=[{"check": "device"}])) as run:
            await request(hass, target, {"id": 3, "node_id": str(NODE)})
        self.assertTrue(run.call_args.args[2], "Ping stays enabled while its source is")
        target.send_result.assert_called_once_with(3, {"checks": [{"check": "device"}]})


class InventoryDecisionTests(unittest.IsolatedAsyncioTestCase):
    def loaded(self):
        monitor = SimpleNamespace(scan=AsyncMock(), status=lambda: {"last": None})
        hass, entry, runtime = setup(inventory_monitor=monitor, import_lock=asyncio.Lock())
        entry.options = {inventory_commands.DISABLED_SOURCES: ["arp"]}
        return hass, entry, runtime

    async def test_a_decision_waits_for_a_running_import(self):
        hass, _, runtime = self.loaded()
        await runtime.import_lock.acquire()
        target = connection()
        await inspect.unwrap(inventory_commands.network_inventory)(hass, target, {
            "id": 1, "scan": False, "include_optional": False,
            "decision": {"key": "k", "token": "t", "policy": "observe", "publish": []}})
        self.assertEqual(errors(target), [(1, "inventory_changed")])
        hass.config_entries.async_update_entry.assert_not_called()

    async def test_an_unexpected_refusal_reads_as_an_invalid_topology(self):
        hass, _, _ = self.loaded()
        target = connection()
        with patch.object(inventory_commands, "inventory_decision", side_effect=ValueError("synthetic detail")), \
                self.assertLogs(inventory_commands._LOGGER, "WARNING") as logs:
            await inspect.unwrap(inventory_commands.network_inventory)(hass, target, {
                "id": 2, "scan": False, "include_optional": False,
                "decision": {"key": "k", "token": "t", "policy": "observe", "publish": []}})
        self.assertEqual(errors(target), [(2, "invalid_topology")])
        self.assertNotIn("synthetic detail", "\n".join(logs.output))

    async def test_a_device_that_joins_an_equipment_has_its_journal_line(self):
        hass, entry, runtime = self.loaded()
        runtime.update_topology, runtime.observer_id, runtime.inventory_answers = MagicMock(), None, {}
        record = {"node_id": str(NODE), "name": "Phone", "device_id": "known"}
        entry.data = {"nodes": [record]}
        registry = SimpleNamespace(async_get=lambda key: SimpleNamespace(name_by_user=None, name="phone-of-lea") if key == "router" else None)
        joins = {"policy": "supervise", "publish": [], "target": str(NODE)}
        attached = {"report_action": "attach", "owner": str(NODE)}
        for key, told, answer in (("router", "phone-of-lea", joins), ("mac:02:00:00:00:00:01", "02:00:00:00:00:01", joins),
                                  ("mac:02:00:00:00:00:01", "02:00:00:00:00:01", attached)):
            runtime.update_topology.reset_mock()
            replies = connection()
            with patch.object(inventory_commands, "inventory_decision", return_value=([record], {})), \
                    patch.object(inventory_commands, "parse_nodes"), patch.object(inventory_commands.dr, "async_get", return_value=registry), \
                    patch.object(inventory_commands, "record_change") as line, patch.object(inventory_commands, "inventory_preview"), \
                    patch.object(inventory_commands, "presentation", return_value={"rows": []}), patch.object(inventory_commands, "add_vendors", AsyncMock()), \
                    patch.object(inventory_commands, "annotate_known"):
                await inspect.unwrap(inventory_commands.network_inventory)(hass, replies, {
                    "id": 3, "scan": False, "include_optional": False, "decision": {"key": key, "token": "t", **answer}})
            line.assert_called_once_with(hass, entry.entry_id, "review_confirmed", key=str(NODE), node=str(NODE), name="Phone",
                                         device="known", sources=["manual"], after=told)
            runtime.update_topology.assert_called_once()
            self.assertIn("undo", replies.send_result.call_args.args[1], "one way to join, undone the same way")


class QualityGuardTests(unittest.IsolatedAsyncioTestCase):
    async def test_quality_needs_recorder_and_a_known_equipment(self):
        hass, _, _ = setup()
        request = inspect.unwrap(report_commands.network_quality)
        hass.config.components = set()
        target = connection()
        await request(hass, target, {"id": 1, "days": 7})
        hass.config.components = {"recorder"}
        target2 = connection()
        with patch.object(websocket_api.er, "async_get"):
            await request(hass, target2, {"id": 2, "days": 7, "node_id": str(OTHER)})
        self.assertEqual(errors(target) + errors(target2), [(1, "unavailable"), (2, "unknown_node")])


class JournalGuardTests(unittest.IsolatedAsyncioTestCase):
    def loaded(self):
        return setup(journal_days={}, journal_recent={}, journal_reads={}, assembled_generation=0)

    async def test_journal_refuses_missing_recorder_unknown_equipment_and_bad_dates(self):
        hass, _, _ = self.loaded()
        request = inspect.unwrap(report_commands.journal_day)
        hass.config.components = set()
        first = connection()
        await request(hass, first, {"id": 1, "date": "2026-03-01"})
        hass.config.components = {"recorder"}
        second, third = connection(), connection()
        await request(hass, second, {"id": 2, "node_id": str(OTHER)})
        await request(hass, third, {"id": 3, "date": "2026-02-30"})
        self.assertEqual(errors(first) + errors(second) + errors(third),
                         [(1, "unavailable"), (2, "unknown_node"), (3, "invalid_format")])

    async def test_past_days_and_recent_views_are_answered_from_their_copies(self):
        hass, _, runtime = self.loaded()
        request = inspect.unwrap(report_commands.journal_day)
        runtime.journal_days[("2026-03-01", None)] = {"entries": ["kept"]}
        target = connection()
        await request(hass, target, {"id": 1, "date": "2026-03-01"})
        target.send_result.assert_called_once_with(1, {"entries": ["kept"]})
        runtime.journal_recent[("last_24_hours", str(NODE))] = (readings.monotonic(), {"entries": ["recent"]})
        target = connection()
        await request(hass, target, {"id": 2, "node_id": str(NODE)})
        target.send_result.assert_called_once_with(2, {"entries": ["recent"]})

    async def test_a_failed_read_answers_unavailable_without_its_message(self):
        hass, _, runtime = self.loaded()
        job = asyncio.get_running_loop().create_future()
        job.set_exception(RuntimeError("synthetic database message"))
        recorder = MagicMock(keep_days=10)
        recorder.async_add_executor_job.return_value = job
        target = connection()
        today = dt_util.utcnow().date().isoformat()
        with patch("homeassistant.components.recorder.get_instance", return_value=recorder), \
                patch.object(readings.er, "async_get"), \
                patch("custom_components.ha_network_center.history.readings.journal_entities",
                      return_value=SimpleNamespace(all=list)), \
                self.assertLogs(readings._LOGGER, "WARNING") as logs:
            await inspect.unwrap(report_commands.journal_day)(hass, target, {"id": 4, "date": today})
        self.assertEqual(errors(target), [(4, "unavailable")])
        self.assertNotIn("synthetic database message", "\n".join(logs.output))
        self.assertFalse(runtime.journal_days)
        await asyncio.sleep(0)
        self.assertFalse(runtime.journal_reads, "a finished read leaves the shared reads")

    async def test_a_day_read_now_is_kept_briefly_and_a_past_day_for_good(self):
        hass, _, runtime = self.loaded()
        recorder = MagicMock(keep_days=10)
        recorder.async_add_executor_job.side_effect = lambda *args: asyncio.ensure_future(asyncio.sleep(0, {}))
        day = {"entries": [], "counts": {"routine": 0}}
        yesterday = (dt_util.utcnow() - timedelta(days=1)).date().isoformat()
        with patch("homeassistant.components.recorder.get_instance", return_value=recorder), \
                patch.object(websocket_api.er, "async_get"), \
                patch("custom_components.ha_network_center.history.readings.journal_entities",
                      return_value=SimpleNamespace(all=list)), \
                patch("custom_components.ha_network_center.history.readings.journal_inputs"), \
                patch("custom_components.ha_network_center.history.readings.assemble_day", side_effect=lambda inputs: dict(day)):
            for ident, msg in enumerate(({"date": yesterday}, {"node_id": str(NODE)})):
                await inspect.unwrap(report_commands.journal_day)(hass, connection(), {"id": ident, **msg})
        self.assertIn((yesterday, None), runtime.journal_days)
        self.assertIn(("last_24_hours", str(NODE)), runtime.journal_recent)

    async def test_the_moves_of_a_client_are_gathered_for_a_browser_that_has_words_for_them(self):
        hass, _, runtime = self.loaded()
        moves = [{"id": str(at), "at": at, "family": "wifi", "kind": "band_changed", "node_id": str(NODE), "name": "Phone",
                  "detail": {"before": 5, "after": 6}, "routine": False} for at in (400, 300, 200)]
        kept = {"start": 100, "end": 500, "entries": moves, "counts": {"wifi": 3, "routine": 0}}
        runtime.journal_days[("2026-03-01", None)] = kept
        runtime.journal_days[("2026-03-01", str(NODE))] = kept
        request = inspect.unwrap(report_commands.journal_day)
        for asked, told in (({}, 3), ({"roaming": False}, 3), ({"roaming": True}, 1), ({"roaming": True, "node_id": str(NODE)}, 3)):
            target = connection()
            await request(hass, target, {"id": 1, "date": "2026-03-01", **asked})
            result = target.send_result.call_args[0][1]
            self.assertEqual((len(result["entries"]), result["counts"]["wifi"]), (told, told), asked)
        self.assertEqual((len(kept["entries"]), kept["counts"]["wifi"]), (3, 3), "the day kept assembled is not changed")

    async def test_a_day_read_before_the_settings_changed_is_answered_but_not_kept(self):
        hass, _, runtime = self.loaded()
        recorder = MagicMock(keep_days=10)

        async def read(*args):
            # The time zone or the thresholds change while the day is read.
            runtime.assembled_generation += 1
            return {}
        recorder.async_add_executor_job.side_effect = lambda *args: asyncio.ensure_future(read())
        yesterday = (dt_util.utcnow() - timedelta(days=1)).date().isoformat()
        target = connection()
        with patch("homeassistant.components.recorder.get_instance", return_value=recorder), \
                patch.object(websocket_api.er, "async_get"), \
                patch("custom_components.ha_network_center.history.readings.journal_entities",
                      return_value=SimpleNamespace(all=list)), \
                patch("custom_components.ha_network_center.history.readings.journal_inputs"), \
                patch("custom_components.ha_network_center.history.readings.assemble_day",
                      side_effect=lambda inputs: {"entries": [], "counts": {"routine": 0}}):
            await inspect.unwrap(report_commands.journal_day)(hass, target, {"id": 1, "date": yesterday})
        target.send_result.assert_called_once()
        self.assertFalse(runtime.journal_days, "a day read with the former settings is not kept")


class NodeDetailTests(unittest.IsolatedAsyncioTestCase):
    async def test_details_of_a_missing_or_replaced_graph_are_refused(self):
        hass, entry, runtime = setup()
        request = inspect.unwrap(websocket_api.get_node)
        target = connection()
        await request(hass, target, {"id": 1, "node_id": str(OTHER), "include_network_info": False})
        self.assertEqual(errors(target), [(1, "not_found")])
        # The graph is replaced while its network details are read: the answer would be stale.
        runtime.topology = SimpleNamespace(nodes={NODE: SimpleNamespace(mac_addresses=())})

        async def replace(*args, elsewhere):
            runtime.topology = SimpleNamespace(nodes={NODE: object()})
            return {}
        target = connection()
        with patch.object(websocket_api, "network_info", side_effect=replace):
            await request(hass, target, {"id": 2, "node_id": str(NODE), "include_network_info": True})
        self.assertEqual(errors(target), [(2, "stale")])


class IdentityTests(unittest.IsolatedAsyncioTestCase):
    def loaded(self):
        hass, entry, runtime = setup(snapshot={"nodes": []})
        entry.options = {inventory_commands.DISABLED_SOURCES: ["arp"]}
        entry.data = {"nodes": []}
        return hass, entry, runtime

    async def test_an_identity_needs_a_present_row_and_its_last_profile(self):
        hass, entry, _ = self.loaded()
        row = {"key": "demo", "node": None, "ips": [], "macs": [], "identity": [], "ip_conflict": False}
        request = inspect.unwrap(inventory_commands.inventory_identity)
        with patch.object(inventory_commands, "inventory_preview"), \
                patch.object(inventory_commands, "presentation", return_value={"rows": [row]}), \
                patch.object(inventory_commands, "describe_network_identity", AsyncMock(return_value={})):
            missing = connection()
            await request(hass, missing, {"id": 1, "key": "other"})
            stale = connection()
            await request(hass, stale, {"id": 2, "key": "demo", "profile": {"model": "Synthetic"}, "expected": {"model": "Old"}})
            saved = connection()
            await request(hass, saved, {"id": 3, "key": "demo", "profile": {"model": "Synthetic"}, "expected": {}})
        self.assertEqual(errors(missing) + errors(stale), [(1, "not_found"), (2, "stale")])
        self.assertEqual(saved.send_result.call_args.args[1]["profile"], {"model": "Synthetic"})
        self.assertEqual(hass.config_entries.async_update_entry.call_args.kwargs["options"]["identity_profiles"],
                         {"demo": {"model": "Synthetic"}})

    async def test_an_identity_is_saved_while_the_network_goes_on(self):
        """Who sees a device moves while its services are looked up, and an address reading may write another record."""
        report = {"key": "cast", "node": None, "ips": [], "macs": ["02:00:00:00:00:01"], "identity": [], "sources": ["registry"], "seen_now": []}
        row = {"key": "demo", "node": None, "ips": [], "macs": ["02:00:00:00:00:01"], "identity": [], "ip_conflict": False,
               "sources": ["dhcp"], "located_at": 1, "reports": [report]}
        moved = {**row, "sources": ["dhcp", "arp"], "located_at": 2, "seen_now": ["arp"], "reports": [{**report, "seen_now": ["agent"], "located_at": 3}]}
        request = inspect.unwrap(inventory_commands.inventory_identity)
        for now, refused in ((moved, []), ({**moved, "macs": ["02:00:00:00:00:02"]}, [(1, "stale")]), ({**row, "reports": []}, [(1, "stale")]),
                             ({**row, "key": "other"}, [(1, "stale")])):
            hass, entry, _ = self.loaded()

            async def looked_up(*_args, entry=entry, **_kwargs):
                entry.data = {"nodes": []}
                return {}
            target = connection()
            with self.subTest(now=now), patch.object(inventory_commands, "inventory_preview"), \
                    patch.object(inventory_commands, "presentation", side_effect=[{"rows": [row]}, {"rows": [now]}]), \
                    patch.object(inventory_commands, "describe_network_identity", looked_up):
                await request(hass, target, {"id": 1, "key": "demo", "profile": {"model": "Synthetic"}, "expected": {}})
                self.assertEqual(errors(target), refused)
                self.assertEqual(hass.config_entries.async_update_entry.called, not refused)


class InventoryReportTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_stale_review_is_refused_and_live_host_facts_respect_disabled_sources(self):
        monitor = SimpleNamespace(report=AsyncMock(side_effect=ValueError))
        hass, entry, _ = setup(inventory_monitor=monitor)
        request = inspect.unwrap(report_commands.inventory_report)
        target = connection()
        await request(hass, target, {"id": 1})
        self.assertEqual(errors(target), [(1, "stale")])
        monitor.report = AsyncMock(return_value={"current": True})
        entry.options = {inventory_commands.DISABLED_SOURCES: ["dhcp"]}
        target = connection()
        with patch("custom_components.ha_network_center.sources.infrastructure.host_network",
                   AsyncMock(return_value={"gateway": "192.0.2.1", "dhcp_server": "192.0.2.1"})):
            await request(hass, target, {"id": 2})
        self.assertEqual(target.send_result.call_args.args[1]["live_host"], {"gateway": "192.0.2.1"})


if __name__ == "__main__":
    unittest.main()
