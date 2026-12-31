"""Network inventory discovery, reconciliation and native presence regressions."""
import time
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import patch
from uuid import UUID

from homeassistant.helpers import device_registry as dr

from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.runtime.inventory_monitor import sightings
from custom_components.ha_network_center.inventory.discovery import routers_by_entry
from custom_components.ha_network_center.inventory.known_devices import separated
from custom_components.ha_network_center.inventory.network_inventory import (
    adopt_router_tracker, arp_neighbors, as_association, decision, inventory_rows, listed_tracker, presentation, preview, readable,
)
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.sources.presence import read_trackers, silence, tracker_silence
from custom_components.ha_network_center.sources.provider_settings import SourceStates
from custom_components.ha_network_center.sources.withdrawn import Withdrawn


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
        # What the entity registry keeps of a tracker: nothing, unless a test says it.
        self.entities = {}
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.dr.async_get", return_value=devices))
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_get",
                                return_value=Obj(async_get=self.entities.get)))
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_entries_for_device", return_value=[]))

    def test_a_listener_is_no_client_and_the_clients_it_hears_join_their_rows(self):
        """A Wi-Fi listener's device holds every client tracker: each joins the row of its MAC address."""
        from homeassistant.core import State

        known = Obj(entity_id="device_tracker.known", unique_id="hnc_listener_020000000001_client_020000000001",
                    platform="mqtt", disabled_by=None, device_id="listener", domain="device_tracker")
        new = Obj(entity_id="device_tracker.new", unique_id="hnc_listener_020000000001_client_020000000003",
                  platform="mqtt", disabled_by=None, device_id="listener", domain="device_tracker")
        listening = Obj(entity_id="sensor.listener_status", unique_id="hnc_listener_020000000001_status",
                        platform="mqtt", disabled_by=None, device_id="listener", domain="sensor")
        self.entry.data["nodes"][0]["mac_addresses"] = [self.mac]
        self.devices.append(Obj(id="listener", name="Synthetic listener", name_by_user=None, disabled_by=None,
                                identifiers={("mqtt", "hnc_listener_020000000001")}, connections=set(),
                                manufacturer="Network Center", model="Wi-Fi listener (Docker)"))
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_get",
                                return_value=Obj(entities={item.entity_id: item for item in (known, new, listening)})))
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_entries_for_device",
                                return_value=[known, new]))
        long_ago = datetime.fromtimestamp(1000, UTC)
        states = {"device_tracker.known": State("device_tracker.known", "home", {"mac": self.mac},
                                                last_changed=long_ago, last_reported=long_ago, last_updated=long_ago),
                  "device_tracker.new": State("device_tracker.new", "not_home", {"mac": "02:00:00:00:00:03"}),
                  "sensor.listener_status": State("sensor.listener_status", "listening")}
        self.hass.states = Obj(get=states.get)
        heard = inventory_rows(self.hass, self.entry)
        self.assertGreater(heard[self.node]["located_at"], time.time() - 60,
                           "a client heard now has been seen now, whenever its tracker last reported")
        self.assertNotIn("located_at", heard["mac:02:00:00:00:00:03"], "a client no longer heard has not")
        states["sensor.listener_status"] = State("sensor.listener_status", "error")
        self.assertNotIn("located_at", inventory_rows(self.hass, self.entry)[self.node],
                         "a listener that stopped listening has seen nothing")
        states["sensor.listener_status"] = State("sensor.listener_status", "listening")
        rows = {row["key"]: row for row in preview(self.hass, self.entry)["rows"]}
        self.assertNotIn("listener", rows, "the listener itself is not a device to review")
        self.assertEqual((rows[self.node]["sources"], rows[self.node]["trackers"]),
                         (["topology", "wifi_listener"], ["device_tracker.known"]))
        self.assertEqual((rows["mac:02:00:00:00:00:03"]["policy"], rows["mac:02:00:00:00:00:03"]["sources"]),
                         ("review", ["wifi_listener"]), "a device the router does not list is new to review")
        self.entry.options = {"disabled_network_sources": ["wifi_listener"]}
        rows = {row["key"]: row for row in preview(self.hass, self.entry)["rows"]}
        self.assertEqual(list(rows), [self.node], "the listeners' source turned off reads nothing of them")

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
        self.assertNotIn("importance", record, "an equipment a device joins keeps its own tracking")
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
        self.assertEqual(self.entry.data["nodes"][0].get("importance", "normal"), "normal")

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
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_get",
                                return_value=Obj(async_get=lambda _: tracker)))
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_entries_for_device",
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
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_entries_for_device",
                                side_effect=lambda registry, device, **kwargs: [tracker] if device == "channel" else []))
        row = next(item for item in preview(self.hass, self.entry)["rows"] if item["device"] == "channel")
        self.assertEqual((row["trackers"], row.get("optional_kind")), ([tracker.entity_id], None))

    def test_shared_mac_does_not_bind_arbitrary_registry_device(self):
        # Each holds the shared address and one of its own: no report carries them all, so nothing says it is one device.
        for key, own in (("first", self.other), ("second", "02:00:00:00:00:03")):
            self.reported(key, self.mac, own)
        rows = preview(self.hass, self.entry, [(self.mac, "192.0.2.3")])
        self.assertTrue(all(r["conflict"] for r in rows["rows"] if r["device"]))
        with self.assertRaisesRegex(ValueError, "invalid_association"):
            decision(self.hass, self.entry, dict(key="first", target=self.node, policy="observe",
                     publish=[], token=rows["token"]), [(self.mac, "192.0.2.3")])

    def test_a_supervision_tool_is_told_apart_by_its_manifest(self):
        """The rule reads what each integration declares to Home Assistant: no tool is named in the code."""
        from homeassistant.loader import IntegrationNotLoaded

        from custom_components.ha_network_center.sources.registry import hardware_identity

        manifests = {"demo_watch": ("Demo Watch (ICMP)", "service"), "broker": ("Broker", "service"), "maker": ("Maker", "device")}
        def loaded(_hass, domain):
            if domain not in manifests:
                raise IntegrationNotLoaded(domain)
            name, kind = manifests[domain]
            return Obj(name=name, integration_type=kind)
        self.hass.config_entries = Obj(async_get_entry=lambda key: Obj(domain=key) if key != "gone" else None)
        def identity(entry, manufacturer, model="EX-1"):
            return hardware_identity(self.hass, Obj(manufacturer=manufacturer, model=model, config_entry_id=entry, identifiers=set()))
        with patch("custom_components.ha_network_center.sources.registry.async_get_loaded_integration", side_effect=loaded):
            self.assertEqual(identity("demo_watch", "Demo Watch"), {}, "its own name is no maker, and its model describes the tool")
            self.assertEqual(identity("demo_watch", "Example Works"), {"manufacturer": "Example Works", "model": "EX-1"})
            self.assertEqual(identity("broker", "Example Works"), {"manufacturer": "Example Works", "model": "EX-1"},
                             "a service that carries the devices of others names their makers")
            self.assertEqual(identity("maker", "Maker"), {"manufacturer": "Maker", "model": "EX-1"}, "a maker's own integration names a maker")
            for unknown in ("absent", "gone", None):
                self.assertEqual(identity(unknown, "Demo Watch"), {"manufacturer": "Demo Watch", "model": "EX-1"}, "without a manifest nothing is guessed")
            self.assertEqual(identity("demo_watch", None, None), {})
            self.reported("watched", self.mac, manufacturer="Demo Watch").config_entry_id = "demo_watch"
            row = next(row for row in preview(self.hass, self.entry)["rows"] if row["key"] == "watched")
            self.assertEqual((row["tools"], row["identity"]), (["Demo Watch"], []))

    def reported(self, key, *macs, name=None, by_user=None, manufacturer=None, model=None):
        """A device of the registry that one integration reports under these addresses."""
        device = Obj(id=key, name=name or key, name_by_user=by_user, disabled_by=None, identifiers=set(),
                     manufacturer=manufacturer, model=model, connections={("mac", mac) for mac in macs})
        self.devices.append(device)
        return device

    def phone(self):
        """A new phone that three integrations report, one of them with its router tracker."""
        self.reported("cast", self.mac, name="Example Corp.", manufacturer="Example Corp.")
        self.reported("scan", self.mac, name="Example Corp. 00:00:01")
        self.reported("router", self.mac, name="phone-of-lea")
        self.states = {"device_tracker.phone": Obj(state="home", last_reported=datetime.fromtimestamp(200, UTC), attributes={
            "source_type": "router", "host_name": "phone-of-lea", "ip": "192.0.2.61"})}
        tracker = Obj(entity_id="device_tracker.phone", domain="device_tracker", platform="synthetic_router", device_id="router",
                      disabled_by=None, unique_id="phone", config_entry_id=None)
        self.hass.states.get = self.states.get
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_get",
                                return_value=Obj(async_get=lambda key: tracker if key == tracker.entity_id else None)))
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_entries_for_device",
                                side_effect=lambda registry, device, **kwargs: [tracker] if device == "router" else []))

    def decide(self, key, policy="observe", publish=(), **extra):
        token = preview(self.hass, self.entry)["token"]
        self.entry.data["nodes"], self.entry.options = decision(
            self.hass, self.entry, dict(key=key, policy=policy, publish=list(publish), token=token, **extra))

    def test_a_new_device_several_integrations_report_is_one_device(self):
        self.phone()
        view = {row["key"]: row for row in presentation(preview(self.hass, self.entry))["rows"]}
        self.assertEqual(set(view), {self.node, "router"}, "three reports of one address are one device to review")
        row = view["router"]
        self.assertEqual((row["name"], row["conflict"], row["ips"], row["trackers"]),
                         ("phone-of-lea", False, ["192.0.2.61"], ["device_tracker.phone"]))
        self.assertEqual([(report["key"], report["report_review"]) for report in row["reports"]],
                         [(key, {"owner": "router", "status": "confirmed", "auto": True}) for key in ("cast", "scan")])
        self.assertIn("Example Corp.", [fact["value"] for fact in row["identity"] if fact["field"] == "manufacturer"],
                      "what each report says is told on the device")
        seen, changes = sightings(view.values(), ())
        self.assertEqual([(kind, found["name"], owner) for kind, found, owner in changes], [("device_discovered", "phone-of-lea", None)],
                         "one discovery, whatever the number of integrations that report the device")
        self.assertLessEqual({"key:router", "key:cast", "key:scan", "mac:" + self.mac}, seen)
        self.assertEqual(sightings(view.values(), seen)[1], [])
        before = preview(self.hass, self.entry)["token"]
        self.states["device_tracker.phone"].last_reported = datetime.fromtimestamp(900, UTC)
        self.assertEqual(preview(self.hass, self.entry)["token"], before)
        self.states.clear()
        self.assertEqual({row["key"] for row in presentation(preview(self.hass, self.entry))["rows"]}, {self.node, "router"},
                         "the row that stands for the device does not follow what its tracker says now")

    def test_an_answer_holds_while_the_sources_come_and_go(self):
        self.phone()
        address = self.entry.data["nodes"]
        shown = preview(self.hass, self.entry)
        request = {"key": "router", "policy": "observe", "publish": [], "token": shown["token"]}
        # The neighbour table sees the phone at the address its router gives, as it does every other minute.
        seen = preview(self.hass, self.entry, [(self.mac, "192.0.2.61")])
        rows = [{row["key"]: row for row in view["rows"]}["router"] for view in (shown, seen)]
        self.assertNotEqual(rows[0]["ip_sources"], rows[1]["ip_sources"])
        self.assertNotEqual(rows[0]["sources"], rows[1]["sources"])
        records, _options = decision(self.hass, self.entry, request, [(self.mac, "192.0.2.61")])
        self.assertEqual(len(records), len(address) + 1, "who sees a device now refuses no answer about it")
        # What identifies a device, or a record, still does.
        for change in ({"neighbors": [("02:00:00:00:00:77", "192.0.2.77")]}, {"name": "Renamed meanwhile"}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "inventory_changed"):
                if "name" in change:
                    self.entry.data["nodes"] = [{**address[0], **change}, *address[1:]]
                decision(self.hass, self.entry, request, change.get("neighbors", ()))

    def test_a_new_device_keeps_the_name_that_tells_the_most(self):
        self.phone()
        def name():
            return next(row["name"] for row in presentation(preview(self.hass, self.entry))["rows"] if not row["node"])
        self.devices[1].name_by_user = "Lea"
        self.assertEqual(name(), "Lea", "a name given by hand comes before any other")
        self.devices[1].name_by_user = None
        self.devices[2].name = "android"
        self.states.clear()
        self.assertEqual(name(), "Example Corp.", "a manufacturer says more than a generic default or an address")
        self.devices[0].name = "192.0.2.61"
        self.devices[1].name = "Kitchen tablet"
        self.assertEqual(name(), "Kitchen tablet")

    def test_adding_a_device_several_integrations_report_records_all_of_it_once(self):
        self.phone()
        router = str(UUID(int=5))
        self.entry.data["nodes"].append({"node_id": router, "name": "Router", "node_type": "router"})
        with patch("custom_components.ha_network_center.inventory.network_inventory.tracker_router", return_value=router):
            # An open window may still name one of the reports: the answer is for the device.
            self.decide("cast", "supervise")
        added = self.entry.data["nodes"][-1]
        self.assertEqual({key: added.get(key) for key in ("name", "device_id", "mac_addresses", "ip", "inventory_tracker", "tracker_router_id")},
                         {"name": "phone-of-lea", "device_id": "router", "mac_addresses": [self.mac], "ip": "192.0.2.61",
                          "inventory_tracker": "device_tracker.phone", "tracker_router_id": router})
        rows = {row["key"]: row for row in presentation(preview(self.hass, self.entry))["rows"]}
        self.assertEqual(set(rows), {self.node, router, added["node_id"]}, "no report is left to answer")
        self.assertEqual({report["key"] for report in rows[added["node_id"]]["reports"]}, {"cast", "scan"})

    def test_the_tracker_of_another_report_tells_the_router_without_being_adopted(self):
        self.phone()
        # The router's report holds one address of the two: the device that holds both stands for it.
        self.devices[0].connections = {("mac", self.mac), ("mac", self.other)}
        router = str(UUID(int=5))
        self.entry.data["nodes"].append({"node_id": router, "name": "Router", "node_type": "router"})
        with patch("custom_components.ha_network_center.inventory.network_inventory.tracker_router", return_value=router):
            self.decide("cast", "supervise")
        added = self.entry.data["nodes"][-1]
        self.assertEqual((added["device_id"], added["mac_addresses"], added["router_tracker"], added["tracker_router_id"]),
                         ("cast", [self.mac, self.other], "device_tracker.phone", router))
        self.assertNotIn("inventory_tracker", added, "a record adopts the tracker of its own device only")

    def test_a_new_device_joins_an_equipment_that_already_has_everything(self):
        self.phone()
        self.reported("known", self.other, name="Phone")
        self.entry.data["nodes"][0].update(device_id="known", mac_addresses=[self.other], ip="192.0.2.60", importance="critical",
                                           inventory_entities=["band"], state_entity="binary_sensor.phone", state_source="ping_entity")
        before = dict(self.entry.data["nodes"][0])
        self.decide("router", "observe", target=self.node)
        self.assertEqual({key: value for key, value in self.entry.data["nodes"][0].items() if key != "yaml_key"},
                         {**before, "mac_addresses": [self.mac, self.other]},
                         "the equipment gains the address and keeps its device, its address, its tracking and its entities")
        row, = presentation(preview(self.hass, self.entry))["rows"]
        self.assertEqual({report["key"]: report["report_review"]["status"] for report in row["reports"]},
                         {"router": "confirmed", "cast": "confirmed", "scan": "confirmed"}, "one answer is for every report")

    def separate(self, macs, keys=()):
        """The equipment without a device it gathered, as the panel asks it."""
        devices = {device.id: device for device in self.devices}
        with patch("custom_components.ha_network_center.inventory.known_devices.dr.async_get", return_value=Obj(async_get=devices.get)), \
                patch("custom_components.ha_network_center.inventory.known_devices.er.async_get", return_value=Obj(async_get={}.get)):
            entry = Obj(options=self.entry.options, runtime_data=Obj(source_states=Obj(withdrawn=Withdrawn())))
            record, self.entry.options = separated(self.hass, entry, self.entry.data["nodes"][0], macs, keys)
        self.entry.data["nodes"][0] = record

    def view(self):
        return {row["key"]: row for row in presentation(preview(self.hass, self.entry))["rows"]}

    def test_a_device_associated_with_an_equipment_is_taken_apart_again(self):
        self.phone()
        self.reported("known", self.other, name="Phone")
        self.entry.data["nodes"][0].update(device_id="known", mac_addresses=[self.other], ip="192.0.2.60", state_entity="binary_sensor.phone")
        before, alone = dict(self.entry.data["nodes"][0]), self.view()
        self.assertNotIn("gathered", alone[self.node])
        self.decide("router", "observe", target=self.node)
        row, = self.view().values()
        self.assertEqual(row["gathered"], [{"kind": "report", "macs": [self.mac], "keys": ["cast", "router", "scan"], "by_hand": True, "name": "phone-of-lea"}],
                         "one device whatever the number of integrations that report it, and the one of the equipment is not offered")
        self.separate([self.mac], ["cast", "router", "scan"])
        self.assertEqual({key: value for key, value in self.entry.data["nodes"][0].items() if key != "yaml_key"}, before, "it keeps all it had")
        after = self.view()
        self.assertEqual(set(after), set(alone))
        self.assertFalse(any(row["conflict"] or row.get("report_review") for row in after.values()), "two devices, and nothing shared")
        self.assertEqual((after["router"]["policy"], after["router"]["name"], len(after["router"]["reports"])), ("review", "phone-of-lea", 2))
        self.assertEqual(self.entry.options, {"inventory_report_reviews": {}, "known_refused": {self.node: [self.mac]}},
                         "the inventory does not ask again whether the two are one")

    def test_a_device_kept_apart_by_an_earlier_version_gets_its_address_back(self):
        self.reported("known", self.other, name="Phone")
        self.reported("router", self.mac, name="phone-of-lea")
        self.entry.data["nodes"][0].update(device_id="known", mac_addresses=[self.mac, self.other])
        self.entry.options = {"inventory_report_reviews": {"router": {"owner": self.node, "status": "rejected"}}}
        row = self.view()[self.node]
        self.assertTrue(row["conflict"], "the address stayed with the equipment")
        self.assertEqual([(part["kind"], part["macs"], part["name"]) for part in row["gathered"]],
                         [("report", [self.mac], "phone-of-lea"), ("own", [self.other], "Phone")])
        self.separate([self.mac], ["router"])
        self.assertFalse(any(row["conflict"] for row in self.view().values()))

    def test_a_device_that_joins_adds_the_entities_the_request_publishes(self):
        self.reported("lamp", self.mac)
        self.entry.data["nodes"][0]["inventory_entities"] = ["band"]
        self.decide("lamp", target=self.node, publish=["presence"])
        self.assertEqual(self.entry.data["nodes"][0]["inventory_entities"], ["band", "presence"], "none is withdrawn")

    def test_an_interface_without_a_home_assistant_device_is_attached_like_any_other(self):
        # The neighbour table, an agent or a Wi-Fi listener alone saw it: Home Assistant holds no device for it.
        point, near = "00:00:5e:00:53:41", "00:00:5e:00:53:43"
        record = {"node_id": self.node, "name": "Cellar access point", "node_type": "access_point", "mac_addresses": [point],
                  "ip": "192.0.2.5", "importance": "critical", "state_entity": "binary_sensor.cellar", "state_source": "ping_entity"}
        self.entry.data["nodes"] = [record]
        neighbors = [(point, "192.0.2.5"), (near, "192.0.2.9")]
        def answer(**change):
            token = preview(self.hass, self.entry, neighbors)["token"]
            return decision(self.hass, self.entry, as_association({"key": "mac:" + near, "token": token, **change}), neighbors)
        rows = {row["key"]: row for row in presentation(preview(self.hass, self.entry, neighbors))["rows"]}
        self.assertEqual((rows["mac:" + near]["device"], rows["mac:" + near]["suggested_owner"]), (None, self.node))
        attached = answer(owner=self.node, report_action="attach")
        self.assertEqual(attached, answer(target=self.node, policy="supervise", publish=[]), "the one answer, whichever window gives it")
        self.assertEqual({key: value for key, value in attached[0][0].items() if key != "yaml_key"}, {**record, "mac_addresses": [point, near]},
                         "it gains the address and keeps its own, its tracking and its sources")
        self.assertEqual(attached[1], {}, "nothing is left to review")
        for owner in ("", str(UUID(int=9)), "mac:" + near):
            with self.subTest(owner=owner), self.assertRaisesRegex(ValueError, "invalid_association"):
                answer(owner=owner, report_action="attach")
        self.entry.data["nodes"] = attached[0]
        row, = presentation(preview(self.hass, self.entry, neighbors))["rows"]
        self.assertEqual((row["key"], row["macs"]), (self.node, [point, near]))

    def test_a_device_joins_an_equipment_in_the_tree_only(self):
        self.phone()
        with self.assertRaisesRegex(ValueError, "invalid_association"):
            self.decide("router", target=str(UUID(int=9)))
        self.entry.data["nodes"][0]["inventory_hidden"] = True
        with self.assertRaisesRegex(ValueError, "invalid_association"):
            self.decide("router", target=self.node)

    def test_a_device_without_an_address_joins_by_its_report(self):
        self.entry.data["nodes"][0].update(device_id="known", mac_addresses=[self.other])
        self.reported("known", self.other)
        self.reported("companion")
        tracker = Obj(entity_id="device_tracker.companion", domain="device_tracker", platform="companion", device_id="companion",
                      disabled_by=None, unique_id="companion")
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_entries_for_device",
                                side_effect=lambda registry, device, **kwargs: [tracker] if device == "companion" else []))
        self.decide("companion", target=self.node)
        self.assertEqual(self.entry.options["inventory_report_reviews"], {"companion": {"owner": self.node, "status": "confirmed"}})
        self.assertEqual(self.entry.data["nodes"][0]["mac_addresses"], [self.other])
        row, = presentation(preview(self.hass, self.entry))["rows"]
        self.assertEqual([report["key"] for report in row["reports"]], ["companion"])

    def test_reports_told_apart_or_claimed_by_an_equipment_stay_apart(self):
        self.phone()
        def open_rows():
            return {row["key"]: row["conflict"] for row in presentation(preview(self.hass, self.entry))["rows"] if not row["node"]}
        self.entry.options = {"inventory_report_reviews": {"scan": {"owner": self.node, "status": "rejected"}}}
        self.assertEqual(open_rows(), {"cast": True, "router": True, "scan": True}, "a report taken apart is not joined again")
        self.entry.options = {"inventory_report_reviews": {"scan": {"owner": self.node, "status": "confirmed"}}}
        self.assertEqual(open_rows(), {}, "a report confirmed for an equipment brings the others along")
        self.entry.options = {}
        other = str(UUID(int=2))
        self.entry.data["nodes"][0]["mac_addresses"] = [self.mac]
        self.entry.data["nodes"].append({"node_id": other, "name": "Other", "mac_addresses": [self.mac]})
        self.assertEqual(open_rows(), {"cast": True, "router": True, "scan": True}, "two equipment claim the address: nothing is guessed")

    def test_two_devices_at_one_address_are_not_the_reports_of_one(self):
        self.phone()
        self.reported("tablet", self.other)
        rows = {row["key"]: row for row in presentation(preview(self.hass, self.entry, [(self.other, "192.0.2.61")]))["rows"]}
        self.assertTrue(rows["router"]["ip_conflict"])
        self.assertTrue(rows["tablet"]["ip_conflict"])
        token = preview(self.hass, self.entry, [(self.other, "192.0.2.61")])["token"]
        records, _ = decision(self.hass, self.entry, dict(key="router", policy="observe", publish=[], token=token), [(self.other, "192.0.2.61")])
        self.assertNotIn("ip", records[-1], "an address two devices hold is recorded for neither")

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
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_entries_for_device",
                                side_effect=members))
        snapshot = preview(self.hass, self.entry)
        self.assertEqual({r["device"] for r in presentation(snapshot)["rows"]}, {"configured", "lan", "unknown"})
        self.assertEqual(len(presentation(snapshot, True)["rows"]), 5)

    def test_a_position_tracker_is_no_new_device_while_its_integration_starts(self):
        """Its state says nothing yet: Home Assistant's registry keeps that it follows a position, not a connection."""
        follows = {"phone": "position", "client": "connection", "older": None}
        for key, kind in follows.items():
            self.devices.append(Obj(id=key, name=f"Synthetic {key}", name_by_user=None, disabled_by=None, entry_type=None, identifiers=set(), connections=set()))
            self.entities[f"device_tracker.{key}"] = Obj(capabilities={"tracking_type": kind} if kind else None)
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_entries_for_device",
                                side_effect=lambda registry, device, **kwargs: [Obj(domain="device_tracker", platform="synthetic", unique_id=device, device_id=device,
                                                                                    disabled_by=None, entity_id=f"device_tracker.{device}")]))
        for said in (None, Obj(state="unavailable", last_reported=None, attributes={"restored": True})):
            with self.subTest(state=said and said.state):
                self.hass.states.get = lambda _entity, said=said: said
                snapshot = preview(self.hass, self.entry)
                self.assertEqual({row["device"] for row in presentation(snapshot)["rows"] if row["device"]}, {"client", "older"})
                self.assertEqual(sightings(presentation(snapshot)["rows"], {"key:phone"})[1] and
                                 {row["device"] for _, row, _ in sightings(presentation(snapshot)["rows"], ())[1] if row["device"]}, {"client", "older"})
                self.assertIn("phone", {row["device"] for row in presentation(snapshot, True)["rows"]}, "the alternate view still lists it")
        # An MQTT tracker is written as a position whatever it follows: silent and without an address, it is no news either.
        self.entities["device_tracker.phone"] = Obj(platform="mqtt", capabilities={"tracking_type": "position"})
        self.hass.states.get = lambda _entity: None
        self.assertNotIn("phone", {row["device"] for row in presentation(preview(self.hass, self.entry))["rows"]})
        # Its state speaks first, whatever the registry keeps.
        self.hass.states.get = lambda _entity: Obj(state="home", last_reported=None, attributes={"source_type": "router"})
        self.assertIn("phone", {row["device"] for row in presentation(preview(self.hass, self.entry))["rows"]})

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
        self.enterContext(patch("custom_components.ha_network_center.inventory.network_inventory.er.async_entries_for_device",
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

    def test_radio_interface_is_recognised_by_a_declared_bssid(self):
        def row(key, mac, kind=None, bssids=()):
            item = dict(key=key, node=key if kind else None, policy="supervise" if kind else "review", macs=[mac],
                        ips=[], sources=["registry"], identity=[{"field": "type", "value": kind}] if kind else [])
            return dict(item, bssids=list(bssids)) if bssids else item
        ap = row("ap", "1c:00:00:00:01:10", "access_point",
                 ["1e:00:00:00:01:11", "1e:00:00:00:01:12", "02:00:00:00:01:13"])
        clients = [row("one", "1c:00:00:00:01:11"), row("two", "1c:00:00:00:01:12"), row("three", "1c:00:00:00:01:13")]
        out = {r["key"]: r for r in presentation({"rows": [ap, *clients]})["rows"]}
        self.assertEqual({key: out[key].get("suggested_owner") for key in ("one", "two", "three")},
                         {"one": "ap", "two": "ap", "three": "ap"},
                         "the third radio, three steps away, is recognised by its declared BSSID")
        private = row("private", "1e:00:00:00:01:13")
        self.assertNotIn("suggested_owner", {r["key"]: r for r in presentation({"rows": [ap, private]})["rows"]}["private"],
                         "a locally administered address proposes nothing")
        other = row("other", "2c:00:00:00:02:10", "access_point", ["2e:00:00:00:01:13"])
        out = {r["key"]: r for r in presentation({"rows": [ap, other, clients[2]]})["rows"]}
        self.assertNotIn("suggested_owner", out["three"], "two access points could own it: nothing is proposed")
        stranger = row("stranger", "1c:00:00:00:09:99")
        self.assertNotIn("suggested_owner", {r["key"]: r for r in presentation({"rows": [ap, stranger]})["rows"]}["stranger"],
                         "an address that matches no BSSID and lies far from the access point proposes nothing")

    def test_adopted_tracker_joins_its_router_network(self):
        router, client = str(UUID(int=7)), str(UUID(int=8))
        records = [{"node_id": router, "name": "Synthetic Router", "node_type": "router", "device_id": "router-device"}]
        entities = Obj(async_get=lambda entity_id: Obj(config_entry_id="router-entry", platform="tplink_router"))
        devices = Obj(async_get=lambda device_id: Obj(config_entry_id="router-entry", config_entries={"router-entry"}))
        with patch("custom_components.ha_network_center.inventory.discovery.er.async_get", return_value=entities), \
                patch("custom_components.ha_network_center.inventory.discovery.dr.async_get", return_value=devices):
            record = {"node_id": client, "name": "Synthetic Client", "inventory_tracker": "device_tracker.client"}
            self.assertTrue(adopt_router_tracker(self.hass, records, record))
            self.assertEqual((record["router_tracker"], record["tracker_router_id"]), ("device_tracker.client", router))
            self.assertNotIn("link", record, "what the router says of the link stays a reading: an administrator declares it")
            placed = {"node_id": client, "name": "Placed", "inventory_tracker": "device_tracker.client", "parent_id": router}
            self.assertFalse(adopt_router_tracker(self.hass, records, placed), "a declared place is kept")
            two = [*records, {"node_id": str(UUID(int=9)), "name": "Second", "node_type": "router", "device_id": "other"}]
            unsure = {"node_id": client, "name": "Unsure", "inventory_tracker": "device_tracker.client"}
            self.assertFalse(adopt_router_tracker(self.hass, two, unsure), "two possible routers decide nothing")

    def test_a_client_takes_the_only_tracker_a_router_of_the_topology_lists_it_with(self):
        router, point, client, other = (str(UUID(int=number)) for number in range(7, 11))
        records = [{"node_id": router, "name": "Synthetic box", "node_type": "gateway", "device_id": "box"},
                   {"node_id": point, "name": "Synthetic access point", "node_type": "access_point", "parent_id": router, "device_id": "point"}]
        kinds = {"device_tracker.listed": ("box-entry", "synthetic_box"), "device_tracker.point": ("point-entry", "synthetic_point"),
                 "device_tracker.scan": ("scan-entry", "nmap_tracker"), "device_tracker.second": ("box-entry", "synthetic_box")}
        entities = {entity: Obj(entity_id=entity, unique_id=entity, config_entry_id=entry, platform=platform, disabled_by=None,
                                capabilities={"tracking_type": "connection"}) for entity, (entry, platform) in kinds.items()}
        devices = {name: Obj(config_entry_id=f"{name}-entry", config_entries={f"{name}-entry"}) for name in ("box", "point")}
        states = {}
        hass = Obj(states=Obj(get=states.get))
        module = "custom_components.ha_network_center.inventory.discovery."
        with patch(module + "er.async_get", return_value=Obj(async_get=entities.get)), patch(module + "dr.async_get", return_value=Obj(async_get=devices.get)):
            routers = routers_by_entry(hass, records)
            self.assertEqual(routers, {"box-entry": {router}}, "an access point that lists the network is no router of it")

            def listed(*trackers, known=(), **record):
                every = [*records, *known]
                return listed_tracker(hass, every, {"node_id": client, "name": "Client", **record}, trackers, routers)

            found = {"router_tracker": "device_tracker.listed", "tracker_router_id": router}
            self.assertEqual(listed("device_tracker.listed"), found)
            self.assertEqual(listed("device_tracker.listed", "device_tracker.point", "device_tracker.scan"), found, "the others are of no router")
            self.assertEqual(listed("device_tracker.listed", assigned_router_id=router), found)
            for title, trackers, record in (
                ("no tracker", (), {}), ("a tracker that left", ("device_tracker.gone",), {}), ("none of a router", ("device_tracker.point", "device_tracker.scan"), {}),
                ("two of the same router", ("device_tracker.listed", "device_tracker.second"), {}),
                ("declared on another network", ("device_tracker.listed",), {"assigned_router_id": other}),
                ("a declared parent", ("device_tracker.listed",), {"parent_id": point}), ("the root", ("device_tracker.listed",), {"is_root": True}),
                ("a tracker of its own", ("device_tracker.listed",), {"router_tracker": "device_tracker.own", "tracker_router_id": other}),
                ("the backbone", ("device_tracker.listed",), {"node_type": "switch"}), ("ignored", ("device_tracker.listed",), {"inventory_hidden": True}),
                ("a tracker another record declares", ("device_tracker.listed",),
                 {"known": [{"node_id": other, "router_tracker": "device_tracker.listed", "tracker_router_id": router}]}),
            ):
                with self.subTest(title=title):
                    self.assertEqual(listed(*trackers, **record), {})
            states["device_tracker.listed"] = Obj(attributes={"source_type": "gps"})
            self.assertEqual(listed("device_tracker.listed"), {}, "a position lists no client")
            states.clear()
            entities["device_tracker.listed"].disabled_by = "user"
            self.assertEqual(listed("device_tracker.listed"), {}, "nor a disabled tracker")

    def test_declared_router_tracker_is_presence_only_without_a_probe(self):
        state = Obj(state="home", last_reported=Obj(timestamp=lambda: 100), attributes={"source_type": "router"})
        entry = Obj(platform="synthetic_router", disabled_by=None, device_id="other-device")
        def read(**fields):
            node = Node(UUID(self.node), "Lab", router_tracker="device_tracker.lab", **fields)
            return read_trackers(node, Obj(get=lambda _: state), Obj(async_get=lambda _: entry), 110)[0]
        self.assertTrue(read().reachable, "a client known only through its router is present")
        self.assertTrue(read(device_id="cast-device", inventory_tracker="device_tracker.lab").reachable,
                        "linking another Home Assistant device keeps the declared tracker")
        self.assertIsNone(read(state_entity="binary_sensor.lab"), "a reachability entity stays the only proof")

    def test_every_attached_tracker_counts_and_the_most_direct_fresh_one_decides(self):
        # Synthetic trackers: a router's client list, an Nmap scan and a phone's position.
        entries = {"device_tracker.router": Obj(platform="synthetic_router", disabled_by=None, device_id="router-device"),
                   "device_tracker.nmap": Obj(platform="nmap_tracker", disabled_by=None, device_id="nmap-device"),
                   "device_tracker.phone": Obj(platform="mobile_app", disabled_by=None, device_id="phone-device")}
        states = {}

        def tracker(entity_id, value, at, source_type="router"):
            states[entity_id] = Obj(state=value, last_reported=Obj(timestamp=lambda: at), attributes={"source_type": source_type})

        def read(now=400, **fields):
            node = Node(UUID(self.node), "Laptop", router_tracker="device_tracker.router", network_max_age=300, **fields)
            return read_trackers(node, Obj(get=states.get, disabled=()), Obj(async_get=entries.get), now,
                                 ("device_tracker.nmap", "device_tracker.phone"))

        tracker("device_tracker.router", "home", 10)
        tracker("device_tracker.nmap", "home", 350)
        tracker("device_tracker.phone", "home", 380, "gps")
        observation, listed = read()
        self.assertEqual((observation.entity_id, observation.reachable), ("device_tracker.nmap", True),
                         "the router is stale: the scan decides before the position")
        self.assertEqual({item["entity_id"]: item["quality"] for item in listed},
                         {"device_tracker.router": "stale", "device_tracker.nmap": "observed", "device_tracker.phone": "observed"})
        self.assertEqual([item["entity_id"] for item in listed if item.get("decides")], ["device_tracker.nmap"])
        tracker("device_tracker.router", "not_home", 390)
        observation, _ = read()
        self.assertEqual((observation.entity_id, observation.reachable), ("device_tracker.router", False),
                         "a fresh absence from the router wins over an older presence from the scan")
        self.assertEqual(tracker_silence(listed := read()[1]), {"provider": "tracker", "quality": "away"},
                         "the tracker that decides says absent: without news because it says so, not for want of a source")
        self.assertEqual(silence(tracker_silence(listed)), {"cause": "away", "provider": "tracker"})
        tracker("device_tracker.router", "home", 10)
        tracker("device_tracker.nmap", "home", 10)
        tracker("device_tracker.phone", "Work", 390, "gps")
        observation, _ = read()
        self.assertEqual((observation.entity_id, observation.reachable), ("device_tracker.phone", False),
                         "the position decides last: a phone in another zone is away")
        tracker("device_tracker.phone", "home", 10, "gps")
        observation, listed = read()
        self.assertIsNone(observation, "every tracker stale: without news")
        self.assertEqual(tracker_silence(listed), {"provider": "tracker", "quality": "stale", "reported_at": 10})
        entries["device_tracker.nmap"].disabled_by = "user"
        tracker("device_tracker.nmap", "home", 395)
        observation, listed = read()
        self.assertIsNone(observation, "a disabled tracker is not read")
        self.assertEqual(next(item for item in listed if item["entity_id"] == "device_tracker.nmap")["quality"], "disabled")
        entries["device_tracker.nmap"].disabled_by = None
        observation, listed = read(state_entity="binary_sensor.laptop")
        self.assertEqual((observation, listed), (None, []), "a presence entity of its own keeps the trackers out")
        states["device_tracker.ble"] = Obj(state="home", last_reported=Obj(timestamp=lambda: 395), attributes={"source_type": "bluetooth_le"})
        entries["device_tracker.ble"] = Obj(platform="synthetic_ble", disabled_by=None, device_id="ble-device")
        node = Node(UUID(self.node), "Laptop", network_max_age=300)
        self.assertEqual(read_trackers(node, Obj(get=states.get), Obj(async_get=entries.get), 400, ("device_tracker.ble",)),
                         (None, []), "a Bluetooth tracker says nothing of the network")
        self.assertIsNone(tracker_silence([]))

    def test_an_equipment_its_router_no_longer_lists_is_away_and_a_source_that_stopped_leaves_it_without_news(self):
        # A router that names the clients it sees only: after a start, an absent one keeps a restored tracker.
        listener = {"domain": "device_tracker", "platform": "mqtt", "disabled_by": None, "device_id": "listener"}
        entries = {"device_tracker.box": Obj(platform="synthetic_box", disabled_by=None, device_id="box", config_entry_id="box"),
                   "device_tracker.mesh": Obj(platform="synthetic_mesh", disabled_by=None, device_id="mesh", config_entry_id="mesh"),
                   "device_tracker.position": Obj(platform="mobile_app", disabled_by=None, device_id="phone", config_entry_id="app"),
                   "device_tracker.heard": Obj(unique_id="hnc_listener_020000000001_client_020000000001", entity_id="device_tracker.heard", **listener)}
        states, listing = {}, {"box"}

        def tracker(entity_id, value, at=990.0, **attributes):
            states[entity_id] = Obj(state=value, last_reported=Obj(timestamp=lambda: at), attributes=attributes)

        def read(*trackers, started_at=0.0):
            node = Node(UUID(self.node), "TV box", network_max_age=300)
            registry = Obj(async_get=entries.get)
            source = Obj(get=states.get, disabled=(), lists_clients=lambda entry_id, _now, _age: entry_id in listing)
            with patch("custom_components.ha_network_center.sources.presence.listener_listens", return_value="listener" not in listing):
                observation, listed = read_trackers(node, source, registry, 1000.0, trackers)
            return observation, [item["quality"] for item in listed], silence(tracker_silence(listed, started_at))

        away = {"cause": "away", "provider": "tracker"}
        tracker("device_tracker.box", "unavailable", restored=True)
        self.assertEqual(read("device_tracker.box"), (None, ["unlisted"], away), "the router answers and lists the others")
        # The listener heard it leave long ago: it says the same.
        tracker("device_tracker.heard", "not_home", 100.0)
        self.assertEqual(read("device_tracker.box", "device_tracker.heard"), (None, ["unlisted", "stale"], away))
        self.assertEqual(read("device_tracker.heard"), (None, ["stale"], away), "a client the listener alone knows")
        # Its position proves nothing either way.
        tracker("device_tracker.position", "home", 100.0, source_type="gps")
        self.assertEqual(read("device_tracker.box", "device_tracker.position")[2], away)
        # A second router that stopped answering could still have it: nothing is known then.
        tracker("device_tracker.mesh", "unavailable")
        self.assertEqual(read("device_tracker.box", "device_tracker.mesh")[2]["cause"], "unavailable")
        self.assertEqual(read("device_tracker.mesh", "device_tracker.heard")[2]["cause"], "stale",
                         "what the listener heard does not speak for a router out of reach")
        # The box itself stopped answering, or the listener no longer listens.
        listing.clear()
        self.assertEqual(read("device_tracker.box"), (None, ["restored"], {"cause": "unavailable", "provider": "tracker"}))
        listing.add("listener")
        self.assertEqual(read("device_tracker.heard")[2]["cause"], "unavailable")
        listing.clear()
        # A report Home Assistant brought back at its start says nothing of when the equipment was last read.
        tracker("device_tracker.box", "home", 500.0, source_type="router")
        self.assertEqual(read("device_tracker.box")[2], {"cause": "stale", "provider": "tracker", "since": 500.0})
        self.assertEqual(read("device_tracker.box", started_at=600.0)[2], {"cause": "stale", "provider": "tracker"})
        self.assertEqual(read("device_tracker.box", started_at=None)[2], {"cause": "stale", "provider": "tracker"})
        self.assertEqual(silence({"provider": "tracker", "quality": "away", "seen_at": 400.0}), {**away, "seen_at": 400.0})

    def test_a_router_integration_lists_its_clients_when_one_of_them_was_just_read(self):
        def state(value="home", at=990.0, **attributes):
            return Obj(state=value, last_reported=Obj(timestamp=lambda: at), attributes=attributes)

        states = {"device_tracker.gone": state("unavailable", restored=True), "sensor.box": state("12", source_type="router")}
        hass = Obj(state=None, states=Obj(get=states.get), config=Obj(components=set()))
        rows = [Obj(entity_id=entity_id, domain=entity_id.split(".")[0]) for entity_id in
                ("sensor.box", "device_tracker.gone", "device_tracker.other")]
        with patch("custom_components.ha_network_center.sources.provider_settings.er") as registry:
            registry.async_entries_for_config_entry.return_value = rows
            source = SourceStates(hass, set())
            self.assertFalse(source.lists_clients("box", 1000.0, 300.0), "no client was read")
            for said, listed in ((state(source_type="gps"), False), (state(at=10.0, source_type="router"), False),
                                 (state("unavailable"), False), (state("not_home", source_type="router"), True)):
                states["device_tracker.other"] = said
                self.assertEqual(SourceStates(hass, set()).lists_clients("box", 1000.0, 300.0), listed)
            # One reading serves every client of the refresh.
            source = SourceStates(hass, set())
            registry.async_entries_for_config_entry.reset_mock()
            self.assertTrue(source.lists_clients("box", 1000.0, 300.0) and source.lists_clients("box", 1000.0, 300.0))
            self.assertEqual(registry.async_entries_for_config_entry.call_count, 1)
            source.lists_clients("box", 1005.0, 300.0)
            self.assertEqual(registry.async_entries_for_config_entry.call_count, 2)

    def test_two_trackers_of_one_kind_that_disagree_do_not_take_turns(self):
        # Two routers polled in turn, each listing its own clients only; two scans; two positions.
        platforms = {"router": "synthetic_router", "scan": "nmap_tracker", "gps": "mobile_app"}
        node = Node(UUID(self.node), "Tablet", network_max_age=300)

        def read(*trackers, now=1000):
            """Each tracker as (kind, state, time of its report), named by its place."""
            names = [f"device_tracker.t{n}" for n in range(len(trackers))]
            states = {name: Obj(state=value, last_reported=Obj(timestamp=lambda at=at: at),
                                attributes={"source_type": "gps" if kind == "gps" else "router"})
                      for name, (kind, value, at) in zip(names, trackers, strict=True)}
            entries = {name: Obj(platform=platforms[kind], disabled_by=None, device_id=name)
                       for name, (kind, _value, _at) in zip(names, trackers, strict=True)}
            observation, listed = read_trackers(node, Obj(get=states.get, disabled=()), Obj(async_get=entries.get), now, names)
            return observation.reachable, [n for n, item in enumerate(listed) if item.get("decides")]

        for kind in ("router", "scan"):
            with self.subTest(kind=kind):
                self.assertEqual(read((kind, "home", 970), (kind, "not_home", 995)), (True, [0]), "the other one spoke last")
                self.assertEqual(read((kind, "home", 996), (kind, "not_home", 995)), (True, [0]))
                self.assertEqual(read((kind, "not_home", 970), (kind, "not_home", 995)), (False, [1]), "neither sees it")
                self.assertEqual(read((kind, "home", 970), (kind, "home", 995)), (True, [1]), "the most recent of two that agree")
                self.assertEqual(read((kind, "home", 600), (kind, "not_home", 995)), (False, [1]), "a stale presence does not count")
        self.assertEqual(read(("router", "not_home", 970), ("scan", "home", 995)), (False, [0]), "the router still decides before a scan")
        self.assertEqual(read(("gps", "home", 970), ("gps", "not_home", 995)), (False, [1]), "the most recent position is the right one")

    def test_an_attached_tracker_another_record_declares_is_that_records(self):
        from custom_components.ha_network_center.runtime.source_reading import SourceReading
        mine, other = UUID(int=21), UUID(int=22)
        laptop = Node(mine, "Laptop")
        reader = SourceReading()
        reader.topology = Obj(nodes={mine: laptop, other: Node(other, "Phone", inventory_tracker="device_tracker.phone")})
        reader.address_monitor = Obj(nodes={str(mine): {"trackers": ["device_tracker.phone", "device_tracker.nmap"]}})
        self.assertEqual(reader.attached_trackers(laptop), ("device_tracker.nmap",))
        self.assertEqual(reader.attached_trackers(Node(mine, "Laptop", state_entity="binary_sensor.laptop")), (),
                         "a presence entity of its own: no attached tracker is read")

    def test_tracker_evidence_requires_external_fresh_router_source(self):
        node = Node(UUID(self.node), "Lab", device_id="device", inventory_tracker="device_tracker.lab")
        state = Obj(state="home", last_reported=Obj(timestamp=lambda: 100), attributes={"source_type": "router"})
        entry = Obj(platform="nmap_tracker", disabled_by=None, device_id="device")
        def read(now):
            return read_trackers(node, Obj(get=lambda _: state), Obj(async_get=lambda _: entry), now)[0]
        self.assertTrue(read(110).reachable)
        self.assertIsNone(read(500))
        state.state = "not_home"
        self.assertFalse(read(110).reachable)
        entry.platform = "ha_network_center"
        self.assertIsNone(read(110))
