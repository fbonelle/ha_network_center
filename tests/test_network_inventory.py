"""Network inventory discovery, reconciliation and native presence regressions."""
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

from homeassistant.helpers import device_registry as dr

from custom_components.ha_network_center.coordinator import parse_nodes
from custom_components.ha_network_center.network_inventory import (
    adopt_router_tracker, arp_neighbors, decision, presentation, preview, readable,
)
from custom_components.ha_network_center.models import Node
from custom_components.ha_network_center.sources import inventory_observation


class InventoryTests(TestCase):
    def setUp(self):
        self.mac = "02:00:00:00:00:01"
        self.other = "02:00:00:00:00:02"
        self.node = str(UUID(int=1))
        self.entry = Obj(data={"nodes": [{"node_id": self.node, "name": "Office switch"}]}, options={})
        self.hass = Obj(config=Obj(components=set()), states=Obj(get=lambda key: None))
        devices = Obj(child_devices=[], devices=[])
        self.devices = devices.devices
        self.child_devices = devices.child_devices
        self.enterContext(patch("custom_components.ha_network_center.network_inventory.dr.async_get", return_value=devices))
        self.enterContext(patch("custom_components.ha_network_center.network_inventory.er.async_get", return_value=Obj()))
        self.enterContext(patch("custom_components.ha_network_center.network_inventory.er.async_entries_for_device", return_value=[]))

    def test_names_decoded_twice_are_read_again(self):
        doubled = "Example Co.\uff0cLtd".encode().decode("latin-1")
        self.assertEqual(readable(doubled), "Example Co.\uff0cLtd", "a UTF-8 name read as Latin-1 is read again")
        for name in ("Synthetic printer", "Société d’exemple", "Büro-Drucker", "示例设备"):
            self.assertEqual(readable(name), name, "a name that was read correctly stays as it is")

    def test_passive_arp_ignores_unresolved_invalid_and_multicast(self):
        with TemporaryDirectory() as temp:
            path = Path(temp, "arp")
            self.assertIsNone(arp_neighbors(path))
            path.write_text("IP address HW type Flags HW address Mask Device\n"
                            "192.0.2.3 0x1 0x2 02:00:00:00:00:01 * eth0\n"
                            "192.0.2.3 0x1 0x6 02:00:00:00:00:01 * eth0\n"
                            "192.0.2.4 0x1 0x0 00:00:00:00:00:00 * eth0\n"
                            "192.0.2.5 0x1 0x2 01:00:00:00:00:01 * eth0\n"
                            "invalid 0x1 0x2 02:00:00:00:00:02 * eth0\n")
            self.assertEqual(arp_neighbors(path), [(self.mac, "192.0.2.3")])

    def test_dhcp_reuse_association_ignore_and_restore(self):
        neighbors = [(self.mac, "192.0.2.3"), (self.other, "192.0.2.3")]
        def apply(key, policy, **extra):
            request = dict(key=key, policy=policy, publish=[], token=preview(self.hass, self.entry, neighbors)["token"], **extra)
            records, options = decision(self.hass, self.entry, request, neighbors)
            self.entry.data["nodes"] = records
            self.entry.options = options
        apply("mac:" + self.mac, "observe", target=self.node)
        record = self.entry.data["nodes"][0]
        self.assertNotIn("ip", record)
        self.assertEqual(record["importance"], "ignored")
        self.assertEqual(record["mac_addresses"], [self.mac])
        self.entry.data["observer_node_id"] = self.node
        with self.assertRaisesRegex(ValueError, "inventory_in_use"):
            apply(self.node, "ignore")
        del self.entry.data["observer_node_id"]
        apply(self.node, "ignore")
        self.assertFalse(parse_nodes(self.entry.data["nodes"]).nodes)
        neighbors.clear()
        apply(self.node, "supervise")
        self.assertIn(UUID(self.node), parse_nodes(self.entry.data["nodes"]).nodes)
        self.assertEqual(self.entry.data["nodes"][0]["importance"], "normal")

    def test_container_interfaces_are_optional_and_lan_bridges_are_kept(self):
        with TemporaryDirectory() as temp:
            path = Path(temp, "arp")
            interfaces = ("hassio", "docker0", "br-abcdef123456", "vethabc123", "br-lan", "end0")
            path.write_text("headers\n" + "".join(
                f"192.0.2.{i} 0x1 0x2 {self.mac} * {iface}\n"
                for i, iface in enumerate(interfaces, start=1)))
            self.assertEqual(len(arp_neighbors(path)), 2)
            self.assertEqual(len(arp_neighbors(path, include_virtual=True)), 6)

    def test_configured_tracker_groups_evidence_without_replacing_primary_device(self):
        self.entry.data["nodes"][0].update(device_id="camera", router_tracker="device_tracker.client")
        tracker = Obj(entity_id="device_tracker.client", domain="device_tracker", platform="router", device_id="client")
        self.enterContext(patch("custom_components.ha_network_center.network_inventory.er.async_get",
                                return_value=Obj(async_get=lambda _: tracker)))
        self.enterContext(patch("custom_components.ha_network_center.network_inventory.er.async_entries_for_device",
                                return_value=[tracker]))
        self.devices.append(Obj(id="client", name="Camera tracker", name_by_user=None, disabled_by=None,
                                identifiers=set(), connections={("mac", self.mac)}))
        result = preview(self.hass, self.entry, [(self.mac, "192.0.2.3")])
        row, = result["rows"]
        self.assertEqual((row["device"], row["trackers"], row["ips"]),
                         ("camera", [tracker.entity_id], ["192.0.2.3"]))
        self.entry.data["nodes"].append(dict(node_id=str(UUID(int=2)), name="Other", router_tracker=tracker.entity_id))
        self.assertEqual(len(preview(self.hass, self.entry)["rows"]), 3)

    def test_extended_registry_identifiers_preserve_external_devices_only(self):
        for domain in ("external", "ha_network_center"):
            self.devices.append(Obj(id=domain, name=domain, name_by_user=None, disabled_by=None,
                                    identifiers={(domain, "bridge", "endpoint")}, connections={("mac", self.mac)}))
        rows = preview(self.hass, self.entry)["rows"]
        self.assertEqual([r["device"] for r in rows if r["device"]], ["external"])

    def test_a_child_device_is_listed_without_reading_what_it_lacks(self):
        # Reading what a child device lacks (its connections, its entry type) cannot happen here:
        # Home Assistant reports it as deprecated use, which needs a running instance.
        self.child_devices.append(dr.ChildDeviceEntry(id="channel", config_entry_id="entry", parent_device_id="hub",
                                                      name="Synthetic channel"))
        tracker = Obj(entity_id="device_tracker.channel", domain="device_tracker", platform="router", device_id="channel",
                      disabled_by=None)
        self.enterContext(patch("custom_components.ha_network_center.network_inventory.er.async_entries_for_device",
                                side_effect=lambda registry, device, **kwargs: [tracker] if device == "channel" else []))
        row = next(item for item in preview(self.hass, self.entry)["rows"] if item["device"] == "channel")
        self.assertEqual((row["trackers"], row.get("optional_kind")), ([tracker.entity_id], None))

    def test_shared_mac_does_not_bind_arbitrary_registry_device(self):
        for key in ("first", "second"):
            self.devices.append(Obj(id=key, name=key, name_by_user=None, disabled_by=None,
                                    identifiers=set(), connections={("mac", self.mac)}))
        rows = preview(self.hass, self.entry, [(self.mac, "192.0.2.3")])
        self.assertTrue(all(r["conflict"] for r in rows["rows"] if r["device"]))
        with self.assertRaisesRegex(ValueError, "invalid_association"):
            decision(self.hass, self.entry, dict(key="first", target=self.node, policy="observe",
                     publish=[], token=rows["token"]), [(self.mac, "192.0.2.3")])

    def test_optional_filters_keep_network_evidence_and_configured_devices(self):
        for key in ("bridge", "gps", "lan", "unknown", "configured"):
            self.devices.append(Obj(id=key, name=key, name_by_user=None, disabled_by=None,
                                    entry_type="service" if key == "bridge" else None,
                                    identifiers={("homekit", key)} if key == "bridge" else set(),
                                    connections={("mac", self.mac)} if key in ("lan", "bridge") else set()))
        self.entry.data["nodes"][0]["device_id"] = "configured"
        self.hass.states.get = lambda t: None if t.endswith("unknown") else Obj(state="home", last_reported=None, attributes={"source_type": "gps"})
        def members(registry, device, **kwargs):
            return [Obj(domain="device_tracker", platform="mobile_app", entity_id="device_tracker." + device)]
        self.enterContext(patch("custom_components.ha_network_center.network_inventory.er.async_entries_for_device",
                                side_effect=members))
        snapshot = preview(self.hass, self.entry)
        self.assertEqual({r["device"] for r in presentation(snapshot)["rows"]}, {"configured", "lan", "unknown"})
        self.assertEqual(len(presentation(snapshot, True)["rows"]), 5)

    def test_a_tracker_that_places_a_device_has_seen_it_without_an_address(self):
        trackers = {"phone": ("mobile_app", "not_home", "gps", 300), "tag": ("ble_scanner", "home", "bluetooth_le", 200),
                    "away": ("synthetic_router", "not_home", "router", 400), "left": ("ble_scanner", "not_home", "bluetooth_le", 500)}
        for index, key in enumerate(trackers):
            self.devices.append(Obj(id=key, name=key, name_by_user=None, disabled_by=None, entry_type=None, identifiers=set(),
                                    connections={("mac", f"02:00:00:00:01:0{index}")}))
        def state(entity_id):
            platform, value, kind, stamp = trackers[entity_id.removeprefix("device_tracker.")]
            return Obj(state=value, last_reported=Obj(timestamp=lambda: stamp), attributes={"source_type": kind})
        self.hass.states.get = state
        def members(registry, device, **kwargs):
            return [Obj(domain="device_tracker", platform=trackers[device][0], entity_id="device_tracker." + device)]
        self.enterContext(patch("custom_components.ha_network_center.network_inventory.er.async_entries_for_device",
                                side_effect=members))
        snapshot = preview(self.hass, self.entry)
        self.assertEqual({r["device"]: r.get("located_at") for r in snapshot["rows"] if r["device"]},
                         {"phone": 300, "tag": 200, "away": None, "left": None},
                         "a GPS places the device wherever it is, a radio only at home; a router or a radio that says away saw nothing")
        trackers["phone"] = ("mobile_app", "not_home", "gps", 900)
        self.assertEqual(preview(self.hass, self.entry)["token"], snapshot["token"], "a later report is no change of the inventory")

    def test_reports_require_one_configured_owner_and_keep_source_keys(self):
        def row(key, macs, configured=False):
            return dict(key=key, node=key if configured else None, policy="supervise" if configured else "review",
                        macs=macs, ips=[], sources=["registry"])
        primary = row("primary", [self.mac], True)
        alias = row("alias", [self.mac])
        other = row("other", [self.other], True)
        both = row("dual", [self.mac, self.other])
        snapshot = {"rows": [alias, primary, other, both]}
        out = {r["key"]: r for r in presentation(snapshot)["rows"]}
        self.assertEqual(set(out), {"primary", "other", "dual"})
        self.assertEqual([r["key"] for r in out["primary"]["reports"]], ["alias"])
        self.assertEqual(len({r["mac_group"] for r in out.values()}), 1)
        self.assertNotIn("reports", primary)
        snapshot["rows"].append(row("another owner", [self.mac], True))
        self.assertEqual(len(presentation(snapshot)["rows"]), 5)

    def test_report_review_is_durable_reversible_and_allows_separate_equipment(self):
        self.entry.data["nodes"][0].update(device_id="main", mac_addresses=[self.mac])
        self.devices.append(Obj(id="alias", name="Alternative", name_by_user=None, disabled_by=None,
                                identifiers=set(), connections={("mac", self.mac)}))
        def snapshot():
            return preview(self.hass, self.entry)
        def apply(**change):
            records, options = decision(self.hass, self.entry, {"key": "alias", "token": snapshot()["token"], **change})
            self.entry.data["nodes"], self.entry.options = records, options
        def review(action):
            apply(owner=self.node, report_action=action)
        stale = snapshot()["token"]
        with self.assertRaisesRegex(ValueError, "invalid_association"):
            apply(owner=str(UUID(int=9)), report_action="confirm")
        review("confirm")
        row, = presentation(snapshot())["rows"]
        self.assertEqual(row["reports"][0]["report_review"]["status"], "confirmed")
        with self.assertRaisesRegex(ValueError, "inventory_changed"):
            decision(self.hass, self.entry, dict(key="alias", owner=self.node, report_action="reject", token=stale))
        review("reject")
        self.assertEqual(len(self.entry.data["nodes"]), 1)
        self.assertEqual(len(presentation(snapshot())["rows"]), 2)
        review("clear")
        self.assertEqual(len(presentation(snapshot())["rows"]), 1)
        review("reject")
        apply(policy="observe", publish=[])
        self.assertEqual({r["device_id"] for r in self.entry.data["nodes"]}, {"main", "alias"})
        self.assertTrue(all(r["node"] for r in presentation(snapshot())["rows"]))

    def test_certain_match_is_accepted_without_a_stored_decision(self):
        owner = dict(key="owner", node="owner", policy="supervise", macs=[self.mac], ips=[], sources=["topology"])
        twin = dict(key="twin", node=None, policy="review", macs=[self.mac], ips=[], sources=["registry"])
        out = presentation({"rows": [owner, twin]})["rows"]
        self.assertEqual([r["key"] for r in out], ["owner"])
        self.assertEqual(out[0]["reports"][0]["report_review"], {"owner": "owner", "status": "confirmed", "auto": True})
        rejected = dict(twin, report_review={"owner": "owner", "status": "rejected"})
        self.assertEqual({r["key"] for r in presentation({"rows": [owner, rejected]})["rows"]}, {"owner", "twin"},
                         "a stored rejection keeps the report apart")

    def test_next_address_of_infrastructure_is_proposed_as_its_interface(self):
        def row(key, mac, kind=None):
            return dict(key=key, node=key if kind else None, policy="supervise" if kind else "review", macs=[mac],
                        ips=[], sources=["registry"], identity=[{"field": "type", "value": kind}] if kind else [])
        ap = row("ap", "98:00:00:00:1e:49", "access_point")
        client = row("laptop", "98:00:00:00:1e:60", "device")
        out = {r["key"]: r for r in presentation({"rows": [
            ap, client, row("next", "98:00:00:00:1e:4a"), row("far", "98:00:00:00:1e:55"),
            row("private", "9a:00:00:00:1e:4a"), row("beside-client", "98:00:00:00:1e:61")]})["rows"]}
        self.assertEqual(out["next"]["suggested_owner"], "ap")
        for key in ("far", "private", "beside-client"):
            self.assertNotIn("suggested_owner", out[key], key)

    def test_adopted_tracker_joins_its_router_network(self):
        router, client = str(UUID(int=7)), str(UUID(int=8))
        records = [{"node_id": router, "name": "Synthetic Router", "node_type": "router", "device_id": "router-device"}]
        entities = Obj(async_get=lambda entity_id: Obj(config_entry_id="router-entry"))
        devices = Obj(async_get=lambda device_id: Obj(config_entry_id="router-entry", config_entries={"router-entry"}))
        state = Obj(state="home", attributes={"source_type": "router", "connection": "host"})
        with patch("custom_components.ha_network_center.discovery.er.async_get", return_value=entities), \
                patch("custom_components.ha_network_center.discovery.dr.async_get", return_value=devices):
            record = {"node_id": client, "name": "Synthetic Client", "inventory_tracker": "device_tracker.client"}
            self.assertTrue(adopt_router_tracker(self.hass, records, record, state))
            self.assertEqual((record["router_tracker"], record["tracker_router_id"], record["link"]),
                             ("device_tracker.client", router, "wifi"))
            placed = {"node_id": client, "name": "Placed", "inventory_tracker": "device_tracker.client", "parent_id": router}
            self.assertFalse(adopt_router_tracker(self.hass, records, placed, state), "a declared place is kept")
            two = [*records, {"node_id": str(UUID(int=9)), "name": "Second", "node_type": "router", "device_id": "other"}]
            unsure = {"node_id": client, "name": "Unsure", "inventory_tracker": "device_tracker.client"}
            self.assertFalse(adopt_router_tracker(self.hass, two, unsure, state), "two possible routers decide nothing")

    def test_declared_router_tracker_is_presence_only_without_a_probe(self):
        state = Obj(state="home", last_reported=Obj(timestamp=lambda: 100), attributes={"source_type": "router"})
        entry = Obj(platform="synthetic_router", disabled_by=None, device_id="other-device")
        def read(**fields):
            node = Node(UUID(self.node), "Lab", router_tracker="device_tracker.lab", **fields)
            return inventory_observation(node, Obj(get=lambda _: state), Obj(async_get=lambda _: entry), 110)
        self.assertTrue(read().reachable, "a client known only through its router is present")
        self.assertTrue(read(device_id="cast-device", inventory_tracker="device_tracker.lab").reachable,
                        "linking another Home Assistant device keeps the declared tracker")
        self.assertIsNone(read(state_entity="binary_sensor.lab"), "a reachability entity stays the only proof")

    def test_tracker_evidence_requires_external_fresh_router_source(self):
        node = Node(UUID(self.node), "Lab", device_id="device", inventory_tracker="device_tracker.lab")
        state = Obj(state="home", last_reported=Obj(timestamp=lambda: 100), attributes={"source_type": "router"})
        entry = Obj(platform="nmap_tracker", disabled_by=None, device_id="device")
        def read(now):
            return inventory_observation(node, Obj(get=lambda _: state), Obj(async_get=lambda _: entry), now)
        self.assertTrue(read(110).reachable)
        self.assertIsNone(read(500))
        state.state = "not_home"
        self.assertFalse(read(110).reachable)
        entry.platform = "ha_network_center"
        self.assertIsNone(read(110))
