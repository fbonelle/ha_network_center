"""Runtime recovery: damaged maintenance data, failed refreshes and unload of subscriptions."""

import unittest
from ipaddress import IPv4Address
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from custom_components.ha_network_center.runtime import snapshot_publisher
from custom_components.ha_network_center.alerts import alert_delivery
from custom_components.ha_network_center.runtime import coordinator, maintenance_state, node_rows
from custom_components.ha_network_center.model import refresh_readings
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.runtime.node_rows import node_setup
from custom_components.ha_network_center.model.models import Node, Observation, Source
from custom_components.ha_network_center.model.topology import Topology
from custom_components.ha_network_center.storage.store_writes import GROUPED_WRITE_SECONDS

NODE = UUID(int=1)


def runtime():
    """Build a runtime on a mocked Home Assistant without touching storage."""
    with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
        return Runtime(MagicMock(), Topology([]), "synthetic-entry", None)


class MaintenanceRestoreTests(unittest.TestCase):
    def test_valid_windows_are_restored(self):
        target = runtime()
        target.restore_maintenance({"global_enabled": True, "global_until": 120.5,
                                    "nodes": {str(NODE): None}})
        self.assertTrue(target.global_maintenance)
        self.assertEqual(target.global_maintenance_until, 120.5)
        self.assertEqual(target.maintenance, {NODE: None})

    def test_damaged_entries_are_dropped_without_failing_setup(self):
        damaged = (
            [],
            {"global_enabled": "yes", "global_until": float("nan"), "nodes": []},
            {"nodes": {"not-a-uuid": 10, str(NODE): "tomorrow"}},
        )
        for data in damaged:
            with self.subTest(data=data):
                target = runtime()
                with self.assertLogs(maintenance_state._LOGGER, "WARNING") as logs:
                    target.restore_maintenance(data)
                self.assertFalse(target.global_maintenance)
                self.assertIsNone(target.global_maintenance_until)
                self.assertEqual(target.maintenance, {})
                self.assertNotIn("not-a-uuid", "".join(logs.output))

    def test_until_is_ignored_when_global_maintenance_is_off(self):
        target = runtime()
        target.restore_maintenance({"global_enabled": False, "global_until": 50, "nodes": {}})
        self.assertIsNone(target.global_maintenance_until)


class MaintenanceChangeTests(unittest.TestCase):
    """What an administrator changes at once: one refresh and one write, whatever the number of equipment."""

    NOW = 1_000_000.0

    def change(self, target, *args, **values):
        moment = MagicMock(timestamp=lambda: self.NOW)
        with patch.object(maintenance_state.dt_util, "utcnow", return_value=moment), \
                patch.object(target, "save_kept") as save, patch.object(target, "refresh") as refresh:
            change = target.set_maintenance(*args, **values)
        save.assert_called_once_with(1)
        refresh.assert_called_once_with()
        return change

    def undo(self, target, change, later=5.0):
        """Whether the change was undone; one that is refused saves and refreshes nothing."""
        moment = MagicMock(timestamp=lambda: self.NOW + later)
        with patch.object(maintenance_state.dt_util, "utcnow", return_value=moment), \
                patch.object(target, "save_kept") as save, patch.object(target, "refresh") as refresh:
            done = target.undo_maintenance(change)
        self.assertEqual((save.call_count, refresh.call_count), (int(done), int(done)))
        return done

    def test_several_equipment_are_one_change(self):
        target, other = runtime(), UUID(int=2)
        with self.assertLogs(maintenance_state._LOGGER, "INFO") as logs:
            self.change(target, True, NODE, other, duration=900)
        self.assertEqual(target.maintenance, {NODE: self.NOW + 900, other: self.NOW + 900})
        self.assertFalse(target.global_maintenance)
        self.assertIn("scope=node, count=2, enabled=True, duration=15m", logs.output[0])
        self.assertNotIn(str(NODE), logs.output[0])
        self.change(target, False, NODE, other)
        self.assertEqual(target.maintenance, {})

    def test_an_extension_adds_to_what_is_left_of_each(self):
        target, ended, open_ended, long = runtime(), UUID(int=2), UUID(int=3), UUID(int=4)
        week = maintenance_state.MAX_MAINTENANCE_SECONDS
        target.maintenance = {NODE: self.NOW + 600, ended: self.NOW - 5, open_ended: None, long: self.NOW + week - 60}
        self.change(target, True, NODE, ended, open_ended, long, extend=3600)
        # One that has just ended starts again from now, one without an end keeps none, and none goes beyond seven days.
        self.assertEqual(target.maintenance, {NODE: self.NOW + 4200, ended: self.NOW + 3600, open_ended: None, long: self.NOW + week})

    def test_an_undo_gives_each_maintenance_back_as_it_stood(self):
        target, timed, open_ended, ending = runtime(), UUID(int=2), UUID(int=3), UUID(int=4)
        target.topology = Topology([Node(key, "Synthetic") for key in (NODE, timed, open_ended, ending)])
        before = {timed: self.NOW + 14_400, open_ended: None}
        target.maintenance = {**before, ending: self.NOW + 3}
        change = self.change(target, True, NODE, timed, open_ended, ending, duration=900)
        self.assertEqual(target.maintenance, dict.fromkeys((NODE, timed, open_ended, ending), self.NOW + 900))
        with self.assertLogs(maintenance_state._LOGGER, "INFO") as logs:
            self.assertTrue(self.undo(target, change))
        self.assertEqual(target.maintenance, before, "the one that would have ended meanwhile does not start again")
        self.assertIn("scope=node, count=4, held before=3", logs.output[0])
        # The end of a maintenance is undone the same way.
        ended = self.change(target, False, timed)
        self.assertTrue(self.undo(target, ended))
        self.assertEqual(target.maintenance, before)

    def test_an_undo_changes_nothing_once_one_of_them_changed(self):
        target, other = runtime(), UUID(int=2)
        target.topology = Topology([Node(NODE, "Synthetic"), Node(other, "Synthetic")])
        for meanwhile in (lambda: target.maintenance.pop(other), lambda: target.maintenance.update({NODE: None})):
            target.maintenance = {NODE: self.NOW + 60}
            change = self.change(target, True, NODE, other, duration=900)
            meanwhile()
            held = dict(target.maintenance)
            self.assertFalse(self.undo(target, change))
            self.assertEqual(target.maintenance, held)
        # Nor for an equipment that left the tree: its maintenance ended with it, as this change had it.
        target.maintenance = {NODE: None, other: None}
        change = self.change(target, False, NODE, other)
        target.topology = Topology([Node(NODE, "Synthetic")])
        self.assertFalse(self.undo(target, change))
        self.assertEqual(target.maintenance, {})

    def test_the_maintenance_of_the_whole_network_is_undone_too(self):
        target = runtime()
        for former in ((False, None), (True, None), (True, self.NOW + 60)):
            target.global_maintenance, target.global_maintenance_until = former
            change = self.change(target, True, duration=900)
            target.maintenance = {NODE: None}
            self.assertTrue(self.undo(target, change))
            self.assertEqual((target.global_maintenance, target.global_maintenance_until, target.maintenance), (*former, {NODE: None}))

    def test_the_whole_network_is_meant_without_equipment(self):
        target = runtime()
        self.change(target, True, duration=60)
        self.assertEqual((target.global_maintenance, target.global_maintenance_until), (True, self.NOW + 60))
        self.change(target, True, extend=3600)
        self.assertEqual(target.global_maintenance_until, self.NOW + 3660)
        self.change(target, False)
        self.assertEqual((target.global_maintenance, target.global_maintenance_until, target.maintenance), (False, None, {}))
        self.change(target, True)
        self.change(target, True, extend=3600)
        self.assertEqual((target.global_maintenance, target.global_maintenance_until), (True, None))


class SwitchedOffTests(unittest.TestCase):
    def observation(self, at, reachable=True, service=False):
        return MagicMock(reachable=reachable, service=service, observed_at=at)

    def test_declaration_holds_until_a_fresh_host_answer(self):
        target = runtime()
        target.refresh = MagicMock()
        with patch.object(coordinator.dt_util, "utcnow", return_value=coordinator.dt_util.utc_from_timestamp(100)):
            target.set_switched_off(NODE, True)
        self.assertEqual(target.switched_off, {NODE: 100})
        target.refresh.assert_called_once()
        self.assertTrue(target.still_switched_off(NODE, None))
        self.assertTrue(target.still_switched_off(NODE, self.observation(90)))
        self.assertTrue(target.still_switched_off(NODE, self.observation(120, reachable=False)))
        self.assertTrue(target.still_switched_off(NODE, self.observation(120, service=True)))
        self.assertEqual(target.maintenance_payload()["switched_off"], {str(NODE): 100})
        self.assertFalse(target.still_switched_off(NODE, self.observation(120)))
        self.assertEqual(target.switched_off, {})

    def test_last_answer_is_saved_restored_and_pruned(self):
        target = runtime()
        target.last_answer = {NODE: 120.5}
        self.assertEqual(target.maintenance_payload()["last_answer"], {str(NODE): 120.5})
        target.restore_maintenance({"nodes": {}, "last_answer": {str(NODE): 99}})
        self.assertEqual(target.last_answer, {NODE: 99})
        with self.assertLogs(maintenance_state._LOGGER, "WARNING"):
            target.restore_maintenance({"nodes": {}, "last_answer": {"not-a-uuid": 1, str(NODE): "soon"}})
        self.assertEqual(target.last_answer, {})
        target.last_answer = {NODE: 99}
        target.expire_maintenance(0)
        self.assertEqual(target.last_answer, {}, "an answer time leaves with its equipment")

    def test_what_is_kept_of_a_removed_equipment_goes_at_once_even_while_paused(self):
        target = runtime()
        gone = UUID(int=99)
        target.last_answer = {gone: 99}
        target.maintenance = {gone: None}
        target.switched_off = {gone: 5}
        target.attachments.held = {(str(gone), "band"): "5"}
        target.radio_changes.held = {("channel", str(gone), "aa"): "1"}
        target.radio_changes.restore_moves({"2026-12-24": [[str(gone), "aa", 5.0, None, 7, 0, 1.0, 2.0, [36, 52]]]})
        self.assertIn(str(gone), str(target.maintenance_payload()["radio_moves"]))
        target.digests.rows = {f"device:{gone}": {"2026-12-24": {"minutes": 1}}, "area:cave": {"2026-12-24": {"minutes": 1}}}
        target.forget_removed()
        self.assertNotIn(str(gone), str(target.maintenance_payload()))
        self.assertEqual(list(target.digests.rows), ["area:cave"])
        target.maintenance_store.async_delay_save.assert_called_with(target._kept_to_write, 1)

    def test_last_export_is_published_saved_and_restored(self):
        target = runtime()
        target.snapshot = {"configuration_revision": 1, "nodes": [], "last_export": None}
        with patch.object(coordinator.dt_util, "utcnow") as now:
            now.return_value.timestamp.return_value = 300.0
            target.record_export()
        self.assertEqual(target.snapshot["last_export"], 300.0, "the date shows at once, even while paused")
        self.assertEqual(target.maintenance_payload()["last_export"], 300.0)
        target.restore_maintenance({"nodes": {}, "last_export": 250})
        self.assertEqual(target.last_export, 250)
        with self.assertLogs(maintenance_state._LOGGER, "WARNING"):
            target.restore_maintenance({"nodes": {}, "last_export": "yesterday"})
        self.assertIsNone(target.last_export)

    def test_the_bssids_agreed_on_are_kept_across_a_restart(self):
        target = runtime()
        hall = Node(UUID(int=77), "Hall", node_type="access_point", radio_bssids="02:00:00:00:00:09@5")
        target.topology = Topology([hall])
        target.named_access_points.agreed = {"02:00:00:00:00:09": str(hall.node_id), "02:00:00:00:00:08": str(hall.node_id)}
        kept = target.maintenance_payload()
        self.assertEqual(kept["agreed_bssids"], {"02:00:00:00:00:09": str(hall.node_id)}, "one the topology no longer declares is dropped")
        target.named_access_points.agreed = {}
        target.restore_maintenance({**kept, "nodes": {}})
        self.assertEqual(target.named_access_points.agreed, kept["agreed_bssids"])
        with self.assertLogs(maintenance_state._LOGGER, "WARNING"):
            target.restore_maintenance({"nodes": {}, "agreed_bssids": {"02:00:00:00:00:09": 3}})
        self.assertEqual(target.named_access_points.agreed, {})

    def test_withdrawal_and_restore(self):
        target = runtime()
        target.refresh = MagicMock()
        target.set_switched_off(NODE, True)
        target.set_switched_off(NODE, False)
        self.assertEqual(target.switched_off, {})
        target.restore_maintenance({"nodes": {}, "switched_off": {str(NODE): 50}})
        self.assertEqual(target.switched_off, {NODE: 50})
        for damaged in ({"switched_off": []}, {"switched_off": {"not-a-uuid": 1, str(NODE): "soon"}}):
            with self.subTest(data=damaged), self.assertLogs(maintenance_state._LOGGER, "WARNING"):
                target.restore_maintenance(damaged)
            self.assertEqual(target.switched_off, {})


class RefreshGuardTests(unittest.TestCase):
    def test_failure_is_reported_once_then_cleared_on_recovery(self):
        target = runtime()
        calls = []

        def failing():
            calls.append(None)
            if len(calls) < 3:
                raise KeyError("private-entity-id")

        with patch.object(target, "_refresh", failing), \
                patch.object(coordinator.ir, "async_create_issue") as create, \
                patch.object(coordinator.ir, "async_delete_issue") as delete, \
                self.assertLogs(coordinator._LOGGER, "ERROR") as logs:
            target.refresh()
            target.refresh()
            self.assertEqual(len(calls), 2)
            create.assert_called_once()
            placeholders = create.call_args.kwargs["translation_placeholders"]
            self.assertEqual(placeholders["error"], "KeyError")
            self.assertTrue(placeholders["location"].startswith("test_runtime.py:"))
            self.assertEqual(len(logs.output), 1)
            # The exception message can quote entity data: it must not reach the log.
            self.assertNotIn("private-entity-id", logs.output[0])
            target.refresh()
            delete.assert_called_once_with(target.hass, "ha_network_center",
                                           "supervision_refresh_failed_synthetic-entry")
            self.assertIsNone(target.refresh_failure)


class SubscriptionUnloadTests(unittest.TestCase):
    def test_close_subscriptions_runs_each_closer_once(self):
        target = runtime()
        closers = [MagicMock(), MagicMock()]
        target.subscription_closers.update(closers)
        target.close_subscriptions()
        target.close_subscriptions()
        for close in closers:
            close.assert_called_once_with()
        self.assertEqual(target.subscription_closers, set())


class DisplayOptionTests(unittest.TestCase):
    def test_changed_animation_preference_refreshes_once(self):
        target = runtime()
        with patch.object(Runtime, "refresh") as refresh:
            target.apply_display_options({"status_animations": False})
            target.apply_display_options({"status_animations": False})
        self.assertFalse(target.animations)
        refresh.assert_called_once()
        with patch.object(Runtime, "refresh") as refresh:
            target.apply_display_options({})
        self.assertTrue(target.animations)
        refresh.assert_called_once()



class SupervisionOptionTests(unittest.TestCase):
    def test_pause_resume_detaches_watchers_and_keeps_incidents(self):
        target = runtime()
        target.snapshot = {"configuration_revision": 0}
        incidents = target.incidents.copy()
        with patch.object(target, "_publish"), patch.object(target, "_refresh") as refresh, \
                patch.object(coordinator, "async_track_time_interval") as timer:
            target.apply_supervision_options({"supervision_enabled": False, "supervision_changed_at": 100})
            self.assertEqual(target.paused_since, 100)
            refresh.assert_called_once_with()
            timer.assert_not_called()
            target.apply_supervision_options({"supervision_enabled": True, "supervision_changed_at": 110})
            self.assertIsNone(target.paused_since)
            self.assertEqual(target.resumed_at, 110)
            timer.assert_called_once()
            self.assertEqual(target.incidents, incidents)

    def test_settings_reach_the_journal_and_invalid_values_fall_back(self):
        target = runtime()
        with patch.object(Runtime, "refresh") as refresh:
            target.apply_supervision_options({"failure_grace_seconds": 30, "connectivity_max_age_default": 600,
                                              "incident_retention_days": 7, "incident_history_limit": 50})
        refresh.assert_called_once()
        self.assertEqual((target.journal.retention_seconds, target.journal.max_resolved), (7 * 86400, 50))
        self.assertEqual(target.supervision["failure_grace_seconds"], 30)
        # Out-of-range or wrongly typed values never stop supervision: the default applies.
        with patch.object(Runtime, "refresh"):
            target.apply_supervision_options({"failure_grace_seconds": -5, "incident_history_limit": True})
        self.assertEqual((target.supervision["failure_grace_seconds"], target.supervision["incident_history_limit"]),
                         (120, 500))


if __name__ == "__main__":
    unittest.main()

class EvidenceTests(unittest.TestCase):
    def test_detailed_nodes_join_the_evidence_kept_out_of_the_snapshot(self):
        target = runtime()
        target.snapshot = {"nodes": [{"node_id": str(NODE), "name": "Client"}, {"node_id": "other", "name": "Other"}]}
        target.node_evidence = {str(NODE): {"wifi_evidence": {"bssid": {"entity": "sensor.synthetic_radio", "at": 5}}}}
        rows = target.detailed_nodes()
        self.assertEqual(rows[0]["wifi_evidence"]["bssid"]["at"], 5)
        self.assertEqual(rows[1], {"node_id": "other", "name": "Other"})
        self.assertNotIn("wifi_evidence", target.snapshot["nodes"][0], "the published row is left untouched")


class NetworkChangeTests(unittest.TestCase):
    def test_return_and_observed_roaming(self):
        target = runtime()
        a, b = UUID(int=2), UUID(int=3)
        target.topology = Topology([Node(NODE, "Client"), Node(a, "First"), Node(b, "Second")])
        current = {"node_id": str(NODE), "own_status": "offline", "source": "ping", "link": "wifi",
                   "radio_ap": str(a), "observed_bssid": "first"}
        payload = {"nodes": [current]}
        with patch.object(alert_delivery, "record_change") as record:
            target._record_transitions(payload, 0)
            target._record_transitions({"nodes": [{**current, "own_status": "online"}]}, 86399)
            record.assert_not_called()
            target._record_transitions(payload, 86400)
            target.snapshot = {"nodes": [dict(current), {"node_id": str(a), "name": "First"}]}
            current.update(own_status="online", observed_bssid="second", radio_ap=str(b))
            # The evidence behind a roaming is kept beside the snapshot, not published in it.
            target.node_evidence = {str(NODE): {"wifi_evidence": {"bssid": {"entity": "sensor.synthetic_radio"}}}}
            target._record_transitions(payload, 172800)
            self.assertEqual([call.args[2] for call in record.call_args_list], ["returned", "ap_changed"])
            self.assertEqual(record.call_args.kwargs["sources"], ["sensor.synthetic_radio"])
            self.assertEqual(record.call_args.kwargs["before"], "First")
            record.reset_mock()
            target.node_evidence = {str(NODE): {"wifi_evidence": {}}}
            target._record_transitions(payload, 172801)
            record.assert_not_called()


class PublishTests(unittest.TestCase):
    def test_a_failing_subscriber_keeps_the_revision_from_none_of_the_others(self):
        rt = runtime()
        seen = []

        def failing():
            raise RuntimeError("synthetic")

        rt.listeners = {failing}
        rt.listeners.add(lambda: seen.append(rt.revision))
        before = rt.revision
        with patch.object(snapshot_publisher, "snapshot_delta", return_value=None), \
                self.assertLogs(snapshot_publisher._LOGGER, "WARNING"):
            rt._publish({"nodes": []}, False)
        self.assertEqual(seen, [before + 1])


class UnloadTests(unittest.IsolatedAsyncioTestCase):
    async def test_disk_error_still_saves_other_stores_and_removes_panel(self):
        from unittest.mock import AsyncMock
        from custom_components import ha_network_center as integration
        hass, entry, rt = MagicMock(), MagicMock(), runtime()
        entry.runtime_data = rt
        rt.node_entities.wait = AsyncMock()
        rt.inventory_monitor = AsyncMock()
        rt.digests.store = AsyncMock()
        rt.absence_store = AsyncMock()
        rt.maintenance_store = AsyncMock()
        rt.digests.store.async_save.side_effect = OSError
        hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
        with patch.object(integration.frontend, "async_remove_panel") as panel, patch.object(integration.frontend, "remove_extra_js_url") as js, \
                patch.object(rt, "clear_refresh_issue"), patch.object(rt.source_repairs, "clear"), self.assertLogs(integration._LOGGER,"ERROR"):
            self.assertTrue(await integration.async_unload_entry(hass,entry))
        rt.absence_store.async_save.assert_awaited_once()
        rt.maintenance_store.async_save.assert_awaited_once()
        panel.assert_called_once()
        js.assert_called_once()

    async def test_pass_counters_waiting_for_their_write_are_written_by_the_unload(self):
        from unittest.mock import AsyncMock
        from custom_components import ha_network_center as integration
        hass, entry, rt = MagicMock(), MagicMock(), runtime()
        entry.runtime_data = rt
        rt.node_entities.wait = AsyncMock()
        rt.inventory_monitor = AsyncMock()
        for store in ("absence_store", "maintenance_store"):
            setattr(rt, store, AsyncMock())
        rt.digests.store = AsyncMock()
        rt.run_log.store = AsyncMock()
        rt.run_log.store.async_delay_save = MagicMock()
        rt.run_log.add("discovery", 1_000_000.0, {"runs": 1})
        rt.deliveries.store = MagicMock(async_save=AsyncMock())
        rt.deliveries.note("absence", "delivered")
        rt.alert_shown = ("NAS no longer answers", "Since 12:00")
        hass.config_entries.async_unload_platforms = AsyncMock(return_value=True)
        with patch.object(integration.frontend, "async_remove_panel"), patch.object(integration.frontend, "remove_extra_js_url"), \
                patch.object(rt, "clear_refresh_issue"), patch.object(rt.source_repairs, "clear"), patch.object(alert_delivery, "persistent_notification") as shown:
            self.assertTrue(await integration.async_unload_entry(hass, entry))
        shown.async_dismiss.assert_called_once()
        self.assertIsNone(rt.alert_shown, "nobody follows what is down any more")
        rt.run_log.store.async_save.assert_awaited_once_with({"days": rt.run_log.days})
        self.assertFalse(rt.run_log.pending)
        rt.deliveries.store.async_save.assert_awaited_once_with(rt.deliveries.last)
        self.assertTrue(rt.deliveries.closed, "a send that ends after the unload is told to nobody")


class RecordedLastAnswerTests(unittest.IsolatedAsyncioTestCase):
    """An equipment silent before the integration kept its last answer gets one from Recorder."""

    def silent_runtime(self, entity="binary_sensor.synthetic_ping", mode=None):
        node = Node(node_id=NODE, name="Printer", state_entity=entity, kuma_mode=mode)
        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            target = Runtime(MagicMock(), Topology([node]), "synthetic-entry", None)
        target.health = {NODE: MagicMock(own="offline")}
        target.refresh = MagicMock()
        target.maintenance_store = MagicMock()
        return target

    async def test_silent_equipment_is_dated_once(self):
        target = self.silent_runtime()
        with patch.object(coordinator, "recorded_last_answers", AsyncMock(return_value={NODE: 1000.0})) as read:
            await target.seed_last_answers()
        read.assert_awaited_once_with(target.hass, {NODE: ("binary_sensor.synthetic_ping",)})
        self.assertEqual(target.last_answer, {NODE: 1000.0})
        target.refresh.assert_called_once()
        target.maintenance_store.async_delay_save.assert_called_once()

    async def test_equipment_still_in_its_grace_period_is_dated(self):
        # At Home Assistant's start a silent equipment reads as unknown until its grace ends.
        target = self.silent_runtime()
        target.health = {NODE: MagicMock(own="unknown")}
        with patch.object(coordinator, "recorded_last_answers", AsyncMock(return_value={NODE: 1000.0})) as read:
            await target.seed_last_answers()
        read.assert_awaited_once_with(target.hass, {NODE: ("binary_sensor.synthetic_ping",)})
        self.assertEqual(target.last_answer, {NODE: 1000.0})

    async def test_a_known_answer_is_kept(self):
        target = self.silent_runtime()
        target.last_answer = {NODE: 2000.0}
        with patch.object(coordinator, "recorded_last_answers", AsyncMock(return_value={})) as read:
            await target.seed_last_answers()
        read.assert_awaited_once_with(target.hass, {})
        self.assertEqual(target.last_answer, {NODE: 2000.0})
        target.refresh.assert_not_called()

    async def test_equipment_known_through_its_trackers_is_dated_by_those_of_the_network(self):
        target = self.silent_runtime(None)
        trackers = [{"entity_id": "device_tracker.router", "kind": "router", "quality": "unlisted", "gone": True},
                    {"entity_id": "device_tracker.phone", "kind": "gps", "quality": "stale"},
                    {"entity_id": "device_tracker.off", "kind": "scan", "quality": "disabled"}]
        evidence = {"connectivity": {"quality": "not_configured"}, "trackers": trackers}
        target.node_evidence = {str(NODE): {"source_diagnostics": {**evidence, "presence": {"provider": "tracker", "quality": "away"}}}}
        with patch.object(coordinator, "recorded_last_answers", AsyncMock(return_value={NODE: 1000.0})) as read:
            await target.seed_last_answers()
            read.assert_awaited_once_with(target.hass, {NODE: ("device_tracker.router",)})
            self.assertEqual((target.last_seen, target.last_answer), ({NODE: 1000.0}, {}), "a sighting is no host answer")
            await target.seed_last_answers()
            self.assertEqual(read.await_args.args[1], {}, "dated once")
            # An equipment its trackers see now has nothing to date.
            target.last_seen, target.node_evidence = {}, {str(NODE): {"source_diagnostics": evidence}}
            await target.seed_last_answers()
            self.assertEqual(read.await_args.args[1], {})

    async def test_the_earliest_write_asked_holds_whatever_moves_after_it(self):
        target = self.silent_runtime(None)
        saves = target.maintenance_store.async_delay_save
        # The time of an answer moves at every reading; a maintenance is set, and the readings go on.
        for delay in (GROUPED_WRITE_SECONDS, GROUPED_WRITE_SECONDS, 1, 300, GROUPED_WRITE_SECONDS):
            target.save_kept(delay)
        self.assertEqual([call.args[1] for call in saves.call_args_list], [GROUPED_WRITE_SECONDS, 1])
        # The store writes: what is asked after it is another write.
        target.last_seen = {NODE: 1030.0}
        self.assertEqual(saves.call_args.args[0]()["last_seen"], {str(NODE): 1030.0})
        target.save_kept(300)
        self.assertEqual(saves.call_args.args[1], 300)

    async def test_a_sighting_is_written_once_the_equipment_is_gone_and_survives_a_restart(self):
        target = self.silent_runtime(None)

        def read(at, home, kind="router"):
            seen = Observation("device_tracker.x", "registry_tracker", NODE, Source.DEVICE, at, at + 300, home, entity_id="device_tracker.x")
            target._date_sighting(NODE, seen, [{"entity_id": "device_tracker.x", "kind": kind, "quality": "observed", "home": home, "decides": True}])
        read(900.0, True, "gps")
        self.assertEqual(target.last_seen, {}, "a position says nothing of the network")
        for at in (1000.0, 1030.0, 1015.0):
            read(at, True)
        self.assertEqual(target.last_seen, {NODE: 1030.0})
        saves = target.maintenance_store.async_delay_save
        saves.assert_called_once_with(target._kept_to_write, GROUPED_WRITE_SECONDS)
        read(1060.0, False)
        target._date_sighting(NODE, None, [])
        self.assertEqual([call.args[1] for call in saves.call_args_list], [GROUPED_WRITE_SECONDS, 300], "a departure is written soon, once")
        self.assertEqual(target.last_seen, {NODE: 1030.0})
        stored = target.maintenance_payload()
        self.assertEqual(stored["last_seen"], {str(NODE): 1030.0})
        again = self.silent_runtime(None)
        with self.assertLogs(maintenance_state._LOGGER, "WARNING"):
            again.restore_maintenance({**stored, "last_seen": {**stored["last_seen"], "bad": 1.0, str(UUID(int=9)): "never"}})
        self.assertEqual(again.last_seen, {NODE: 1030.0}, "a damaged time is set aside alone")

    async def test_service_probes_are_not_read(self):
        target = self.silent_runtime("sensor.synthetic_kuma_status")
        with patch.object(coordinator, "recorded_last_answers", AsyncMock(return_value={})) as read:
            await target.seed_last_answers()
        read.assert_awaited_once_with(target.hass, {})

    async def test_recorder_failure_leaves_the_runtime_unchanged(self):
        target = self.silent_runtime()
        failure = AsyncMock(side_effect=coordinator.SQLAlchemyError("synthetic"))
        with patch.object(coordinator, "recorded_last_answers", failure):
            await target.seed_last_answers()
        self.assertEqual(target.last_answer, {})
        target.refresh.assert_not_called()


class PublishedPowerTests(unittest.TestCase):
    """Power is published again only when it moves by 1 W or 5 %, whichever is larger."""

    def test_small_variations_keep_the_published_value(self):
        published = refresh_readings.published_power({NODE: 2.4}, {NODE: 2.6})
        self.assertEqual(published, {NODE: 2.4})
        self.assertEqual(refresh_readings.published_power({NODE: 100.0}, {NODE: 104.9}), {NODE: 100.0})

    def test_a_real_change_is_published(self):
        self.assertEqual(refresh_readings.published_power({NODE: 2.4}, {NODE: 3.5}), {NODE: 3.5})
        self.assertEqual(refresh_readings.published_power({NODE: 100.0}, {NODE: 106.0}), {NODE: 106.0})

    def test_first_and_lost_readings(self):
        other = UUID(int=2)
        self.assertEqual(refresh_readings.published_power({}, {NODE: 7.25}), {NODE: 7.25})
        self.assertEqual(refresh_readings.published_power({NODE: 7.25, other: 3.0}, {NODE: 7.5}), {NODE: 7.25})


class NodeSetupTests(unittest.TestCase):
    """The configuration summary published for the Administration equipment table."""

    def test_tracking_presence_and_own_settings(self):
        base = Node(node_id=uuid4(), name="Synthetic")
        self.assertEqual(node_setup(base)["tracking"], "supervise")
        self.assertEqual(node_setup(base)["presence"], "none")
        self.assertEqual(node_setup(base), {"tracking": "supervise", "presence": "none"}, "defaults are omitted")
        self.assertEqual(node_setup(Node(node_id=uuid4(), name="Z", grace_period=0))["grace_period"], 0,
                         "a zero grace period is a setting")
        self.assertEqual(node_setup(Node(node_id=uuid4(), name="A", importance="ignored"))["tracking"], "observe")
        self.assertEqual(node_setup(Node(node_id=uuid4(), name="B", inventory_hidden=True))["tracking"], "ignore")
        self.assertEqual(node_setup(Node(node_id=uuid4(), name="C", ip=IPv4Address("192.0.2.4")))["presence"], "internal_ping")
        # A switch or an access point without a source of its own answers through what it carries, as its health says.
        for role, carries, presence in (("switch", True, "children"), ("access_point", True, "children"), ("switch", False, "none"), ("server", True, "none")):
            with self.subTest(role=role, carries=carries):
                self.assertEqual(node_setup(Node(node_id=uuid4(), name="E", node_type=role), carries)["presence"], presence)
        self.assertEqual(node_setup(Node(node_id=uuid4(), name="F", node_type="switch", state_entity="binary_sensor.synthetic"), True)["presence"], "entity")
        self.assertEqual(node_setup(Node(node_id=uuid4(), name="G", node_type="switch", strict=True), True)["presence"], "none",
                         "a strict record only takes the source imposed on it")
        kuma = node_setup(Node(node_id=uuid4(), name="D", state_source=Source.KUMA, state_entity="sensor.synthetic",
                               service_entities=("sensor.a", "sensor.b"), individual_delay=True, absence_alert_minutes=30,
                               sleepy=True))
        self.assertEqual((kuma["presence"], kuma["services"], kuma["absence_alert_minutes"], kuma["intermittent"]),
                         ("uptime_kuma", 2, 30, True))


class OrganizationCacheTests(unittest.TestCase):
    """Areas, labels and hardware are read from the registries once, until one of them changes."""

    def test_read_once_then_again_after_a_registry_change(self):
        node = Node(node_id=uuid4(), name="Synthetic")
        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            target = Runtime(MagicMock(), Topology([node]), "synthetic-entry", None)
        with patch.object(node_rows, "organization", return_value={"area": "Office", "labels": [], "model": None}) as read:
            self.assertEqual(target._organization(node), {"area": "Office"})
            self.assertEqual(target._organization(node), {"area": "Office"})
            self.assertEqual(read.call_count, 1)
            target.forget_organizations()
            target._organization(node)
            self.assertEqual(read.call_count, 2)
