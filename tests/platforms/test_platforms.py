"""Native entity platforms, diagnostics and repairs, exercised on a synthetic runtime."""

import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType

from custom_components.ha_network_center import binary_sensor, diagnostics, event, repairs, sensor, switch

try:  # The scanner base class arrived with the Core release the integration is qualified on.
    from custom_components.ha_network_center import device_tracker
except ImportError:
    device_tracker = None
from custom_components.ha_network_center.const import DOMAIN, NETWORK_CONTROLS, VERSION
from custom_components.ha_network_center.entity import NodeEntity
from custom_components.ha_network_center.model.models import Status

NODE = UUID(int=1)


def health(effective=Status.ONLINE, own=Status.ONLINE, reason="observed", source=None, read=None):
    """A health evaluation with only the fields the entities read."""
    return SimpleNamespace(effective=effective, own=own, reason=reason, confidence="confirmed",
                           source=source, maintenance_inherited=False, read=read)


def synthetic_runtime(**values):
    """A runtime carrying the fields entities read, without Home Assistant behind it."""
    runtime = SimpleNamespace(
        entry_id="entry", listeners=set(), last_delta=None, health={}, inventory_values={}, node_power={}, branches={},
        incidents={}, maintenance={}, global_maintenance=False, revision=7, snapshot={"nodes": []},
        lan_summary=SimpleNamespace(status="ok", payload=lambda: {"counts": {"online": 1}}),
        wan={"status": "online", "quality": {"connectivity": "observed"}, "metrics": {"latency": 12}},
        set_maintenance=MagicMock(), journal=SimpleNamespace(resolved=[1, 2]),
    )
    runtime.__dict__.update(values)
    runtime.detailed_nodes = lambda: runtime.snapshot["nodes"]
    return runtime


def node():
    return SimpleNamespace(node_id=NODE, name="Synthetic Client")


class EntityLifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_entity_writes_only_when_its_state_changes(self):
        runtime = synthetic_runtime()
        entity = sensor.TopologySensor(runtime, "entry", "active_incidents")
        # The published state outside an entity platform: availability, value and attributes.
        entity._entity_state = lambda: (True, entity.native_value, entity.extra_state_attributes)
        entity.async_write_ha_state = MagicMock()
        entity.async_on_remove = MagicMock()
        await entity.async_added_to_hass()
        self.assertIn(entity._updated, runtime.listeners)
        entity._updated()
        entity.async_write_ha_state.assert_not_called()
        runtime.incidents = {"one": object()}
        entity._updated()
        entity.async_write_ha_state.assert_called_once()
        entity._unsubscribe()
        self.assertNotIn(entity._updated, runtime.listeners)

    async def test_a_change_of_unrecorded_attributes_alone_is_not_written(self):
        runtime = synthetic_runtime()
        status = sensor.WanStatus(runtime, "entry")
        reading = {"value": ("online", {"quality": {"download": "observed"}, "metrics": {"download": 1.0}})}
        status._entity_state = lambda: (True, *reading["value"])
        status.async_write_ha_state = MagicMock()
        status.async_on_remove = MagicMock()
        await status.async_added_to_hass()
        for rate in (2.0, 3.0, 4.0):
            reading["value"] = ("online", {"quality": {"download": "observed"}, "metrics": {"download": rate}})
            status._updated()
        status.async_write_ha_state.assert_not_called()
        reading["value"] = ("online", {"quality": {"download": "expired"}, "metrics": {"download": 4.0}})
        status._updated()
        self.assertEqual(status.async_write_ha_state.call_count, 1, "a recorded attribute is written at once")
        reading["value"] = ("offline", {"quality": {"download": "expired"}, "metrics": {"download": 5.0}})
        status._updated()
        self.assertEqual(status.async_write_ha_state.call_count, 2, "a status change is written at once, with the rate of that moment")
        self.assertEqual(status._published_state[2]["metrics"], {"download": 5.0})

    def test_node_entity_follows_only_deltas_that_concern_it(self):
        runtime = synthetic_runtime(health={NODE: health()})
        entity = sensor.NodeStatus(runtime, "entry", node())
        self.assertTrue(entity.entity_id.startswith("sensor.ha_network_center_synthetic_client"))
        entity._entity_state = lambda: (True, entity.native_value, entity.extra_state_attributes)
        entity._published_state = (True, "stale", None)
        entity.async_write_ha_state = MagicMock()
        runtime.last_delta = {"node_changes": {"other": {}}}
        entity._updated()
        entity.async_write_ha_state.assert_not_called()
        runtime.last_delta = {"node_changes": {str(NODE): {"effective_status": "online"}}}
        entity._updated()
        entity.async_write_ha_state.assert_called_once()
        # A row that only lost fields concerns its entities too.
        entity._published_state = (True, "stale", None)
        runtime.last_delta = {"node_changes": {}, "node_removed": {str(NODE): ["silent"]}}
        entity._updated()
        self.assertEqual(entity.async_write_ha_state.call_count, 2)

    def test_identifiers_and_platform_names(self):
        runtime = synthetic_runtime()
        for role, platform in (("presence", "device_tracker"), ("connectivity", "binary_sensor"),
                               ("maintenance", "switch"), ("band", "sensor")):
            entity = NodeEntity(runtime, "entry", node(), role)
            self.assertTrue(entity.entity_id.startswith(platform + "."), role)
            self.assertTrue(entity.unique_id.endswith("_" + role))
            self.assertEqual(next(iter(entity.device_info.identifiers))[0], DOMAIN)
        self.assertFalse(NodeEntity(runtime, "entry", node(), "band").available)


class SensorTests(unittest.TestCase):
    def test_network_sensors(self):
        runtime = synthetic_runtime()
        status = sensor.TopologySensor(runtime, "entry", "status")
        self.assertEqual(status.native_value, "ok")
        self.assertEqual(status.extra_state_attributes["wan"]["status"], "online")
        runtime.wan = {**runtime.wan, "quality": {"connectivity": "not_configured"}}
        self.assertNotIn("wan", status.extra_state_attributes, "an unconfigured WAN adds no attribute")
        count = sensor.TopologySensor(runtime, "entry", "active_incidents")
        self.assertEqual((count.native_value, count.extra_state_attributes), (0, None))
        wan = sensor.WanStatus(runtime, "entry")
        self.assertEqual(wan.native_value, "online")
        self.assertEqual(set(wan.extra_state_attributes), {"quality", "metrics"})

    def test_equipment_sensors(self):
        runtime = synthetic_runtime(health={NODE: health(source=SimpleNamespace(value="ping"))},
                                    node_power={NODE: 4.5},
                                    branches={NODE: SimpleNamespace(status="degraded", payload=lambda: {"counts": {}})},
                                    inventory_values={NODE: {"band": 5, "access_point": "Synthetic AP"}})
        status = sensor.NodeStatus(runtime, "entry", node())
        self.assertEqual(status.native_value, "online")
        self.assertEqual(status.extra_state_attributes["source"], "ping")
        self.assertEqual(status.extra_state_attributes["power_watts"], 4.5)
        branch = sensor.NodeBranch(runtime, "entry", node())
        self.assertTrue(branch.available)
        self.assertEqual((branch.native_value, branch.extra_state_attributes), ("degraded", {"counts": {}}))
        self.assertEqual(sensor.RadioBand(runtime, "entry", node()).native_value, 5)
        self.assertEqual(sensor.ServingAccessPoint(runtime, "entry", node()).native_value, "Synthetic AP")
        runtime.health, runtime.branches = {}, {}
        self.assertIsNone(status.native_value)
        self.assertIsNone(status.extra_state_attributes)
        self.assertFalse(branch.available)
        self.assertIsNone(branch.native_value)

    def test_status_keeps_its_last_known_value_until_evidence_after_a_start(self):
        runtime = synthetic_runtime(health={NODE: health(effective=Status.UNKNOWN, own=Status.UNKNOWN)})
        status = sensor.NodeStatus(runtime, "entry", node())
        status.hass = MagicMock()
        status.async_get_last_state = AsyncMock(return_value=SimpleNamespace(state="offline"))
        with patch.object(sensor, "async_call_later") as later, patch.object(sensor.NodeEntity, "async_added_to_hass", AsyncMock()):
            asyncio.run(status.async_added_to_hass())
        self.assertEqual(later.call_args.args[1], sensor.PENDING_CONFIRMATION_SECONDS)
        self.assertEqual((status.native_value, status.extra_state_attributes["pending_confirmation"]), ("offline", True),
                         "a start keeps the last known status instead of passing through unknown")
        runtime.health = {NODE: health(effective=Status.ONLINE)}
        self.assertEqual((status.native_value, status.extra_state_attributes["pending_confirmation"]), ("online", False))
        runtime.health = {NODE: health(effective=Status.UNKNOWN, own=Status.UNKNOWN)}
        self.assertEqual(status.native_value, "unknown", "once decided, an unknown status is reported as it is")
        # Without any evidence the pending status expires and the sensor reads unknown.
        fresh = sensor.NodeStatus(runtime, "entry", node())
        fresh._pending = "online"
        fresh._updated = MagicMock()
        fresh._expire(None)
        self.assertEqual(fresh.native_value, "unknown")
        fresh._updated.assert_called_once()

    def test_connectivity_and_presence(self):
        runtime = synthetic_runtime()
        connectivity = binary_sensor.NodeConnectivity(runtime, "entry", node())
        unknown = health(effective=Status.UNKNOWN, own=Status.UNKNOWN)
        for state, expected, why in (
                (None, None, "nothing evaluated yet"),
                (health(effective=Status.UNKNOWN, own=Status.UNKNOWN, reason="pending"), None, "a first failure in its grace has no value to keep"),
                (health(), True, "online"),
                (health(effective=Status.UNKNOWN, own=Status.UNKNOWN, reason="pending"), True, "the grace keeps the last value"),
                (health(effective=Status.UNREACHABLE), False, "unreachable is not connected"),
                (health(effective=Status.OFFLINE, own=Status.OFFLINE, reason="pending"), False, "a known failure stands through a new grace"),
                (health(effective=Status.SLEEPING, own=Status.SLEEPING), False, "a sleeping equipment is not connected"),
                (health(effective=Status.POWERED_OFF, own=Status.POWERED_OFF, reason="intentional_power_off"), False, "switched off on purpose"),
                (health(effective=Status.POWERED_OFF, own=Status.POWERED_OFF, reason="power_conflict"), True, "declared off, yet it answers"),
                (health(effective=Status.MAINTENANCE, own=Status.MAINTENANCE, read=Status.ONLINE), True, "maintenance shows what is read"),
                (health(effective=Status.MAINTENANCE, own=Status.MAINTENANCE, read=Status.OFFLINE), False, "maintenance shows what is read"),
                (health(effective=Status.MAINTENANCE, own=Status.MAINTENANCE, read=Status.UNKNOWN), None, "nothing is read under maintenance"),
                (unknown, None, "without evidence nothing is known")):
            runtime.health = {NODE: state} if state else {}
            self.assertIs(connectivity.is_on, expected, why)
        if device_tracker is None:
            return
        presence = device_tracker.InventoryPresence(runtime, "entry", node())
        self.assertIsNone(presence.is_connected, "unknown presence keeps the tracker unknown")
        runtime.inventory_values = {NODE: {"presence": True}}
        self.assertTrue(presence.is_connected)
        runtime.inventory_values = {NODE: {"presence": False}}
        self.assertIs(presence.is_connected, False, "a source that reports the device away makes it not home")


class SwitchTests(unittest.IsolatedAsyncioTestCase):
    async def test_network_controls_write_one_option(self):
        entry = SimpleNamespace(entry_id="entry", options={}, add_update_listener=MagicMock(return_value="undo"))
        control = switch.NetworkControl(entry, "automatic_discovery")
        self.assertEqual(control.unique_id, "entry_automatic_discovery")
        self.assertEqual(control.is_on, NETWORK_CONTROLS["automatic_discovery"])
        control.hass = MagicMock()
        with patch.object(switch, "set_network_control") as write:
            await control.async_turn_on()
            await control.async_turn_off()
        self.assertEqual([call.args[2:] for call in write.call_args_list],
                         [("automatic_discovery", True), ("automatic_discovery", False)])
        control.async_on_remove = MagicMock()
        await control.async_added_to_hass()
        control.async_on_remove.assert_called_once_with("undo")

    async def test_maintenance_switches_change_only_when_needed(self):
        runtime = synthetic_runtime(health={NODE: health()})
        network = switch.MaintenanceSwitch(runtime, "entry")
        await network.async_turn_off()
        await network.async_turn_on()
        runtime.global_maintenance = True
        await network.async_turn_on()
        await network.async_turn_off()
        self.assertEqual([call.args for call in runtime.set_maintenance.call_args_list], [(True,), (False,)])
        runtime.set_maintenance.reset_mock()
        equipment = switch.NodeMaintenance(runtime, "entry", node())
        await equipment.async_turn_on()
        runtime.maintenance = {NODE: None}
        await equipment.async_turn_on()
        await equipment.async_turn_off()
        runtime.health = {}
        await equipment.async_turn_off()
        self.assertEqual([call.args for call in runtime.set_maintenance.call_args_list],
                         [(True, NODE), (False, NODE)], "unavailable equipment is left alone")


class SetupTests(unittest.IsolatedAsyncioTestCase):
    async def test_platforms_register_their_entities(self):
        registry = MagicMock()
        runtime = synthetic_runtime(node_entities=registry)
        entry = SimpleNamespace(entry_id="entry", runtime_data=runtime, options={})
        add = MagicMock()
        platform = SimpleNamespace(async_add_entities=add)
        for module in (sensor, switch, binary_sensor, *([device_tracker] if device_tracker else [])):
            with patch.object(module, "async_get_current_platform", return_value=platform):
                await module.async_setup_entry(MagicMock(), entry, add)
        self.assertEqual(registry.register.call_count, 3)
        self.assertEqual(registry.register_optional.call_count, 3 if device_tracker else 2)
        registry.register_branches.assert_called_once()
        added = [type(item).__name__ for call in add.call_args_list for item in call.args[0]]
        self.assertEqual(added.count("TopologySensor"), 2)
        self.assertEqual(added.count("NetworkControl"), len(NETWORK_CONTROLS))
        self.assertIn("MaintenanceSwitch", added)


class DiagnosticsTests(unittest.IsolatedAsyncioTestCase):
    async def test_counts_only(self):
        runtime = synthetic_runtime(
            health={NODE: health()}, topology=SimpleNamespace(nodes={NODE: None}),
            snapshot={"nodes": [{"node_id": str(NODE), "name": "Synthetic Client",
                                 "source_diagnostics": {"connectivity": {"provider": "ping", "quality": "observed"}}}]})
        result = await diagnostics.async_get_config_entry_diagnostics(MagicMock(), SimpleNamespace(runtime_data=runtime))
        self.assertEqual(result["connectivity_quality_by_provider"], {"ping": {"observed": 1}})
        self.assertEqual((result["node_count"], result["resolved_incident_count"], result["revision"]), (1, 2, 7))
        self.assertNotIn("Synthetic Client", repr(result), "diagnostics carry counts, never names")
        unloaded = await diagnostics.async_get_config_entry_diagnostics(MagicMock(), SimpleNamespace())
        self.assertEqual(unloaded, {"version": VERSION, "loaded": False})

    async def test_one_device_says_what_is_read_of_it_without_naming_anything(self):
        above = str(UUID(int=2))
        private = ("Synthetic Client", "192.0.2.7", "02:00:00:00:00:07", "device_tracker.synthetic", "notify.synthetic", "Synthetic Wi-Fi",
                   "Synthetic page", "sensor.synthetic_time", above)
        row = {"node_id": str(NODE), "name": "Synthetic Client", "node_type": "device", "effective_status": "online", "reason": "tracker",
               "parent_id": above, "network_router_id": above, "ip": "192.0.2.7", "ip_source": "arp",
               "mac_addresses": ["02:00:00:00:00:07"], "observed_ssid": "Synthetic Wi-Fi", "usual_ssid": "Synthetic Wi-Fi",
               "identity": {"manufacturer": "Synthetic Client maker", "manufacturer_source": "oui"}, "snmp_description": "Synthetic page",
               "services": [{"entity_id": "sensor.synthetic_time", "name": "Synthetic page"}],
               "link_quality": {"signal_dbm": -55, "signal_level": "good", "response_entity": "sensor.synthetic_time"},
               "wifi_radios": [{"band_ghz": 5, "networks": [{"ssid": "Synthetic Wi-Fi", "bssid": "02:00:00:00:00:07"}]}],
               "alert": {"minutes": 5, "reason": "important", "targets": ["notify.synthetic"]},
               "source_diagnostics": {"connectivity": {"provider": "tracker", "quality": "observed", "entity_id": "device_tracker.synthetic"},
                                      "trackers": [{"entity_id": "device_tracker.synthetic", "kind": "router", "quality": "observed", "home": True}]}}
        runtime = synthetic_runtime(snapshot={"nodes": [row]}, health={}, topology=SimpleNamespace(nodes={NODE: None}))
        entry = SimpleNamespace(entry_id="entry", runtime_data=runtime)

        def device(identifier):
            return SimpleNamespace(identifiers={("ha_network_center", identifier)})
        result = await diagnostics.async_get_device_diagnostics(MagicMock(), entry, device(f"entry_{NODE}"))
        self.assertEqual(result["equipment"], {"node_type": "device", "effective_status": "online", "reason": "tracker", "ip_source": "arp"})
        self.assertEqual((result["address_count"], result["ip_known"], result["service_count"]), (1, True, 1))
        self.assertEqual(result["identity_sources"], {"manufacturer": "oui", "model": None})
        self.assertEqual(result["trackers"], [{"kind": "router", "quality": "observed", "home": True}])
        self.assertEqual((result["link_quality"], result["radios"], result["alert"]),
                         ({"signal_dbm": -55, "signal_level": "good"}, [{"band_ghz": 5, "network_count": 1}], {"minutes": 5, "reason": "important"}))
        self.assertEqual([told for told in private if told in repr(result)], [])
        # The device of the whole network gives the counters of the integration; a device without a row says so.
        whole = await diagnostics.async_get_device_diagnostics(MagicMock(), entry, device("entry"))
        self.assertEqual(whole["node_count"], 1)
        self.assertEqual(await diagnostics.async_get_device_diagnostics(MagicMock(), entry, device("entry_gone")),
                         {"version": VERSION, "loaded": True, "known": False})
        self.assertEqual(await diagnostics.async_get_device_diagnostics(MagicMock(), SimpleNamespace(entry_id="entry"), device("entry_gone")),
                         {"version": VERSION, "loaded": False, "known": False})


class RepairTests(unittest.IsolatedAsyncioTestCase):
    def flow(self, entry, issue, nodes=(), wan=False):
        hass = MagicMock()
        hass.config_entries.async_get_entry.return_value = entry
        hass.config_entries.options.async_init = AsyncMock(return_value={"type": FlowResultType.FORM, "flow_id": "f1"})
        if entry is not None:
            entry.runtime_data.source_repairs.targets.return_value = (list(nodes), wan)
        flow = repairs.SourceRepairFlow()
        # The flow manager hands the issue to the flow in its context.
        flow.hass, flow.context, flow.data = hass, {"issue_id": "issue"}, {"entry_id": "entry"}
        flow.async_abort = lambda reason, next_flow=None: {"type": "abort", "reason": reason, "next_flow": next_flow}
        flow.async_show_form = lambda **kwargs: {"type": "form", **kwargs}
        registry = MagicMock()
        registry.async_get_issue.return_value = issue
        return flow, registry

    def entry(self):
        return SimpleNamespace(domain=DOMAIN, state=ConfigEntryState.LOADED, entry_id="entry",
                               runtime_data=MagicMock(topology=None, wan_settings={}))

    async def test_missing_entry_or_issue_aborts(self):
        for entry, issue in ((None, object()), (self.entry(), None)):
            flow, registry = self.flow(entry, issue)
            with patch.object(repairs.ir, "async_get", return_value=registry):
                self.assertEqual((await flow.async_step_init())["reason"], "settings_changed")

    async def test_choice_then_options(self):
        issue = SimpleNamespace(translation_placeholders={"count": "1"})
        flow, registry = self.flow(self.entry(), issue, nodes=[node()], wan=True)
        with patch.object(repairs.ir, "async_get", return_value=registry):
            form = await flow.async_step_init()
            self.assertEqual([c["value"] for c in form["data_schema"].schema[next(iter(form["data_schema"].schema))].config["options"]],
                             [str(NODE), "wan"])
            opened = await flow.async_step_init({"target": "wan"})
            self.assertEqual((opened["reason"], opened["next_flow"][1]), ("opening_settings", "f1"))
            self.assertEqual((await flow.async_step_init({"target": "elsewhere"}))["reason"], "settings_changed")
            flow.hass.config_entries.options.async_init.return_value = {"type": FlowResultType.ABORT}
            self.assertEqual((await flow.async_step_init({"target": str(NODE)}))["reason"], "settings_changed")
        self.assertIsInstance(await repairs.async_create_fix_flow(flow.hass, "issue", {}), repairs.SourceRepairFlow)


if __name__ == "__main__":
    unittest.main()


class NetworkChangeTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_start_does_not_write_the_last_change_again(self):
        # Restoring would record one copy of the last change per start; the entity starts unknown instead.
        self.assertIsNone(await event.NetworkChange("entry").async_get_last_event_data())
