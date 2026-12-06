"""Verify offline and live binding reconciliation without modifying external entities."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from custom_components.ha_network_center import lifecycle


class LifecycleTests(TestCase):
    def setUp(self):
        self.hass = MagicMock()
        self.hass.states.get.return_value = None
        self.registry = MagicMock()
        self.registry.async_get.return_value = None
        self.registry.entities.get_entry.return_value = None
        self.registry.deleted_entities = {}
        for module in (lifecycle.er, lifecycle.dr, lifecycle.ar, lifecycle.lr):
            mock = self.enterContext(patch.object(module, "async_get"))
            if module is lifecycle.er:
                mock.return_value = self.registry
            else:
                registry = mock.return_value
                for name in ("async_get", "async_get_area", "async_get_label"):
                    getattr(registry, name).return_value = None

    def test_deleted_offline_source_across_nodes_wan_and_organization(self):
        old = "sensor.radio"
        node = {key:old for key in lifecycle.ENTITY_FIELDS}
        node.update(service_entities=[old,"sensor.alive"],tracker_router_id="router",
                    kuma_mode="service",state_source="uptime_kuma",device_id="device",area_id="area",label_ids=["label"])
        options = {key:old for key in lifecycle.WAN_FIELDS.values()}
        options[lifecycle.EXCLUDED_DEVICES] = ["device"]
        original = {"nodes":[node],lifecycle.IDENTITIES:{old:"registry-id"},
                    "bound_registry_objects":{"device":["device"],"area":["area"],"label":["label"]}}
        entry = SimpleNamespace(data=original,options=options)
        data, updated = lifecycle.reconcile(self.hass,entry)
        self.assertEqual(data["nodes"],[{"service_entities":["sensor.alive"],"label_ids":[]}])
        self.assertEqual(updated,{lifecycle.EXCLUDED_DEVICES:[]})
        self.assertFalse(data[lifecycle.IDENTITIES])
        self.assertIn(old,entry.data["nodes"][0]["service_entities"])
        self.assertEqual(lifecycle.reconcile(self.hass,SimpleNamespace(data=data,options=updated)),(data,updated))

    def test_rename_and_reuse_obey_original_identity(self):
        old, new = "sensor.old", "sensor.renamed"
        self.registry.entities.get_entry.return_value = SimpleNamespace(id="original",entity_id=new)
        self.registry.async_get.return_value = SimpleNamespace(id="replacement",entity_id=old)
        entry = SimpleNamespace(data={"nodes":[{"ssid_entity":old,"service_entities":[old]}],
                                      lifecycle.IDENTITIES:{old:"original"}}, options={"wan_download_entity":old})
        data, options = lifecycle.reconcile(self.hass,entry)
        self.assertEqual(data["nodes"],[{"ssid_entity":new,"service_entities":[new]}])
        self.assertEqual(data[lifecycle.IDENTITIES],{new:"original"})
        self.assertEqual(options["wan_download_entity"],new)
        self.registry.entities.get_entry.return_value = None
        self.assertNotIn("ssid_entity", lifecycle.reconcile(self.hass,entry)[0]["nodes"][0])

    def test_legacy_tombstone_and_unregistered_source(self):
        self.registry.deleted_entities = {1:SimpleNamespace(entity_id="sensor.deleted")}
        entry = SimpleNamespace(data={"nodes":[{"ssid_entity":"sensor.deleted","power_sensor":"sensor.not_loaded"}]},options={})
        self.assertEqual(lifecycle.reconcile(self.hass,entry)[0]["nodes"],[{"power_sensor":"sensor.not_loaded"}])
        self.hass.states.get.return_value = object()
        self.assertEqual(lifecycle.reconcile(self.hass,entry)[0],entry.data)
