"""Verify offline and live binding reconciliation without modifying external entities."""

import asyncio
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

from custom_components.ha_network_center.const import DOMAIN
from custom_components.ha_network_center.inventory import lifecycle, lost_sources
from custom_components.ha_network_center.inventory.lost_sources import LOST_KEEP_SECONDS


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
                for name in ("async_get", "async_get_area", "async_get_label", "async_get_device_by_identifier"):
                    getattr(registry, name).return_value = None

    def test_deleted_offline_source_across_nodes_wan_and_organization(self):
        old = "sensor.radio"
        node = {key:old for key in (*lifecycle.SOURCE_FIELDS, lifecycle.RECIPIENT_FIELD)}
        node.update(service_entities=[old,"sensor.alive"],tracker_router_id="router",
                    kuma_mode="service",state_source="uptime_kuma",device_id="device",area_id="area",label_ids=["label"])
        options = {key:old for key in lifecycle.WAN_FIELDS.values()}
        options[lifecycle.EXCLUDED_DEVICES] = ["device"]
        original = {"nodes":[node],lifecycle.IDENTITIES:{old:"registry-id"},
                    "bound_registry_objects":{"device":["device"],"area":["area"],"label":["label"]}}
        entry = SimpleNamespace(entry_id="entry", data=original,options=options)
        data, updated = lifecycle.reconcile(self.hass,entry)
        self.assertEqual(data["nodes"],[{"service_entities":["sensor.alive"],"label_ids":[]}])
        self.assertEqual(updated,{lifecycle.EXCLUDED_DEVICES:[]})
        self.assertFalse(data[lifecycle.IDENTITIES])
        self.assertIn(old,entry.data["nodes"][0]["service_entities"])
        self.assertEqual(lifecycle.reconcile(self.hass,SimpleNamespace(entry_id="entry", data=data,options=updated)),(data,updated))

    def test_rename_and_reuse_obey_original_identity(self):
        old, new = "sensor.old", "sensor.renamed"
        self.registry.entities.get_entry.return_value = SimpleNamespace(id="original",entity_id=new)
        self.registry.async_get.return_value = SimpleNamespace(id="replacement",entity_id=old)
        entry = SimpleNamespace(entry_id="entry", data={"nodes":[{"ssid_entity":old,"service_entities":[old]}],
                                      lifecycle.IDENTITIES:{old:"original"}}, options={"wan_download_entity":old})
        data, options = lifecycle.reconcile(self.hass,entry)
        self.assertEqual(data["nodes"],[{"ssid_entity":new,"service_entities":[new]}])
        self.assertEqual(data[lifecycle.IDENTITIES],{new:"original"})
        self.assertEqual(options["wan_download_entity"],new)
        self.registry.entities.get_entry.return_value = None
        self.assertNotIn("ssid_entity", lifecycle.reconcile(self.hass,entry)[0]["nodes"][0])

    def test_a_recipient_renamed_in_home_assistant_is_followed_and_a_deleted_one_stays_as_written(self):
        old, new, gone = "notify.phone", "notify.new_phone", "notify.tablet"
        renamed = SimpleNamespace(id="original", entity_id=new)
        self.registry.entities.get_entry.side_effect = lambda key: renamed if key == "original" else None
        self.registry.deleted_entities = {1: SimpleNamespace(entity_id=gone, id="left")}
        options = {"alert_targets": [old, gone, old], "discovery_notify_targets": [old], "backbone_ip_alert_target": old,
                   "alert_rules": {"device:node": {"target": old, "minutes": 5}, "area:hall": {"minutes": 9}}}
        entry = SimpleNamespace(entry_id="entry", data={"nodes": [{"node_id": "node", "name": "NAS"}],
                                                        lifecycle.IDENTITIES: {old: "original", gone: "left"}}, options=options)
        data, updated = lifecycle.reconcile(self.hass, entry)
        self.assertEqual(updated["alert_targets"], [new, gone], "the common recipients, once each; the deleted one still says that it is not reached")
        self.assertEqual((updated["discovery_notify_targets"], updated["backbone_ip_alert_target"]), ([new], new))
        self.assertEqual(updated["alert_rules"], {"device:node": {"target": new, "minutes": 5}, "area:hall": {"minutes": 9}})
        self.assertEqual(data[lifecycle.IDENTITIES], {new: "original"}, "known by its identity from now on, for the next rename")
        self.assertEqual(options["alert_rules"]["device:node"]["target"], old, "the options in place are not changed under their reader")
        # A recipient never read before is known from its first reconciliation, and one nobody registered is left alone.
        self.registry.async_get.side_effect = lambda name: SimpleNamespace(id="first", entity_id=name) if name == "notify.desk" else None
        fresh = SimpleNamespace(entry_id="entry", data={"nodes": []}, options={"alert_targets": ["notify.desk", "notify.service"]})
        data, updated = lifecycle.reconcile(self.hass, fresh)
        self.assertEqual((updated["alert_targets"], data[lifecycle.IDENTITIES]), (["notify.desk", "notify.service"], {"notify.desk": "first"}))

    def test_legacy_tombstone_and_unregistered_source(self):
        self.registry.deleted_entities = {1:SimpleNamespace(entity_id="sensor.deleted")}
        entry = SimpleNamespace(entry_id="entry", data={"nodes":[{"ssid_entity":"sensor.deleted","power_sensor":"sensor.not_loaded"}]},options={})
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
            entry = SimpleNamespace(entry_id="entry", data={"nodes": [dict(item) for item in records]}, options={})
            return lifecycle.reconcile(self.hass, entry, notes)[0]["nodes"][0], notes

        linked, notes = reconciled(anew)
        self.assertEqual(linked["device_id"], "anew")
        self.assertEqual(notes, [{"kind": "device_relinked", "key": "camera", "name": "Synthetic camera", "node": "camera", "device": "anew"}])
        # Nothing is guessed: two candidates, a device another record is linked to, this integration's own
        # device, a disabled one or another kind of address leave the record as it is.
        twin = device("twin", (lifecycle.dr.CONNECTION_NETWORK_MAC, mac))
        for found in ((anew, twin), (device("kept", (lifecycle.dr.CONNECTION_NETWORK_MAC, mac)),),
                      (device("own", (lifecycle.dr.CONNECTION_NETWORK_MAC, mac), identifiers=[(DOMAIN, "x")]),),
                      (device("off", (lifecycle.dr.CONNECTION_NETWORK_MAC, mac), disabled="user"),),
                      (device("radio", (lifecycle.dr.CONNECTION_BLUETOOTH, mac)),), ()):
            with self.subTest(found=[item.id for item in found]):
                kept, notes = reconciled(*found)
                self.assertEqual((kept["device_id"], notes), ("gone", []))
        self.assertEqual(reconciled(anew, records=({**record, "mac_addresses": []}, other))[0]["device_id"], "gone")

    def entity(self, entity_id, key, platform="demo", device=None, disabled=None):
        return SimpleNamespace(entity_id=entity_id, id=key, platform=platform, domain=entity_id.partition(".")[0],
                               device_id=device, disabled_by=disabled)

    def registered(self, *entities):
        """Give the entity registry these entities, by name and by registry identifier."""
        self.registry.async_get.side_effect = {item.entity_id: item for item in entities}.get
        self.registry.entities.get_entry.side_effect = {item.id: item for item in entities}.get
        self.registry.entities.values.return_value = list(entities)

    def test_a_deleted_source_is_replaced_by_the_entity_that_took_its_place_or_told_lost(self):
        """An integration set up again creates its entities anew: the certain replacement is followed, nothing is guessed."""
        old = "binary_sensor.camera_status"
        self.registry.deleted_entities = {1: SimpleNamespace(entity_id=old, id="old-id", platform="demo")}
        record = {"node_id": "camera", "name": "Synthetic camera", "state_entity": old, "state_source": "entity", "device_id": "device"}
        lifecycle.dr.async_get.return_value.async_get.side_effect = {"device": object()}.get

        def reconciled(*entities, records=None):
            self.registered(*entities)
            notes: list[dict] = []
            entry = SimpleNamespace(entry_id="entry", data={"nodes": [dict(item) for item in records or (record,)], lifecycle.IDENTITIES: {old: "old-id"}},
                                    options={})
            data, updated = lifecycle.reconcile(self.hass, entry, notes, now=1000.0)
            return data, updated, notes

        relinked = {"kind": "source_relinked", "key": "camera", "name": "Synthetic camera", "node": "camera",
                    "facts": {"fields": ["state_entity"]}}
        # The same integration created the same entity again, under another registry identifier.
        data, options, notes = reconciled(self.entity(old, "new-id"))
        self.assertEqual((data["nodes"][0]["state_entity"], data[lifecycle.IDENTITIES], notes), (old, {old: "new-id"}, [relinked]))
        self.assertNotIn(lifecycle.LOST_SOURCES, {**data, **options})
        # Or under the same name followed by a number, the old one still being there when it was created.
        data, _options, notes = reconciled(self.entity(old + "_2", "new-id"))
        self.assertEqual((data["nodes"][0]["state_entity"], data["nodes"][0]["state_source"], notes), (old + "_2", "entity", [relinked]))
        # Two numbered candidates: the one of the record's device is the replacement.
        data, _options, notes = reconciled(self.entity(old + "_2", "a", device="other"), self.entity(old + "_3", "b", device="device"))
        self.assertEqual(data["nodes"][0]["state_entity"], old + "_3")
        lost = {"kind": "source_lost", "key": "camera", "name": "Synthetic camera", "node": "camera", "facts": {"fields": ["state_entity"]}}
        # Nothing certain: another integration under that name, a disabled entity, two candidates no device
        # tells apart, an entity another record reads, a name that only looks alike, or nothing at all.
        plug = {"node_id": "plug", "name": "Synthetic plug", "state_entity": old + "_2"}
        for entities, records in (((self.entity(old, "x", platform="other"),), None), ((self.entity(old, "x", disabled="user"),), None),
                                  ((self.entity(old + "_2", "a"), self.entity(old + "_3", "b")), None),
                                  ((self.entity(old + "_2", "a"),), (record, plug)),
                                  ((self.entity("binary_sensor.camera_statut", "a"), self.entity("binary_sensor.camera_status2", "b")), None),
                                  ((), None)):
            with self.subTest(entities=[item.entity_id for item in entities]):
                data, options, notes = reconciled(*entities, records=records)
                self.assertNotIn("state_entity", data["nodes"][0])
                self.assertNotIn("state_source", data["nodes"][0])
                self.assertEqual(notes, [lost])
                # What the record lost is kept apart from it, with what went with it.
                self.assertNotIn(lifecycle.LOST_SOURCES, options, "it is no setting")
                self.assertEqual(data[lifecycle.LOST_SOURCES], {"camera": {"at": 1000.0, "state_entity": {
                    "entity_id": old, "id": "old-id", "platform": "demo", "state_source": "entity"}}})
        # A numbered channel is not the replacement of another channel.
        self.registry.deleted_entities = {1: SimpleNamespace(entity_id="switch.relay_1", id="old-id", platform="demo")}
        relay = {"node_id": "camera", "name": "Synthetic camera", "power_switch": "switch.relay_1"}
        data, _options, _notes = reconciled(self.entity("switch.relay_2", "b"), records=(relay,))
        self.assertNotIn("power_switch", data["nodes"][0])
        self.assertIn("power_switch", data[lifecycle.LOST_SOURCES]["camera"])

    def test_a_record_gets_back_what_it_lost_once_the_integration_is_set_up_again(self):
        """Removing an integration deletes its entities and devices at once; it creates them anew minutes later."""
        old, service, tracker = "binary_sensor.camera_status", "sensor.camera_https", "device_tracker.camera"
        self.registry.deleted_entities = {
            1: SimpleNamespace(entity_id=old, id="old-id", platform="demo"),
            2: SimpleNamespace(entity_id=service, id="service-id", platform="demo"),
            3: SimpleNamespace(entity_id=tracker, id="tracker-id", platform="demo")}
        devices = lifecycle.dr.async_get.return_value
        devices.devices = []
        devices.async_get.side_effect = {}.get
        router = {"node_id": "router", "name": "Synthetic router", "node_type": "router"}
        record = {"node_id": "camera", "name": "Synthetic camera", "state_entity": old, "state_source": "uptime_kuma",
                  "kuma_mode": "host", "service_entities": [service], "router_tracker": tracker, "tracker_router_id": "router",
                  "device_id": "device", "mac_addresses": ["02:00:00:00:00:21"]}
        entry = SimpleNamespace(entry_id="entry", data={"nodes": [router, record], "bound_registry_objects": {"device": ["device"]},
                                      lifecycle.IDENTITIES: {old: "old-id", service: "service-id", tracker: "tracker-id"}},
                                options={})
        self.registered()
        notes: list[dict] = []
        data, options = lifecycle.reconcile(self.hass, entry, notes, now=1000.0)
        self.assertEqual(data["nodes"][1], {"node_id": "camera", "name": "Synthetic camera", "service_entities": [],
                                            "mac_addresses": ["02:00:00:00:00:21"]})
        self.assertEqual([(note["kind"], note["facts"]["fields"]) for note in notes],
                         [("source_lost", ["router_tracker", "state_entity", "service_entities"])])
        memory = data[lifecycle.LOST_SOURCES]["camera"]
        self.assertEqual((memory["device_id"], memory["at"], memory["router_tracker"]["tracker_router_id"]), ("device", 1000.0, "router"))
        # Nothing changed: the same answer, without a second line.
        again = SimpleNamespace(entry_id="entry", data=data, options=options)
        notes = []
        self.assertEqual(lifecycle.reconcile(self.hass, again, notes, now=2000.0), (data, options))
        self.assertEqual(notes, [])
        # Home Assistant gives the device and the entities of the same unique identifiers their registry
        # identifiers back, even under another name: they are the same, and the record gets everything back.
        devices.async_get.side_effect = {"device": SimpleNamespace(id="device", disabled_by=None)}.get
        self.registered(self.entity("binary_sensor.camera_online", "old-id"), self.entity(service, "service-id"),
                        self.entity(tracker, "tracker-id"))
        data, options = lifecycle.reconcile(self.hass, again, notes, now=3000.0)
        self.assertEqual(data["nodes"][1], {**record, "state_entity": "binary_sensor.camera_online"})
        self.assertEqual(data[lifecycle.LOST_SOURCES], {})
        self.assertEqual([(note["kind"], note.get("device"), note.get("facts")) for note in notes],
                         [("device_relinked", "device", None),
                          ("source_relinked", None, {"fields": ["state_entity", "router_tracker", "service_entities"]})])
        self.assertEqual(data[lifecycle.IDENTITIES], {"binary_sensor.camera_online": "old-id", service: "service-id",
                                                      tracker: "tracker-id"})

        def later(*entities, records=None, now=3000.0):
            self.registered(*entities)
            entry = SimpleNamespace(entry_id="entry", data={**again.data, **({"nodes": records} if records else {})}, options={})
            return lifecycle.reconcile(self.hass, entry, None, now=now)

        devices.async_get.side_effect = {}.get
        # Another registry identifier under the same name, from the same integration: the same entity.
        data, _options = later(self.entity(old, "new-id"))
        self.assertEqual((data["nodes"][1]["state_entity"], data["nodes"][1]["kuma_mode"]), (old, "host"))
        # A tracker says nothing without its router: it waits while the router is no longer one.
        data, _options = later(self.entity(tracker, "tracker-id"), records=[{**router, "node_type": "switch"}, data["nodes"][1]])
        self.assertNotIn("router_tracker", data["nodes"][1])
        self.assertIn("router_tracker", data[lifecycle.LOST_SOURCES]["camera"])
        # The administrator named another source since: that choice stays, and the memory of the field goes.
        chosen = {**again.data["nodes"][1], "state_entity": "binary_sensor.chosen", "device_id": "chosen"}
        devices.async_get.side_effect = {"chosen": SimpleNamespace(id="chosen", disabled_by=None),
                                         "device": SimpleNamespace(id="device", disabled_by=None)}.get
        data, _options = later(self.entity(old, "old-id"), self.entity("binary_sensor.chosen", "c"), records=[router, chosen])
        self.assertEqual((data["nodes"][1]["state_entity"], data["nodes"][1]["device_id"]), ("binary_sensor.chosen", "chosen"))
        self.assertEqual(data[lifecycle.LOST_SOURCES]["camera"].keys(), {"at", "router_tracker", "service_entities"})
        # Past the time Home Assistant itself keeps what it deleted, nothing is given back any more.
        devices.async_get.side_effect = {"device": SimpleNamespace(id="device", disabled_by=None)}.get
        data, _options = later(self.entity(old, "old-id"), now=1000.0 + LOST_KEEP_SECONDS)
        self.assertEqual((data["nodes"][1].get("state_entity"), data["nodes"][1].get("device_id"), data[lifecycle.LOST_SOURCES]),
                         (None, None, {}))
        # A device another record took in the meantime is not taken back.
        taken = {"node_id": "plug", "name": "Synthetic plug", "device_id": "device"}
        data, _options = later(records=[router, again.data["nodes"][1], taken])
        self.assertNotIn("device_id", data["nodes"][1])

    def test_a_restored_record_loses_what_this_home_assistant_never_held_and_gets_it_back(self):
        """A backup names entities, rooms and devices of the day it was made: none of them withholds the rest."""
        status, service, tracker, recipient = "binary_sensor.nas", "sensor.nas_https", "device_tracker.nas", "notify.phone"
        router = {"node_id": "router", "name": "Synthetic router", "node_type": "router"}
        record = {"node_id": "nas", "name": "Synthetic NAS", "state_entity": status, "state_source": "entity", "service_entities": [service],
                  "router_tracker": tracker, "tracker_router_id": "router", lifecycle.RECIPIENT_FIELD: recipient,
                  "device_id": "elsewhere", "area_id": "cellar", "label_ids": ["critical"]}
        lifecycle.dr.async_get.return_value.devices = []
        restored = lifecycle.Restored("entry", {"nodes": [router, record]}, {
            "wan_latency_entity": "sensor.latency", lifecycle.WAN_LINE: ["sensor.line"], lifecycle.EXCLUDED_DEVICES: ["elsewhere"]})
        self.registered()
        # At a start, a name nobody holds proves nothing: its integration may not have loaded yet.
        data, _options = lifecycle.reconcile(self.hass, restored, None, now=1000.0)
        self.assertEqual(data["nodes"][1], record)
        missing, notes = lifecycle.Missing(), []
        data, options = lifecycle.reconcile(self.hass, restored, notes, now=1000.0, missing=missing)
        self.assertEqual(data["nodes"][1], {"node_id": "nas", "name": "Synthetic NAS", "service_entities": [], "label_ids": [],
                                            lifecycle.RECIPIENT_FIELD: recipient, "device_id": "elsewhere"})
        self.assertEqual((missing.entities, missing.places, missing.devices),
                         ({status, service, tracker, recipient, "sensor.latency", "sensor.line"}, {"cellar", "critical"}, {"Synthetic NAS"}))
        self.assertEqual([(note["kind"], note["facts"]["fields"]) for note in notes],
                         [("source_lost", ["router_tracker", "state_entity", "service_entities"])])
        # An option has no record to keep it apart: it stays as written, and reads the sensor once it exists.
        self.assertEqual(options, dict(restored.options))
        self.assertEqual(data[lifecycle.LOST_SOURCES], {"nas": {
            "at": 1000.0, "state_entity": {"entity_id": status, "state_source": "entity"}, "service_entities": [{"entity_id": service}],
            "router_tracker": {"entity_id": tracker, "tracker_router_id": "router"}}})

        def later(*entities, states=()):
            self.registered(*entities)
            self.hass.states.get.side_effect = dict.fromkeys(states, object()).get
            return lifecycle.reconcile(self.hass, lifecycle.Restored("entry", data, options), None, now=2000.0)[0]["nodes"][1]

        # The same backup restored again: what was lost is remembered once.
        self.registered()
        again = lifecycle.Restored("entry", {**data, "nodes": [router, record]}, options)
        self.assertEqual(lifecycle.reconcile(self.hass, again, None, now=1500.0, missing=lifecycle.Missing())[0][lifecycle.LOST_SOURCES],
                         {"nas": {**data[lifecycle.LOST_SOURCES]["nas"], "at": 1500.0}})
        # Its name is all that is known of it: the entity that takes that very name is the one.
        self.assertEqual(later(self.entity(status, "a"), self.entity(service, "b"), self.entity(tracker, "c")),
                         {key: value for key, value in record.items() if key != "area_id"} | {"label_ids": []})
        # So is one Home Assistant reads from a file, which has a state and no registry entry.
        self.assertEqual(later(states=(status,))["state_entity"], status)
        # A numbered name, a disabled entity and an entity of Network Center itself are not.
        for entity in (self.entity(status + "_2", "a"), self.entity(status, "a", disabled="user"),
                       self.entity(status, "a", platform="ha_network_center")):
            with self.subTest(entity=entity):
                self.assertNotIn("state_entity", later(entity, states=(entity.entity_id,)))

    def test_what_a_record_lost_goes_with_the_record_and_an_ignored_one_is_not_told(self):
        memory = {"at": 1000.0, "state_entity": {"entity_id": "binary_sensor.old", "platform": "demo"}}
        entry = SimpleNamespace(entry_id="entry", options={}, data={
            "nodes": [{"node_id": "camera", "name": "Synthetic camera"}],
            lifecycle.LOST_SOURCES: {"camera": memory, "gone": memory, "damaged": "x", "undated": {}}})
        self.registered()
        self.assertEqual(lifecycle.reconcile(self.hass, entry, now=2000.0)[0][lifecycle.LOST_SOURCES], {"camera": memory})
        # An ignored record loses its sources without a line: nobody reads it. It still gets them back.
        self.registry.deleted_entities = {1: SimpleNamespace(entity_id="binary_sensor.old", id="i", platform="demo")}
        notes: list[dict] = []
        hidden = SimpleNamespace(entry_id="entry", data={"nodes": [{"node_id": "old", "name": "Hidden", "inventory_hidden": True,
                                                  "state_entity": "binary_sensor.old"}]}, options={})
        data, options = lifecycle.reconcile(self.hass, hidden, notes, now=1000.0)
        self.assertEqual((notes, "state_entity" in data["nodes"][0]), ([], False))
        self.registered(self.entity("binary_sensor.old", "new"))
        data, options = lifecycle.reconcile(self.hass, SimpleNamespace(entry_id="entry", data=data, options=options), notes, now=2000.0)
        self.assertEqual((notes, data["nodes"][0]["state_entity"], data[lifecycle.LOST_SOURCES]), ([], "binary_sensor.old", {}))

    def test_what_an_earlier_version_kept_in_the_options_moves_to_the_data(self):
        """Nothing is lost on the way, and no setting names a deleted entity any more."""
        def memory(name, at=1000.0):
            return {"at": at, "service_entities": [{"entity_id": name, "id": name, "platform": "demo"}]}

        records = [{"node_id": key, "name": "Synthetic"} for key in ("nas", "camera", "plug")]
        latest = {"nas": memory("sensor.nas"), "camera": memory("sensor.camera", 1500.0), "gone": memory("sensor.gone")}
        self.registered()
        entry = SimpleNamespace(entry_id="entry", options={"thresholds": {}, lifecycle.LOST_SOURCES: latest}, data={"nodes": records})
        notes: list[dict] = []
        data, options = lifecycle.reconcile(self.hass, entry, notes, now=2000.0)
        kept = {key: latest[key] for key in ("nas", "camera")}
        self.assertEqual((data[lifecycle.LOST_SOURCES], options, notes), (kept, {"thresholds": {}}, []))
        self.assertEqual(lifecycle.reconcile(self.hass, SimpleNamespace(entry_id="entry", data=data, options=options), notes, now=2000.0),
                         (data, options), "it moves once")
        # The earlier version, installed again for a while, wrote anew in the options: it is the latest it knew of a record.
        back = {**data, lifecycle.LOST_SOURCES: {"camera": memory("sensor.before"), "plug": memory("sensor.plug")}}
        data, options = lifecycle.reconcile(self.hass, SimpleNamespace(entry_id="entry", data=back, options={lifecycle.LOST_SOURCES: latest}), None, now=2000.0)
        self.assertEqual((data[lifecycle.LOST_SOURCES], options), ({**kept, "plug": memory("sensor.plug")}, {}))
        # It is given back from there as before.
        self.registered(self.entity("sensor.nas_2", "sensor.nas"))
        data, _options = lifecycle.reconcile(self.hass, SimpleNamespace(entry_id="entry", data=data, options={}), None, now=2000.0)
        self.assertEqual((data["nodes"][0]["service_entities"], "nas" in data[lifecycle.LOST_SOURCES]), (["sensor.nas_2"], False))

    def test_a_damaged_memory_is_left_out_field_by_field(self):
        lost = {"entity_id": "sensor.old", "platform": "demo"}
        for stored, read in ((None, {}), ([], {}), ("x", {}), ({1: {"at": 1.0}}, {}), ({"nas": {"at": "x", "state_entity": lost}}, {}),
                             ({"nas": {"at": 1.0, "seen": "x", "state_entity": "x", "power_sensor": {"entity_id": 5}, "device_id": 7, "unknown": 1,
                                       "service_entities": ["x", {}, lost], "router_tracker": lost}},
                              {"nas": {"at": 1.0, "service_entities": [lost], "router_tracker": lost}}),
                             ({"nas": {"at": 1.0, "service_entities": "x"}}, {"nas": {"at": 1.0}}),
                             ({"nas": {"at": 1.0, "service_entities": [None]}}, {"nas": {"at": 1.0}})):
            with self.subTest(stored=stored):
                self.assertEqual(lost_sources.remembered(stored, 2.0), read)
                self.registered()
                entry = SimpleNamespace(entry_id="entry", options={}, data={"nodes": [{"node_id": "nas", "name": "NAS"}], lifecycle.LOST_SOURCES: stored})
                self.assertEqual(lifecycle.reconcile(self.hass, entry, None, now=2.0)[0][lifecycle.LOST_SOURCES].keys(),
                                 {key for key, memory in read.items() if len(memory) > 1})
                lost_sources.to_review({lifecycle.LOST_SOURCES: stored})

    def test_a_tree_written_anew_forgets_what_the_removed_records_had_lost(self):
        memory = {"at": 1.0, "state_entity": {"entity_id": "binary_sensor.old"}}
        data = {"nodes": [{"node_id": "nas"}, {"node_id": "plug"}], "observer_node_id": "plug", "bound_registry_objects": {"area": ["attic"]},
                lifecycle.LOST_SOURCES: {"nas": memory, "plug": memory}}
        self.assertEqual(lost_sources.with_tree(data, [{"node_id": "nas"}], None),
                         {"nodes": [{"node_id": "nas"}], "observer_node_id": None, "bound_registry_objects": {"area": ["attic"]},
                          lifecycle.LOST_SOURCES: {"nas": memory}})
        self.assertEqual(lost_sources.with_tree({"nodes": []}, [], None), {"nodes": [], "observer_node_id": None})

    def test_an_alert_rule_goes_with_its_record_and_a_refusal_too(self):
        records = [{"node_id": "router", "name": "Synthetic router", "node_type": "router"},
                   {"node_id": "former", "name": "Former router", "node_type": "switch"},
                   {"node_id": "screen", "name": "Synthetic screen"}]
        rules = {"device:screen": {"minutes": 5}, "device:removed": {"minutes": 9}, "network:router": {"minutes": 3},
                 "network:former": {"minutes": 3}, "label:synthetic": {"minutes": 1}, "area:cellar": {"minutes": 2}}
        options = {"alert_rules": rules, lifecycle.REFUSED_PROPOSALS: [["router", "Synthetic", None], ["removed", "Synthetic", None], "x"],
                   lifecycle.ACCESS_POINTS_LEFT: [["router", "fritz.box"], ["removed", "fritz.box"], ["router"], 5]}
        notes: list[dict] = []
        updated = lifecycle.reconcile(self.hass, SimpleNamespace(entry_id="entry", data={"nodes": records}, options=options), notes)[1]
        self.assertEqual(set(updated["alert_rules"]), {"device:screen", "network:router", "label:synthetic", "area:cellar"})
        self.assertEqual(updated[lifecycle.REFUSED_PROPOSALS], [["router", "Synthetic", None]])
        self.assertEqual(updated[lifecycle.ACCESS_POINTS_LEFT], [["router", "fritz.box"]])
        self.assertEqual(notes, [
            {"kind": "alert_rule_removed", "key": "removed", "name": "", "node": None, "facts": {"scope": "device"}},
            {"kind": "alert_rule_removed", "key": "former", "name": "Former router", "node": "former", "facts": {"scope": "network"}}])
        self.assertEqual(rules.keys() - updated["alert_rules"].keys(), {"device:removed", "network:former"}, "the stored rules are not edited in place")



class SettleTests(IsolatedAsyncioTestCase):
    """Removing a branch removes its entities one by one: that is not one reconciliation each."""

    async def test_what_changes_together_is_reconciled_twice_at_most(self):
        entry = MagicMock()
        entry.async_create_background_task.side_effect = lambda hass, work, name: asyncio.create_task(work)
        target = lifecycle.RegistryLifecycle(MagicMock(), entry)
        target.apply = AsyncMock()
        # The settle time ends when the test says so, never by a clock: a busy machine changes nothing.
        settled = asyncio.Event()
        waits = []

        async def settle(seconds):
            waits.append(seconds)
            await settled.wait()

        with patch.object(lifecycle, "asyncio", SimpleNamespace(sleep=settle)):
            target.schedule()
            await asyncio.sleep(0)
            target.apply.assert_awaited_once()
            for _ in range(300):
                target.schedule()
                await asyncio.sleep(0)
            target.apply.assert_awaited_once()
            settled.set()
            await target.pending
            self.assertEqual(target.apply.await_count, 2, "at once, then once for all that followed")
            target.schedule()
            await target.pending
        self.assertEqual(target.apply.await_count, 3, "a later change is reconciled again")
        self.assertEqual(waits, [lifecycle.SETTLE_SECONDS] * 3, "each reconciliation is followed by the settle time")


class LostSourceReviewTests(TestCase):
    """What a record lost is listed to review until it is acknowledged, replaced or named again."""

    CAMERA = "00000000-0000-0000-0000-000000000021"

    def test_the_snapshot_lists_the_lost_sources_still_to_review(self):
        from uuid import UUID

        from custom_components.ha_network_center.runtime.coordinator import Runtime
        from custom_components.ha_network_center.model.models import Node
        from custom_components.ha_network_center.runtime.snapshot_builder import lost_source_rows
        from custom_components.ha_network_center.model.topology import Topology

        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            runtime = Runtime(MagicMock(), Topology([Node(UUID(self.CAMERA), "Synthetic camera", power_sensor="sensor.chosen")]),
                              "synthetic-entry", None)
        lost = {"entity_id": "binary_sensor.old", "platform": "demo"}
        memory = {"at": 1000.0, "state_entity": lost, "power_sensor": lost, "service_entities": [lost], "device_id": "device"}
        runtime.request_refresh = MagicMock()
        runtime.apply_lost_sources(lost_sources.to_review({lifecycle.LOST_SOURCES: {
            self.CAMERA: memory, "00000000-0000-0000-0000-000000000099": memory, "damaged": "x", "not-a-uuid": memory}}), refresh=False)
        runtime.request_refresh.assert_not_called()
        # Only the entities a record reads are to review, while the record names nothing in their place; a
        # service has no place of its own, so a lost one stays to review whatever the others.
        self.assertEqual(lost_source_rows(runtime.lost_sources, runtime.topology),
                         [{"node_id": self.CAMERA, "fields": ["state_entity", "service_entities"]}])
        # Acknowledged, it leaves the list at the next refresh, asked once.
        for _ in range(2):
            runtime.apply_lost_sources(lost_sources.to_review(lost_sources.acknowledged({lifecycle.LOST_SOURCES: {self.CAMERA: memory}}, [self.CAMERA])))
            self.assertEqual(lost_source_rows(runtime.lost_sources, runtime.topology), [])
        runtime.request_refresh.assert_called_once()
        self.assertEqual(lost_sources.to_review({}), {})

    def test_a_loss_an_earlier_version_kept_as_acknowledged_is_given_up(self):
        lost = {"entity_id": "sensor.old_monitor", "platform": "demo"}
        memory = {"at": 1000.0, "service_entities": [lost], "state_entity": lost, "seen": True}
        self.assertEqual(lost_sources.remembered({"a": memory, "b": {**memory, "device_id": "device"}}, 1001.0),
                         {"a": {"at": 1000.0}, "b": {"at": 1000.0, "device_id": "device"}})

    def test_an_acknowledgement_gives_up_the_entities_and_keeps_a_lost_device(self):
        from homeassistant.config_entries import ConfigEntryState

        from custom_components.ha_network_center.panel import equipment_commands as commands

        other, third = "00000000-0000-0000-0000-000000000022", "00000000-0000-0000-0000-000000000024"
        memory = {"at": 1000.0, "state_entity": {"entity_id": "binary_sensor.old", "platform": "demo"}}
        entry = SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=SimpleNamespace(), entry_id="entry",
                                options={}, data={"nodes": [], lifecycle.LOST_SOURCES: {self.CAMERA: memory, other: memory, third: {**memory, "device_id": "device"}}})
        hass = MagicMock()
        hass.config_entries.async_entries.return_value = [entry]
        hass.config_entries.async_update_entry.side_effect = lambda target, data: setattr(target, "data", data)
        connection = MagicMock()
        connection.user.is_admin = True
        unknown = "00000000-0000-0000-0000-000000000023"
        commands.acknowledge_lost_sources.__wrapped__(hass, connection, {"id": 1, "node_ids": [self.CAMERA, third, unknown]})
        connection.send_result.assert_called_once_with(1, {"acknowledged": 2})
        self.assertEqual(entry.data, {"nodes": [], lifecycle.LOST_SOURCES: {other: memory, third: {"at": 1000.0, "device_id": "device"}}})
        # Acknowledged once: a second answer writes nothing.
        commands.acknowledge_lost_sources.__wrapped__(hass, connection, {"id": 2, "node_ids": [self.CAMERA, third]})
        hass.config_entries.async_update_entry.assert_called_once()
        connection.send_result.assert_called_with(2, {"acknowledged": 0})
