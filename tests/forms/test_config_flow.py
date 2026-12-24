"""Options flow validators: WAN line measurements, node sources and graph replacement."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from uuid import UUID

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import State

from custom_components.ha_network_center.config_flow import TopologyOptions
from custom_components.ha_network_center.forms.equipment_form import strands_clients
from custom_components.ha_network_center.const import DOMAIN
from custom_components.ha_network_center.sources.wan import MAX_LINE_ENTITIES

ROUTER = UUID(int=1)


def options(states=(), entries=None):
    """Build an options flow on a synthetic Home Assistant with the given states and registry entries."""
    flow = TopologyOptions.__new__(TopologyOptions)
    known = {state.entity_id: state for state in states}
    flow.hass = SimpleNamespace(states=SimpleNamespace(get=known.get), config_entries=MagicMock())
    registry = SimpleNamespace(async_get=(entries or {}).get)
    return flow, patch("custom_components.ha_network_center.forms.flow_base.er.async_get", return_value=registry)


class LineEntityTests(unittest.TestCase):
    def test_known_external_measurements_are_accepted(self):
        flow, registry = options([State("sensor.line_rate", "1000")])
        with registry:
            self.assertEqual(flow._invalid_line_entities(["sensor.line_rate"]), [])

    def test_unknown_own_and_surplus_entities_are_reported(self):
        own = SimpleNamespace(platform=DOMAIN)
        flow, registry = options([State("sensor.own", "1")], {"sensor.own": own})
        with registry:
            self.assertEqual(flow._invalid_line_entities(["sensor.missing", "sensor.own"]),
                             ["sensor.missing", "sensor.own"])
        extra = [f"sensor.line_{index}" for index in range(MAX_LINE_ENTITIES + 2)]
        flow, registry = options([State(entity_id, "1") for entity_id in extra])
        with registry:
            self.assertEqual(flow._invalid_line_entities(extra), extra[MAX_LINE_ENTITIES:])


class SourceValidationTests(unittest.TestCase):
    def test_connectivity_needs_the_matching_domain_and_device_class(self):
        flow, registry = options([
            State("binary_sensor.router", "on", {"device_class": "connectivity"}),
            State("binary_sensor.door", "off", {"device_class": "door"}),
        ])
        with registry:
            self.assertTrue(flow._valid_source("binary_sensor.router", "connectivity"))
            self.assertFalse(flow._valid_source("binary_sensor.door", "connectivity"))
            self.assertFalse(flow._valid_source("sensor.router", "connectivity"))

    def test_registered_entity_without_state_is_accepted(self):
        # A disabled or not-yet-started entity keeps its place in the configuration.
        flow, registry = options(entries={"switch.plug": SimpleNamespace(platform="tplink")})
        with registry:
            self.assertTrue(flow._valid_source("switch.plug", "switch"))

    def test_measurement_units_are_checked(self):
        flow, registry = options([
            State("sensor.power", "12", {"unit_of_measurement": "W"}),
            State("sensor.power_unknown", "unavailable"),
            State("sensor.temperature", "21", {"unit_of_measurement": "°C"}),
        ])
        with registry:
            self.assertTrue(flow._valid_source("sensor.power", "power"))
            self.assertTrue(flow._valid_source("sensor.power_unknown", "power"))
            self.assertFalse(flow._valid_source("sensor.temperature", "power"))

    def test_own_entities_are_never_sources(self):
        flow, registry = options([State("switch.maintenance", "off")],
                                 {"switch.maintenance": SimpleNamespace(platform=DOMAIN)})
        with registry:
            self.assertFalse(flow._valid_source("switch.maintenance", "switch"))


class GraphReplacementTests(unittest.TestCase):
    def flow(self, state=ConfigEntryState.LOADED, locked=False):
        flow, _ = options()
        runtime = MagicMock()
        runtime.import_lock.locked.return_value = locked
        entry = SimpleNamespace(data={"nodes": []}, options={}, state=state, runtime_data=runtime)
        return flow, entry, runtime

    def records(self):
        return [{"node_id": str(ROUTER), "name": "Router", "is_root": True}]

    def test_graph_is_stored_and_pushed_to_the_runtime(self):
        flow, entry, runtime = self.flow()
        with patch.object(TopologyOptions, "config_entry", entry):
            flow._apply_graph(self.records(), str(ROUTER))
        flow.hass.config_entries.async_update_entry.assert_called_once()
        runtime.update_topology.assert_called_once()
        self.assertEqual(runtime.update_topology.call_args.args[1], ROUTER)

    def test_unknown_observer_and_busy_runtime_are_refused(self):
        flow, entry, _ = self.flow()
        with patch.object(TopologyOptions, "config_entry", entry), self.assertRaisesRegex(ValueError, "observer"):
            flow._apply_graph(self.records(), str(UUID(int=9)))
        for state, locked in ((ConfigEntryState.SETUP_IN_PROGRESS, False), (ConfigEntryState.LOADED, True)):
            with self.subTest(state=state, locked=locked):
                flow, entry, _ = self.flow(state, locked)
                with patch.object(TopologyOptions, "config_entry", entry), self.assertRaisesRegex(ValueError, "progress"):
                    flow._apply_graph(self.records(), None)
                flow.hass.config_entries.async_update_entry.assert_not_called()



class RoleChangeTests(unittest.TestCase):
    def test_a_router_other_records_are_on_the_network_of_cannot_stop_being_one(self):
        router, client = str(ROUTER), str(UUID(int=2))
        original = {"node_id": router, "name": "Synthetic router", "node_type": "router"}
        as_switch = {**original, "node_type": "switch"}
        for field in ("assigned_router_id", "tracker_router_id"):
            with self.subTest(field=field):
                records = {router: original, client: {"node_id": client, "name": "Synthetic phone", field: router}}
                self.assertTrue(strands_clients(original, as_switch, records))
                self.assertTrue(strands_clients(original, {"node_id": router, "name": "No role"}, records), "no role reads as a device")
                self.assertFalse(strands_clients(original, {**original, "node_type": "gateway"}, records))
        alone = {router: original, client: {"node_id": client, "name": "Synthetic phone", "parent_id": router}}
        self.assertFalse(strands_clients(original, as_switch, alone), "a child is not on its network by declaration")
        self.assertFalse(strands_clients({**original, "node_type": "switch"}, {**original, "node_type": "device"},
                                         {router: original, client: {"node_id": client, "tracker_router_id": router}}))


if __name__ == "__main__":
    unittest.main()
