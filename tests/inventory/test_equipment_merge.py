"""Equipment identity, graph transitions, and isolation of disabled evidence."""
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import UUID

from homeassistant.loader import DATA_INTEGRATIONS

from custom_components.ha_network_center.inventory.equipment_merge import MERGED_NODES, merge_plan
from custom_components.ha_network_center.const import REPORT_REVIEWS
from custom_components.ha_network_center.sources.provider_settings import SourceStates, device_enabled, source_catalog


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.keep, self.old, self.child = [str(UUID(int=n)) for n in range(1, 4)]
        self.data = {"nodes": [
            {"node_id": self.keep, "name": "Primary", "device_id": "one", "service_entities": ["sensor.one"]},
            {"node_id": self.old, "name": "Secondary", "device_id": "two", "service_entities": ["sensor.two"]},
            {"node_id": self.child, "name": "Leaf", "parent_id": self.old},
        ], "observer_node_id": self.old}

    def test_preview_conflict_then_redirect(self):
        options = {REPORT_REVIEWS: {"z": {"owner": self.old, "status": "confirmed"}}, MERGED_NODES: {"earlier": self.old},
                   "agents": {"02005e00aa01": {"followed": [self.child, self.old, self.keep]}}}
        preview, _, _ = merge_plan(self.data, options, self.keep, self.old, {})
        self.assertFalse(preview["ready"])
        self.assertEqual(preview["conflicts"], {"device_id": ["one", "two"]})
        plan, doc, opts = merge_plan(self.data, options, self.keep, self.old, {"device_id": "secondary"})
        self.assertTrue(plan["ready"])
        self.assertNotEqual(preview["token"], plan["token"])
        self.assertEqual(plan["services"], ["sensor.one", "sensor.two"])
        self.assertEqual(plan["moved"], ["Leaf"])
        self.assertEqual(doc["observer_node_id"], self.keep)
        self.assertEqual(doc["nodes"][1]["parent_id"], self.keep)
        self.assertEqual(opts[MERGED_NODES], {"earlier": self.keep, self.old: self.keep})
        self.assertEqual(opts["agents"], {"02005e00aa01": {"followed": [self.child, self.keep]}}, "an agent follows the survivor, once")
        self.assertEqual(opts[REPORT_REVIEWS]["one"]["owner"], self.keep)
        self.assertEqual(opts[REPORT_REVIEWS]["z"]["owner"], self.keep)
        self.assertEqual(self.data["nodes"][2]["parent_id"], self.old)

    def test_a_survivor_below_the_removed_record_takes_its_parent_alone(self):
        router = str(UUID(int=9))
        first, second = self.data["nodes"][:2]
        self.data["nodes"].append({"node_id": router, "name": "Router", "node_type": "router"})
        first.update(parent_id=self.old, tracker_router_id=self.old, device_id="two")
        second.update(parent_id=router, tracker_router_id=router)
        choices = {"parent_id": "primary", "tracker_router_id": "primary"}
        _, doc, _ = merge_plan(self.data, {}, self.keep, self.old, choices)
        survivor = next(record for record in doc["nodes"] if record["node_id"] == self.keep)
        self.assertEqual((survivor["parent_id"], survivor.get("tracker_router_id")), (router, None), "it hangs from what carried the removed record")
        # Below nothing else, the survivor stands at the top.
        del second["parent_id"], second["tracker_router_id"]
        _, doc, _ = merge_plan(self.data, {}, self.keep, self.old, {})
        self.assertNotIn("parent_id", next(record for record in doc["nodes"] if record["node_id"] == self.keep))

    def test_declared_address_ranges_merge_as_declarations(self):
        static = [["192.168.1.2", "192.168.1.9"]]
        for record, dhcp in ((self.data["nodes"][0], ["192.168.1.50", "192.168.1.99"]),
                             (self.data["nodes"][1], ["192.168.1.100", "192.168.1.199"])):
            record.update(node_type="router", ip="192.168.1.1", static_ranges=static, dhcp_range=dhcp)
        preview, _, _ = merge_plan(self.data, {}, self.keep, self.old, {"device_id": "primary"})
        self.assertEqual(preview["conflicts"]["dhcp_range"], [["192.168.1.50", "192.168.1.99"], ["192.168.1.100", "192.168.1.199"]],
                         "two different DHCP ranges are a choice, never four addresses")
        self.assertNotIn("static_ranges", preview["conflicts"], "two equal static ranges merge as one")
        plan, doc, _ = merge_plan(self.data, {}, self.keep, self.old, {"device_id": "primary", "dhcp_range": "secondary"})
        self.assertTrue(plan["ready"])
        survivor = next(node for node in doc["nodes"] if node["node_id"] == self.keep)
        self.assertEqual((survivor["dhcp_range"], survivor["static_ranges"]),
                         (["192.168.1.100", "192.168.1.199"], static))

    def test_the_identity_typed_on_the_removed_record_is_not_lost(self):
        options = {"identity_profiles": {self.old: {"manufacturer": "Former", "model": "Synthetic 1"}, self.keep: {"manufacturer": "Kept"}}}
        _, _, merged = merge_plan(self.data, options, self.keep, self.old, {"device_id": "primary"})
        self.assertEqual(merged["identity_profiles"], {self.keep: {"manufacturer": "Kept", "model": "Synthetic 1"}})
        _, _, merged = merge_plan(self.data, {}, self.keep, self.old, {"device_id": "primary"})
        self.assertNotIn("identity_profiles", merged)

    def test_rule_transfer_conflicts_and_preview_invalidation(self):
        choices = {"device_id": "primary"}
        rules = {f"device:{self.old}": {"minutes": 5}, f"network:{self.old}": {"minutes": 30}}
        preview, _, options = merge_plan(self.data, {"alert_rules":rules}, self.keep, self.old, choices)
        self.assertTrue(preview["ready"])
        self.assertEqual(options["alert_rules"], {f"device:{self.keep}":{"minutes":5}, f"network:{self.keep}":{"minutes":30}})
        rules[f"network:{self.old}"]["minutes"] = 60
        revised, _, _ = merge_plan(self.data, {"alert_rules":rules}, self.keep, self.old, choices)
        self.assertNotEqual(preview["token"], revised["token"])
        rules[f"device:{self.keep}"] = {"minutes": 10}
        conflict, _, _ = merge_plan(self.data, {"alert_rules":rules}, self.keep, self.old, choices)
        self.assertFalse(conflict["ready"])
        for side, minutes in [("primary", 10), ("secondary", 5)]:
            plan, _, options = merge_plan(self.data, {"alert_rules":rules}, self.keep, self.old,
                                          {**choices, "device_alert_rule":side})
            self.assertTrue(plan["ready"])
            self.assertEqual(options["alert_rules"][f"device:{self.keep}"]["minutes"], minutes)

    def test_a_confirmation_holds_while_another_equipment_changes(self):
        """What a third record keeps of itself decides nothing in a merge; what hangs from what, and the two records, do."""
        choices = {"device_id": "primary"}
        def token():
            return merge_plan(self.data, {}, self.keep, self.old, choices)[0]["token"]
        first, second, leaf = self.data["nodes"]
        shown = token()
        leaf.update(ip="192.0.2.44", name="Renamed leaf")
        self.assertEqual(token(), shown)
        self.assertEqual(next(node for node in merge_plan(self.data, {}, self.keep, self.old, choices)[1]["nodes"]
                              if node["node_id"] == self.child)["ip"], "192.0.2.44", "and it is merged as it is now")
        for record, change in ((leaf, {"parent_id": self.keep}), (first, {"ip": "192.0.2.1"}), (second, {"icon": "mdi:lan"}),
                               (self.data, {"observer_node_id": self.keep})):
            with self.subTest(change=change):
                former = dict(record)
                record.update(change)
                self.assertNotEqual(token(), shown)
                record.clear()
                record.update(former)
        self.data["nodes"].append({"node_id": str(UUID(int=8)), "name": "Newcomer"})
        self.assertNotEqual(token(), shown)

    def test_refuse_invalid_pair_and_stale_field_choices(self):
        for other, choices in [(self.keep, {}), ("missing", {}), (self.old, {"invalid": "primary"})]:
            with self.assertRaises(ValueError):
                merge_plan(self.data, {}, self.keep, other, choices)


class SourcePolicyTests(unittest.TestCase):
    def test_filters_before_state_read_and_preserves_other_provider(self):
        hass = Mock()
        policy = SourceStates(hass, {"ping"})
        with patch("custom_components.ha_network_center.sources.provider_settings.er.async_get") as registry:
            registry.return_value.async_get.return_value.platform = "ping"
            self.assertIsNone(policy.get("binary_sensor.demo"))
            hass.states.get.assert_not_called()
            registry.return_value.async_get.return_value.platform = "demo_router"
            self.assertEqual(policy.get("device_tracker.demo"), hass.states.get.return_value)
            def sensor(platform, domain, name, cls=None, unit=None):
                return SimpleNamespace(platform=platform, entity_id=f"{domain}.{name}", domain=domain, device_id="one",
                                       disabled_by=None, device_class=cls, original_device_class=None, unit_of_measurement=unit,
                                       original_name=name, translation_key=None, unique_id=name)
            items = [sensor("demo_router", "device_tracker", "client"), sensor("nmap_tracker", "device_tracker", "host"),
                     sensor("lunar_phase", "sensor", "duration", "duration", "s"),
                     sensor("forecast_solar", "sensor", "power", "power", "W")]
            registry.return_value.entities = {e.entity_id: e for e in items}
            hass.states.get.return_value.attributes = {"source_type": "router"}
            hass.config.components = {e.platform for e in items}
            hass.config_entries.async_entries.return_value = []
            with patch("custom_components.ha_network_center.sources.provider_settings.dr.async_get") as devices:
                devices.return_value.devices = [SimpleNamespace(id="one", disabled_by=None, connections=set(), identifiers=set(), config_entries=set())]
                devices.return_value.child_devices = []
                config = SimpleNamespace(data={}, options={})
                hass.data = {DATA_INTEGRATIONS: {}}
                listing = {r["key"]: r for r in source_catalog(hass, config)}
                self.assertEqual(listing["nmap_tracker"]["state"], "used")
                self.assertEqual(listing["demo_router"]["provides"], ["tracker"])
                self.assertNotIn("lunar_phase", listing)
                self.assertNotIn("forecast_solar", listing)
                config.options["disabled_network_sources"] = ["nmap_tracker"]
                config.data["nodes"] = [{"power_sensor": "sensor.power"}]
                listing = {r["key"]: r for r in source_catalog(hass, config)}
                self.assertEqual(listing["forecast_solar"]["provides"], ["power"])
                self.assertEqual(listing["nmap_tracker"]["state"], "available")
        dev = SimpleNamespace(config_entries=["entry"])
        hass.config_entries.async_get_entry.return_value.domain = "ping"
        self.assertFalse(device_enabled(hass, dev, {"ping"}))
        self.assertTrue(device_enabled(hass, dev, {"other"}))
