"""WebSocket commands: availability guard and the life cycle of topology subscriptions."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.history import readings
from custom_components.ha_network_center.panel import equipment_commands, inventory_commands, report_commands, settings_commands, websocket_api
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.model.thresholds import DEFAULTS as THRESHOLDS


def connection():
    """Build an administrator connection that records what the frontend would receive."""
    target = MagicMock()
    target.user.is_admin = True
    target.subscriptions = {}
    return target


def hass_with(*entries):
    return SimpleNamespace(config_entries=SimpleNamespace(async_entries=lambda domain: list(entries)))


def loaded_runtime():
    runtime = SimpleNamespace(listeners=set(), subscription_closers=set(), revision=3, last_delta=None,
                              get_snapshot=lambda: {"revision": 3}, thresholds=dict(THRESHOLDS),
                              assembled_generation=0)
    return runtime, SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=runtime)


class AvailabilityTests(unittest.TestCase):
    def test_requests_fail_cleanly_while_the_integration_is_not_loaded(self):
        stopped = SimpleNamespace(state=ConfigEntryState.NOT_LOADED, runtime_data=object())
        unprepared = SimpleNamespace(state=ConfigEntryState.LOADED)
        for entries in ((), (stopped,), (unprepared,)):
            with self.subTest(entries=entries):
                target = connection()
                self.assertIsNone(websocket_api._entry(hass_with(*entries), target, {"id": 7}))
                target.send_error.assert_called_once()
                self.assertEqual(target.send_error.call_args.args[:2], (7, "not_loaded"))

    def test_loaded_entry_is_returned(self):
        _, entry = loaded_runtime()
        target = connection()
        self.assertIs(websocket_api._entry(hass_with(entry), target, {"id": 1}), entry)
        target.send_error.assert_not_called()


class DisplayTests(unittest.TestCase):
    def test_animation_preference_is_stored_once_and_confirmed(self):
        _, entry = loaded_runtime()
        entry.options = {"show_sidebar_panel": True}
        hass = hass_with(entry)
        hass.config_entries.async_update_entry = MagicMock()
        target = connection()
        settings_commands.set_display(hass, target, {"id": 4, "type": "ha_network_center/set_display", "animations": False})
        hass.config_entries.async_update_entry.assert_called_once_with(
            entry, options={"show_sidebar_panel": True, "status_animations": False})
        target.send_result.assert_called_once_with(4, {"animations": False, "appearance": "integration"})
        # Saving the value already stored does not touch the entry.
        entry.options = {"status_animations": False}
        hass.config_entries.async_update_entry.reset_mock()
        settings_commands.set_display(hass, connection(), {"id": 5, "type": "ha_network_center/set_display", "animations": False})
        hass.config_entries.async_update_entry.assert_not_called()
        # The colours change alone, the animation preference stays as stored.
        target = connection()
        settings_commands.set_display(hass, target, {"id": 6, "type": "ha_network_center/set_display", "appearance": "home_assistant"})
        hass.config_entries.async_update_entry.assert_called_once_with(
            entry, options={"status_animations": False, "appearance": "home_assistant"})
        target.send_result.assert_called_once_with(6, {"animations": False, "appearance": "home_assistant"})


class SupervisionTests(unittest.TestCase):
    def test_supervision_settings_are_stored_once_and_confirmed(self):
        _, entry = loaded_runtime()
        entry.options = {"status_animations": False}
        hass = hass_with(entry)
        hass.config_entries.async_update_entry = MagicMock()
        settings = {"failure_grace_seconds": 300, "connectivity_max_age_default": 120,
                    "incident_retention_days": 90, "incident_history_limit": 1000}
        target = connection()
        settings_commands.set_supervision(hass, target, {"id": 6, "type": "ha_network_center/set_supervision", **settings})
        hass.config_entries.async_update_entry.assert_called_once_with(
            entry, options={"status_animations": False, **settings})
        target.send_result.assert_called_once_with(6, settings)
        entry.options = dict(settings)
        hass.config_entries.async_update_entry.reset_mock()
        settings_commands.set_supervision(hass, connection(), {"id": 7, "type": "ha_network_center/set_supervision", **settings})
        hass.config_entries.async_update_entry.assert_not_called()
        # The hour the interrogation cycle opens at: stored as sent, removed once cleared.
        settings_commands.set_supervision(hass, connection(), {"id": 8, "type": "ha_network_center/set_supervision",
                                                               "probe_interval_hours": 6, "probe_start_hour": 3})
        self.assertEqual(hass.config_entries.async_update_entry.call_args.kwargs["options"],
                         {**settings, "probe_interval_hours": 6, "probe_start_hour": 3})
        entry.options = {**settings, "probe_start_hour": 3}
        settings_commands.set_supervision(hass, connection(), {"id": 9, "type": "ha_network_center/set_supervision",
                                                               "probe_start_hour": None})
        self.assertNotIn("probe_start_hour", hass.config_entries.async_update_entry.call_args.kwargs["options"])

    def test_an_interrogation_asked_by_hand_starts_the_address_monitor(self):
        runtime, entry = loaded_runtime()
        runtime.address_monitor = MagicMock()
        target = connection()
        settings_commands.interrogate_now(hass_with(entry), target, {"id": 10, "type": "ha_network_center/interrogate_now"})
        runtime.address_monitor.interrogate_now.assert_called_once_with()
        target.send_result.assert_called_once_with(10, {"requested": True})
        runtime.address_monitor = None
        refused = connection()
        settings_commands.interrogate_now(hass_with(entry), refused, {"id": 11, "type": "ha_network_center/interrogate_now"})
        self.assertEqual(refused.send_error.call_args.args[1], "unavailable")


class SubscriptionTests(unittest.TestCase):
    def subscribe(self, removals=False):
        runtime, entry = loaded_runtime()
        target = connection()
        websocket_api.subscribe_topology(hass_with(entry), target,
                                         {"id": 5, "type": "ha_network_center/subscribe_topology", "incremental": True,
                                          "removals": removals})
        return runtime, target

    def test_subscription_sends_a_snapshot_then_stops_on_request(self):
        runtime, target = self.subscribe()
        target.send_result.assert_called_once_with(5)
        target.send_event.assert_called_once_with(5, {"revision": 3})
        self.assertEqual(len(runtime.listeners), 1)
        target.subscriptions[5]()
        self.assertEqual(runtime.listeners, set())
        self.assertEqual(runtime.subscription_closers, set())

    def test_unload_tells_the_browser_to_subscribe_again(self):
        runtime, target = self.subscribe()
        next(iter(runtime.subscription_closers))()
        target.send_event.assert_called_with(5, {"unloaded": True})
        self.assertNotIn(5, target.subscriptions)
        self.assertEqual(runtime.listeners, set())

    def test_matching_delta_is_sent_instead_of_a_full_snapshot(self):
        runtime, target = self.subscribe()
        runtime.last_delta = {"base_revision": 3, "revision": 4}
        runtime.revision = 4
        next(iter(runtime.listeners))()
        target.send_event.assert_called_with(5, {"base_revision": 3, "revision": 4})
        # A delta that does not start from the browser's revision falls back to the snapshot.
        runtime.last_delta = {"base_revision": 1, "revision": 5}
        next(iter(runtime.listeners))()
        target.send_event.assert_called_with(5, {"revision": 3})

    def test_a_delta_that_removes_fields_goes_to_browsers_that_apply_removals_only(self):
        removing = {"base_revision": 3, "revision": 4, "node_changes": {}, "changes": {}, "node_removed": {"n": ["silent"]}}
        for removals, expected in ((True, removing), (False, {"revision": 3})):
            with self.subTest(removals=removals):
                runtime, target = self.subscribe(removals)
                runtime.last_delta = removing
                next(iter(runtime.listeners))()
                target.send_event.assert_called_with(5, expected)


if __name__ == "__main__":
    unittest.main()


class InflightTests(unittest.IsolatedAsyncioTestCase):
    async def test_recorder_read_shared_across_cancelled_client(self):
        import asyncio
        import inspect
        from unittest.mock import patch
        runtime, entry = loaded_runtime()
        runtime.wan_settings = {}
        runtime.quality_reads = {}
        runtime.quality_cache = {}
        entry.entry_id = "demo"
        hass = hass_with(entry)
        hass.config = SimpleNamespace(components={"recorder"})
        job = asyncio.get_running_loop().create_future()
        recorder = MagicMock()
        recorder.async_add_executor_job.return_value = job
        first, second = connection(), connection()
        request = inspect.unwrap(report_commands.network_quality)
        registry = MagicMock()
        registry.async_get_entity_id.return_value = "sensor.synthetic_status"
        with patch("homeassistant.components.recorder.get_instance",return_value=recorder), patch.object(websocket_api.er,"async_get",return_value=registry):
            clients = [asyncio.create_task(request(hass,target,{"id":i,"days":30})) for i,target in enumerate((first,second))]
            await asyncio.sleep(0)
            clients[0].cancel()
            with self.assertRaises(asyncio.CancelledError):
                await clients[0]
            job.set_result({"metrics":{}})
            await clients[1]
        recorder.async_add_executor_job.assert_called_once()
        second.send_result.assert_called_once_with(1, {"metrics":{}})
        self.assertFalse(runtime.quality_reads)
        # The same report asked again within minutes is answered without reading Recorder.
        third = connection()
        with patch("homeassistant.components.recorder.get_instance",return_value=recorder), patch.object(websocket_api.er,"async_get",return_value=registry):
            await request(hass, third, {"id": 3, "days": 30})
        recorder.async_add_executor_job.assert_called_once()
        third.send_result.assert_called_once_with(3, {"metrics":{}})

    async def test_a_read_started_before_a_threshold_change_is_neither_joined_nor_kept(self):
        import asyncio
        import inspect
        from unittest.mock import patch
        runtime, entry = loaded_runtime()
        runtime.wan_settings, runtime.quality_reads, runtime.quality_cache = {}, {}, {}
        entry.entry_id = "demo"
        hass = hass_with(entry)
        hass.config = SimpleNamespace(components={"recorder"})
        former, current = asyncio.get_running_loop().create_future(), asyncio.get_running_loop().create_future()
        recorder = MagicMock()
        recorder.async_add_executor_job.side_effect = [former, current]
        request = inspect.unwrap(report_commands.network_quality)
        registry = MagicMock()
        registry.async_get_entity_id.return_value = "sensor.synthetic_status"
        first, second = connection(), connection()
        with patch("homeassistant.components.recorder.get_instance", return_value=recorder), \
                patch.object(websocket_api.er, "async_get", return_value=registry):
            started = asyncio.create_task(request(hass, first, {"id": 1, "days": 7}))
            await asyncio.sleep(0)
            # The thresholds change while the report is read (as forget_assembled_days does).
            runtime.quality_cache.clear()
            runtime.assembled_generation += 1
            again = asyncio.create_task(request(hass, second, {"id": 2, "days": 7}))
            await asyncio.sleep(0)
            self.assertEqual(recorder.async_add_executor_job.call_count, 2, "a request under the new thresholds reads again")
            former.set_result({"metrics": {"latency": 3000}})
            await started
            self.assertFalse(runtime.quality_cache, "the report read with the former thresholds is not kept")
            current.set_result({"metrics": {"latency": 20}})
            await again
        first.send_result.assert_called_once_with(1, {"metrics": {"latency": 3000}})
        second.send_result.assert_called_once_with(2, {"metrics": {"latency": 20}})
        self.assertEqual([result for _, result in runtime.quality_cache.values()], [{"metrics": {"latency": 20}}])

    async def test_a_failed_quality_read_answers_unavailable(self):
        import asyncio
        import inspect
        from unittest.mock import patch
        runtime, entry = loaded_runtime()
        runtime.wan_settings, runtime.quality_reads, runtime.quality_cache = {}, {}, {}
        entry.entry_id = "demo"
        hass = hass_with(entry)
        hass.config = SimpleNamespace(components={"recorder"})
        job = asyncio.get_running_loop().create_future()
        job.set_exception(RuntimeError("synthetic database message"))
        recorder = MagicMock()
        recorder.async_add_executor_job.return_value = job
        target = connection()
        request = inspect.unwrap(report_commands.network_quality)
        with patch("homeassistant.components.recorder.get_instance", return_value=recorder), \
                patch.object(readings.er, "async_get"), self.assertLogs(readings._LOGGER, "WARNING") as logs:
            await request(hass, target, {"id": 7, "days": 7})
        target.send_error.assert_called_once_with(7, "unavailable", "Recorder read failed")
        self.assertNotIn("synthetic database message", "\n".join(logs.output), "the message never reaches the log")
        self.assertFalse(runtime.quality_cache, "a failure is not kept")

    async def test_identity_read_rejected_after_source_policy_change(self):
        import inspect
        from unittest.mock import patch
        runtime, entry = loaded_runtime()
        runtime.snapshot = {"nodes":[]}
        entry.options = {inventory_commands.DISABLED_SOURCES:["arp"]}
        entry.data = {"nodes":[]}
        hass, target = hass_with(entry), connection()
        row = {"key":"demo","node":None,"ips":[],"macs":[],"identity":[],"ip_conflict":False}
        async def change_policy(*args, **kwargs):
            entry.options = {inventory_commands.DISABLED_SOURCES:["arp","ssdp"]}
            return {}
        with patch.object(inventory_commands, "inventory_preview"), patch.object(inventory_commands, "presentation",return_value={"rows":[row]}), \
                patch.object(inventory_commands,"describe_network_identity", side_effect=change_policy):
            await inspect.unwrap(inventory_commands.inventory_identity)(hass,target,{"id":1,"key":"demo","profile":{"model":"demo"},"expected":{}})
        target.send_error.assert_called_once_with(1,"stale","Refresh identity")
        self.assertNotIn("identity_profiles",entry.options)


class PlacementTests(unittest.TestCase):
    """A client placed under an access point, refused when its attachment changed since the window saw it."""

    ROOT, AP, OTHER_AP, PHONE = (str(UUID(int=value)) for value in (11, 12, 13, 14))

    def setup(self):
        nodes = [
            {"node_id": self.ROOT, "name": "Router", "node_type": "router", "is_root": True},
            {"node_id": self.AP, "name": "Access point", "node_type": "access_point", "parent_id": self.ROOT, "link": "wired"},
            {"node_id": self.OTHER_AP, "name": "Other access point", "node_type": "access_point", "parent_id": self.ROOT,
             "link": "wired"},
            {"node_id": self.PHONE, "name": "Phone", "parent_id": self.ROOT, "link": "wifi"},
        ]
        runtime = SimpleNamespace(update_topology=MagicMock(), observer_id=None, topology=parse_nodes(nodes))
        entry = SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=runtime, entry_id="entry", data={"nodes": nodes})
        updates = []
        hass = hass_with(entry)
        hass.config_entries.async_update_entry = lambda target, data: updates.append(data)
        return hass, updates

    def setUp(self):
        patcher = patch.object(websocket_api, "record_change")
        patcher.start()
        self.addCleanup(patcher.stop)

    def place(self, hass, request_id, **extra):
        target = connection()
        websocket_api.place_clients(hass, target, {"id": request_id, "target": self.AP, "mode": "wifi", "node": self.PHONE, **extra})
        return target

    def test_a_placement_seen_before_another_window_moved_the_client_is_refused(self):
        hass, updates = self.setup()
        token = self.place(hass, 1).send_result.call_args.args[1]["confirmation"]
        # The window saw the phone under the other access point; it is under the router now.
        stale = {self.PHONE: {"parent_id": self.OTHER_AP, "link": "wifi"}}
        target = self.place(hass, 2, confirmation=token, selected=[self.PHONE], previous=stale)
        self.assertEqual(target.send_error.call_args.args[:2], (2, "settings_changed"))
        self.assertEqual(updates, [], "nothing is written")
        target = self.place(hass, 3, confirmation=token, selected=[self.PHONE], previous={})
        self.assertEqual(target.send_error.call_args.args[:2], (3, "settings_changed"), "a client the window did not see is refused")
        seen = {self.PHONE: {"parent_id": self.ROOT, "link": "wifi"}}
        target = self.place(hass, 4, confirmation=token, selected=[self.PHONE], previous=seen)
        target.send_result.assert_called_once_with(4, {"applied": 1})
        self.assertEqual(updates[0]["nodes"][3]["parent_id"], self.AP)

    def test_a_client_moved_to_another_router_network_meanwhile_is_refused(self):
        # A client declared on a router's network alone has no parent: moved to another router's
        # network by another window, it keeps its parent and its link, so only the router tells.
        hass, updates = self.setup()
        entry = hass.config_entries.async_entries("ha_network_center")[0]
        nodes = entry.data["nodes"]
        second = str(UUID(int=15))
        nodes.append({"node_id": second, "name": "Second router", "node_type": "router", "parent_id": self.ROOT, "link": "wired"})
        phone = next(node for node in nodes if node["node_id"] == self.PHONE)
        phone.pop("parent_id")
        phone["assigned_router_id"] = second
        entry.runtime_data.topology = parse_nodes(nodes)
        preview = self.place(hass, 1).send_result.call_args.args[1]
        self.assertEqual(preview["rows"][0]["seen"], {"parent_id": None, "link": "wifi", "router_id": second},
                         "the preview tells the router network the client is declared on")
        token = preview["confirmation"]
        # The window saw the phone on the first router's network.
        stale = {self.PHONE: {"parent_id": None, "link": "wifi", "router_id": self.ROOT}}
        target = self.place(hass, 2, confirmation=token, selected=[self.PHONE], previous=stale)
        self.assertEqual(target.send_error.call_args.args[:2], (2, "settings_changed"))
        self.assertEqual(updates, [], "nothing is written")
        # A browser that predates the field is checked on the parent and the link alone.
        older = {self.PHONE: {"parent_id": None, "link": "wifi"}}
        target = self.place(hass, 3, confirmation=token, selected=[self.PHONE], previous=older)
        target.send_result.assert_called_once_with(3, {"applied": 1})

    def test_a_placement_without_previous_is_checked_by_its_token_alone(self):
        hass, updates = self.setup()
        token = self.place(hass, 1).send_result.call_args.args[1]["confirmation"]
        target = self.place(hass, 2, confirmation=token, selected=[self.PHONE])
        target.send_result.assert_called_once_with(2, {"applied": 1})
        self.assertEqual(len(updates), 1, "a browser that predates the field keeps working")


class AlertRuleListTests(unittest.TestCase):
    def test_rules_carry_current_scope_names(self):
        import inspect
        from unittest.mock import patch
        runtime, entry = loaded_runtime()
        entry.data = {"nodes": [{"node_id": "n1", "name": "NAS"}]}
        entry.options = {"alert_rules": {"area:cellar": {"minutes": 10}, "device:n1": {"minutes": 2}}}
        hass, target = hass_with(entry), connection()
        areas = MagicMock()
        areas.async_list_areas.return_value = [SimpleNamespace(id="cellar", name="Cellar")]
        labels = MagicMock()
        labels.async_list_labels.return_value = []
        with patch("homeassistant.helpers.area_registry.async_get", return_value=areas), \
                patch("homeassistant.helpers.label_registry.async_get", return_value=labels):
            inspect.unwrap(settings_commands.list_alert_rules)(hass, target, {"id": 3})
        rules = target.send_result.call_args.args[1]["rules"]
        self.assertEqual([(rule["scope"], rule["name"]) for rule in rules], [("device:n1", "NAS"), ("area:cellar", "Cellar")])



class AlertRecipientTests(unittest.TestCase):
    """The recipients of the alerts are changed one at a time, on the list in force."""

    PHONE, TABLET, MAIL = "notify.demo_phone", "notify.demo_tablet", "notify.demo_mail"

    def change(self, targets, *changes, known=(PHONE, TABLET, MAIL), **more):
        """Play the changes one after the other; answers the options as they end and the connection."""
        _, entry = loaded_runtime()
        entry.options = {"alert_targets": list(targets)} if targets else {}
        hass, target = hass_with(entry), connection()
        hass.states = SimpleNamespace(get=lambda entity_id: entity_id in known or None)
        hass.config_entries.async_update_entry = MagicMock(side_effect=lambda item, options: setattr(item, "options", options))
        for number, (entity_id, chosen) in enumerate(changes, 1):
            equipment_commands.set_alerts(hass, target, {"id": number, "recipient": {"entity_id": entity_id, "chosen": chosen}, **more})
        return entry.options, target, hass.config_entries.async_update_entry

    def test_two_changes_made_before_the_first_one_shows_never_undo_each_other(self):
        options, target, _ = self.change((self.PHONE, self.TABLET), (self.PHONE, False), (self.TABLET, False))
        self.assertEqual(options, {})
        self.assertEqual(target.send_result.call_args.args[1]["targets"], [])
        options, _, _ = self.change((self.PHONE,), (self.TABLET, True), (self.MAIL, True), (self.PHONE, False))
        self.assertEqual(options, {"alert_targets": [self.TABLET, self.MAIL]})

    def test_a_recipient_already_as_asked_writes_nothing(self):
        for asked in ((self.PHONE, True), (self.TABLET, False)):
            with self.subTest(asked=asked):
                options, target, written = self.change((self.PHONE,), asked)
                written.assert_not_called()
                self.assertEqual(options, {"alert_targets": [self.PHONE]})
                self.assertEqual(target.send_result.call_args.args[1]["targets"], [self.PHONE])

    def test_a_recipient_that_left_home_assistant_can_be_taken_out_but_not_chosen(self):
        gone = "notify.demo_gone"
        options, target, _ = self.change((gone, self.PHONE), (self.TABLET, True), (gone, False))
        self.assertEqual(options, {"alert_targets": [self.PHONE, self.TABLET]})
        target.send_error.assert_not_called()
        options, target, written = self.change((self.PHONE,), (gone, True))
        self.assertEqual(target.send_error.call_args.args[:2], (1, "unknown_recipient"))
        written.assert_not_called()

    def test_a_list_holds_ten_recipients_at_most(self):
        full = [f"notify.demo_{number}" for number in range(10)]
        _, target, written = self.change(full, (self.PHONE, True))
        self.assertEqual(target.send_error.call_args.args[:2], (1, "invalid_format"))
        written.assert_not_called()

    def test_the_other_settings_of_the_same_message_are_saved_with_it(self):
        options, _, written = self.change((), (self.PHONE, True), quiet=["22:00", "07:00"])
        self.assertEqual(options, {"alert_targets": [self.PHONE], "alert_quiet_start": "22:00", "alert_quiet_end": "07:00"})
        written.assert_called_once()


class EquipmentCommandTests(unittest.TestCase):
    """Commands that act on one equipment check that it is still in the graph first."""

    NODE = UUID(int=7)

    def loaded(self):
        runtime = SimpleNamespace(topology=SimpleNamespace(nodes={self.NODE: object()}), set_switched_off=MagicMock(),
                                  get_snapshot=lambda: {"revision": 9})
        return runtime, SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=runtime)

    def test_switched_off_applies_to_a_known_equipment(self):
        runtime, entry = self.loaded()
        target = connection()
        websocket_api.set_switched_off(hass_with(entry), target, {"id": 2, "node_id": str(self.NODE), "enabled": True})
        runtime.set_switched_off.assert_called_once_with(self.NODE, True)
        target.send_result.assert_called_once_with(2, {"revision": 9})

    def test_switched_off_rejects_an_equipment_that_left_the_graph(self):
        runtime, entry = self.loaded()
        target = connection()
        websocket_api.set_switched_off(hass_with(entry), target, {"id": 3, "node_id": str(UUID(int=8)), "enabled": True})
        runtime.set_switched_off.assert_not_called()
        self.assertEqual(target.send_error.call_args.args[:2], (3, "not_found"))

    def test_network_control_goes_through_the_shared_option(self):
        _, entry = self.loaded()
        target = connection()
        with patch.object(settings_commands, "set_network_control") as apply:
            settings_commands.update_network_control(hass_with(entry), target, {"id": 5, "key": "automatic_discovery", "enabled": True})
        apply.assert_called_once()
        self.assertEqual(apply.call_args.args[1:], (entry, "automatic_discovery", True))
        target.send_result.assert_called_once_with(5, True)


class BulkUpdateTests(unittest.TestCase):
    """Administration › Equipment: several records changed in one validated write."""

    ROOT, SWITCH, PRINTER, CAMERA = (str(UUID(int=value)) for value in (1, 2, 3, 4))

    def setup(self, observer=None):
        nodes = [
            {"node_id": self.ROOT, "name": "Router", "node_type": "router", "is_root": True},
            {"node_id": self.SWITCH, "name": "Switch", "node_type": "switch", "parent_id": self.ROOT, "link": "wired"},
            {"node_id": self.PRINTER, "name": "Printer", "parent_id": self.ROOT, "link": "wired", "speed_mbps": 1000},
            {"node_id": self.CAMERA, "name": "Camera", "parent_id": self.SWITCH, "link": "wired"},
        ]
        runtime = SimpleNamespace(update_topology=MagicMock(), observer_id=None)
        entry = SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=runtime, entry_id="entry",
                                data={"nodes": nodes, "observer_node_id": observer})
        updates = []
        hass = hass_with(entry)
        hass.config_entries.async_update_entry = lambda target, data: updates.append(data)
        return hass, entry, updates

    def records(self, data):
        return {node["node_id"]: node for node in data["nodes"]}

    def setUp(self):
        patcher = patch.object(websocket_api, "record_change")
        self.journal = patcher.start()
        self.addCleanup(patcher.stop)

    def test_move_and_tracking_apply_together(self):
        hass, entry, updates = self.setup()
        target = connection()
        websocket_api.update_nodes(hass, target, {"id": 1, "node_ids": [self.PRINTER], "parent_id": self.SWITCH,
                                                  "link": "wifi", "tracking": "observe"})
        # The Journal tells the move with both parents and the tracking change.
        self.assertEqual([(call.args[2], call.kwargs["before"], call.kwargs["after"]) for call in self.journal.call_args_list],
                         [("equipment_moved", "Router", "Switch"), ("tracking_changed", "supervise", "observe")])
        target.send_result.assert_called_once_with(1, {"updated": 1})
        printer = self.records(updates[0])[self.PRINTER]
        self.assertEqual((printer["parent_id"], printer["link"], printer["importance"]), (self.SWITCH, "wifi", "ignored"))
        self.assertNotIn("speed_mbps", printer, "a wireless link carries no declared Ethernet speed")
        entry.runtime_data.update_topology.assert_called_once()

    def test_a_loop_or_an_ignored_parent_is_refused_without_writing(self):
        hass, _, updates = self.setup()
        target = connection()
        websocket_api.update_nodes(hass, target, {"id": 2, "node_ids": [self.SWITCH], "parent_id": self.CAMERA})
        self.assertEqual(target.send_error.call_args.args[:2], (2, "invalid_topology"))
        target = connection()
        websocket_api.update_nodes(hass, target, {"id": 3, "node_ids": [self.SWITCH], "tracking": "ignore"})
        self.assertEqual(target.send_error.call_args.args[:2], (3, "in_use"))
        target = connection()
        websocket_api.update_nodes(hass, target, {"id": 4, "node_ids": [self.SWITCH, self.CAMERA], "tracking": "ignore"})
        target.send_result.assert_called_once_with(4, {"updated": 2})
        self.assertEqual(len(updates), 1, "only the accepted change was written")

    def test_an_attachment_changed_since_the_window_opened_is_refused(self):
        hass, entry, updates = self.setup()
        printer = self.records(entry.data)[self.PRINTER]
        seen = {"parent_id": printer.get("parent_id"), "link": printer.get("link")}
        target = connection()
        websocket_api.update_nodes(hass, target, {"id": 9, "node_ids": [self.PRINTER], "parent_id": self.SWITCH, "link": "wired",
                                                  "previous": {self.PRINTER: {**seen, "parent_id": self.SWITCH}}})
        self.assertEqual(target.send_error.call_args.args[:2], (9, "settings_changed"))
        self.assertEqual(updates, [], "nothing is written")
        target = connection()
        websocket_api.update_nodes(hass, target, {"id": 10, "node_ids": [self.PRINTER], "parent_id": self.SWITCH, "link": "wired",
                                                  "previous": {self.PRINTER: seen}})
        target.send_result.assert_called_once_with(10, {"updated": 1})
        # The router network a window saw is compared too, when the window says which.
        target = connection()
        printer = self.records(entry.data)[self.PRINTER]
        now = {"parent_id": printer.get("parent_id"), "link": printer.get("link")}
        websocket_api.update_nodes(hass, target, {"id": 11, "node_ids": [self.PRINTER], "link": "wifi",
                                                  "previous": {self.PRINTER: {**now, "router_id": self.SWITCH}}})
        self.assertEqual(target.send_error.call_args.args[:2], (11, "settings_changed"),
                         "the record is on no router's network alone: a window that saw one is out of date")
        target = connection()
        websocket_api.update_nodes(hass, target, {"id": 12, "node_ids": [self.PRINTER], "link": "wifi",
                                                  "previous": {self.PRINTER: {**now, "router_id": None}}})
        target.send_result.assert_called_once_with(12, {"updated": 1})

    def test_access_point_unknown_is_set_and_cleared(self):
        hass, entry, updates = self.setup()
        target = connection()
        websocket_api.update_nodes(hass, target, {"id": 7, "node_ids": [self.PRINTER], "access_point_unknown": True})
        target.send_result.assert_called_once_with(7, {"updated": 1})
        self.assertIs(self.records(updates[0])[self.PRINTER]["access_point_unknown"], True)
        self.assertFalse(self.journal.called, "accepting an unknown access point is not a move")
        entry.data = updates[0]
        target = connection()
        websocket_api.update_nodes(hass, target, {"id": 8, "node_ids": [self.PRINTER], "access_point_unknown": False})
        self.assertNotIn("access_point_unknown", self.records(updates[1])[self.PRINTER])

    def test_unknown_records_and_empty_changes_are_refused(self):
        hass, _, updates = self.setup()
        target = connection()
        websocket_api.update_nodes(hass, target, {"id": 5, "node_ids": [str(UUID(int=9))], "tracking": "observe"})
        self.assertEqual(target.send_error.call_args.args[:2], (5, "not_found"))
        target = connection()
        websocket_api.update_nodes(hass, target, {"id": 6, "node_ids": [self.PRINTER]})
        self.assertEqual(target.send_error.call_args.args[:2], (6, "invalid_format"))
        self.assertFalse(updates)
