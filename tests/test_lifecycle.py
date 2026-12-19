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

    def test_a_record_follows_its_device_removed_and_created_anew(self):
        devices = lifecycle.dr.async_get.return_value
        mac = "02:00:00:00:00:21"

        def device(key, *connections, identifiers=(), disabled=None):
            return SimpleNamespace(id=key, connections=set(connections), identifiers=set(identifiers), disabled_by=disabled)

        anew = device("anew", (lifecycle.dr.CONNECTION_NETWORK_MAC, "02:00:00:00:00:21"))
        record = {"node_id": "camera", "name": "Synthetic camera", "device_id": "gone", "mac_addresses": [mac]}
        other = {"node_id": "plug", "name": "Synthetic plug", "device_id": "kept"}
        devices.async_get.side_effect = {"anew": anew, "kept": device("kept")}.get

        def reconciled(*found, records=(record, other)):
            devices.devices = list(found)
            notes: list[dict] = []
            entry = SimpleNamespace(data={"nodes": [dict(item) for item in records]}, options={})
            return lifecycle.reconcile(self.hass, entry, notes)[0]["nodes"][0], notes

        linked, notes = reconciled(anew)
        self.assertEqual(linked["device_id"], "anew")
        self.assertEqual(notes, [{"kind": "device_relinked", "key": "camera", "name": "Synthetic camera", "node": "camera", "device": "anew"}])
        # Nothing is guessed: two candidates, a device another record is linked to, this integration's own
        # device, a disabled one or another kind of address leave the record as it is.
        twin = device("twin", (lifecycle.dr.CONNECTION_NETWORK_MAC, mac))
        for found in ((anew, twin), (device("kept", (lifecycle.dr.CONNECTION_NETWORK_MAC, mac)),),
                      (device("own", (lifecycle.dr.CONNECTION_NETWORK_MAC, mac), identifiers=[(lifecycle.DOMAIN, "x")]),),
                      (device("off", (lifecycle.dr.CONNECTION_NETWORK_MAC, mac), disabled="user"),),
                      (device("radio", (lifecycle.dr.CONNECTION_BLUETOOTH, mac)),), ()):
            with self.subTest(found=[item.id for item in found]):
                kept, notes = reconciled(*found)
                self.assertEqual((kept["device_id"], notes), ("gone", []))
        self.assertEqual(reconciled(anew, records=({**record, "mac_addresses": []}, other))[0]["device_id"], "gone")

    def test_an_alert_rule_goes_with_its_record_and_a_refusal_too(self):
        records = [{"node_id": "router", "name": "Synthetic router", "node_type": "router"},
                   {"node_id": "former", "name": "Former router", "node_type": "switch"},
                   {"node_id": "screen", "name": "Synthetic screen"}]
        rules = {"device:screen": {"minutes": 5}, "device:removed": {"minutes": 9}, "network:router": {"minutes": 3},
                 "network:former": {"minutes": 3}, "label:synthetic": {"minutes": 1}, "area:cellar": {"minutes": 2}}
        options = {"alert_rules": rules, lifecycle.REFUSED_PROPOSALS: [["router", "Synthetic", None], ["removed", "Synthetic", None], "x"]}
        notes: list[dict] = []
        updated = lifecycle.reconcile(self.hass, SimpleNamespace(data={"nodes": records}, options=options), notes)[1]
        self.assertEqual(set(updated["alert_rules"]), {"device:screen", "network:router", "label:synthetic", "area:cellar"})
        self.assertEqual(updated[lifecycle.REFUSED_PROPOSALS], [["router", "Synthetic", None]])
        self.assertEqual(notes, [
            {"kind": "alert_rule_removed", "key": "removed", "name": "", "node": None, "facts": {"scope": "device"}},
            {"kind": "alert_rule_removed", "key": "former", "name": "Former router", "node": "former", "facts": {"scope": "network"}}])
        self.assertEqual(rules.keys() - updated["alert_rules"].keys(), {"device:removed", "network:former"}, "the stored rules are not edited in place")

