"""Exercise network identity matching, registry discovery and stale evidence."""

from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase
from uuid import UUID

from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.model.topology import Topology
from custom_components.ha_network_center.sources.wifi import inventory, source_value, ssid, wifi_report
from homeassistant.core import State
from homeassistant.util.dt import utc_from_timestamp


def state(entity, value, **attrs):
    return State(entity, value, attrs, last_reported=utc_from_timestamp(100), last_changed=utc_from_timestamp(100))


class WifiTests(TestCase):
    def test_shared_network_and_conflicts(self):
        router = Node(UUID(int=1), "Router", node_type="router", broadcast_ssids="Guest\nHome")
        ap = Node(UUID(int=2), "AP", node_type="access_point", parent_id=router.node_id,
                  radio_bssids="02:00:00:00:00:02", ssid_entity="sensor.ap_ssid")
        client = Node(UUID(int=3), "Client", usual_ssid="Guest", ssid_entity="sensor.client_ssid",
                      bssid_entity="sensor.client_bssid", network_max_age=1000)
        states = {e:state(e,v) for e,v in [(ap.ssid_entity,"Home"),(client.ssid_entity,"Home"),
                                              (client.bssid_entity,ap.radio_bssids)]}
        def report(*nodes, now=500):
            return wifi_report(Topology(nodes),states,now)[client.node_id]
        result = report(router,ap,client)
        self.assertEqual(result["ssid_router"],str(router.node_id))
        self.assertEqual(result["radio_ap"],str(ap.node_id))
        self.assertEqual(result["wifi_issues"],["ssid_difference"])
        self.assertFalse(report(router,ap,client,now=102)["wifi_issues"])
        wired = replace(client, link="wired", parent_id=router.node_id)
        self.assertCountEqual(report(router,ap,wired)["wifi_issues"],["ssid_difference","ap_conflict","wired_wifi"])
        other = replace(router,node_id=UUID(int=4))
        self.assertNotIn("ssid_router",report(router,ap,other,client))
        # Identifiers published on change stay valid while their entity is available.
        held = report(router,ap,client,now=1200)
        self.assertEqual(held["radio_ap"],str(ap.node_id))
        self.assertEqual(held["observed_ssid"],"Home")
        self.assertEqual(held["wifi_diagnostics"]["bssid"], {
            "quality": "observed", "entity": client.bssid_entity, "value": ap.radio_bssids,
            "at": 100, "access_point": str(ap.node_id), "band": None,
        })
        # An unavailable entity says nothing: the device left the network or its integration.
        states[client.bssid_entity] = state(client.bssid_entity, "unavailable")
        states[client.ssid_entity] = state(client.ssid_entity, "unavailable")
        gone = report(router,ap,client,now=1200)
        self.assertEqual(gone["ssid_router"],str(router.node_id))
        self.assertEqual(gone["wifi_issues"], [])
        self.assertIsNone(gone["radio_ap"])
        self.assertEqual(gone["wifi_diagnostics"]["bssid"]["quality"], "unavailable")
        self.assertEqual(gone["wifi_diagnostics"]["ssid"]["quality"], "unavailable")
        # A router tracker keeps the ordinary age limit.
        tracker = state("device_tracker.client", "home", ssid="Home")
        self.assertEqual(source_value({"device_tracker.client": tracker}, "device_tracker.client", "ssid", 1200, 1000), None)
        self.assertEqual(source_value({"device_tracker.client": tracker}, "device_tracker.client", "ssid", 500, 1000), "Home")
        for invalid in [replace(client,broadcast_ssids="Home"),replace(client,usual_ssid="é"*17)]:
            with self.assertRaises(ValueError):
                Topology([invalid])

    def test_inventory_validates_observed_identifier_formats(self):
        fixtures = {"valid_ssid":"12345", "oversize_ssid":"é"*17, "ctrl_ssid":"bad\nname",
                    "bad_bssid":"not-a-radio", "zero_bssid":"00:00:00:00:00:00",
                    "valid_bssid":"02-AA-BB-00-00-01", "idle_bssid":"unavailable"}
        entries = {key:SimpleNamespace(entity_id="sensor."+key, domain="sensor", unique_id=key,
                   original_name=None, translation_key=None, platform="demo", disabled_by=None) for key in fixtures}
        states = {e.entity_id:state(e.entity_id,fixtures[k]) for k,e in entries.items()}
        rows=inventory(SimpleNamespace(entities=entries),states,[])
        self.assertEqual({r["entity"]:r["value"] for r in rows}, {"sensor.valid_ssid":"12345",
                         "sensor.valid_bssid":"02:aa:bb:00:00:01","sensor.idle_bssid":None})

    def test_wired_report_of_a_wireless_client_is_checked_unless_bridged(self):
        router = Node(UUID(int=2), "Router", node_type="router")
        client = Node(UUID(int=1), "Client", link="wifi", router_tracker="device_tracker.client",
                      tracker_router_id=router.node_id)
        states = {client.router_tracker: state(client.router_tracker, "home", connection="wired")}
        # Without a parent, a wireless declaration contradicted by the router is reported,
        # confirmed or not: the client is cabled or behind an access point outside the mesh.
        for confirmed in (False, True):
            result = wifi_report(Topology([router, replace(client, link_confirmed=confirmed)]), states, 101)[client.node_id]
            self.assertEqual(result["wifi_issues"], ["reported_wired"])
            self.assertEqual(result["reported_medium"], "wired")
        # Under an access point outside the mesh (no name reported by the router) it is expected.
        bridge = Node(UUID(int=3), "Bridge", node_type="access_point", parent_id=router.node_id)
        placed = replace(client, parent_id=bridge.node_id, link_confirmed=True)
        self.assertEqual(wifi_report(Topology([router, bridge, placed]), states, 101)[client.node_id]["wifi_issues"], [])
        # Under a mesh access point the router names, it is still a contradiction.
        mesh = replace(bridge, reported_ap_name="Upstairs")
        self.assertEqual(wifi_report(Topology([router, mesh, placed]), states, 101)[client.node_id]["wifi_issues"], ["reported_wired"])
        # A wireless report never raises it.
        wireless = {client.router_tracker: state(client.router_tracker, "home", connection="host")}
        self.assertEqual(wifi_report(Topology([router, client]), wireless, 101)[client.node_id]["wifi_issues"], [])

    def test_unmapped_or_unavailable_bssid_is_not_a_conflict(self):
        client = Node(UUID(int=1), "Client", link="wifi", bssid_entity="sensor.client_bssid")
        topology = Topology([client])
        for value, quality in (("02:00:00:00:00:01", "observed"), ("unavailable", "unavailable"),
                               ("invalid", "invalid_value")):
            report = wifi_report(topology, {client.bssid_entity: state(client.bssid_entity, value)}, 101)[client.node_id]
            self.assertEqual(report["wifi_issues"], [])
            self.assertIsNone(report["radio_ap"])
            self.assertEqual(report["wifi_diagnostics"]["bssid"]["quality"], quality)

    def test_inventory_with_disabled_and_tracker_attributes(self):
        def entry(domain,name,disabled=None):
            entity=domain+"."+name
            return SimpleNamespace(entity_id=entity,domain=domain,unique_id=name,original_name=None,
                                   translation_key=None,platform="test",disabled_by=disabled)
        tracker=entry("device_tracker","phone")
        sensor=entry("sensor","client_bssid","integration")
        unrelated=entry("sensor","temperature")
        client=Node(UUID(int=1),"Client",bssid_entity=sensor.entity_id)
        metrics = [entry("sensor", "guest_ssid_" + suffix, "integration")
                   for suffix in ("rate_rx", "rate_tx", "channel", "signal_strength")]
        disguised = entry("sensor", "wifi_ssid")
        disguised.unit_of_measurement = "Mbit/s"
        registry=SimpleNamespace(entities={i.entity_id:i for i in (tracker,sensor,unrelated,disguised,*metrics)})
        states={tracker.entity_id:state(tracker.entity_id,"home",ssid="Home",bssid="02:00:00:00:00:02")}
        # What a Wi-Fi listener publishes of a client is read as such, and is no sensor to choose.
        heard=entry("device_tracker","hnc_listener_02005e00aa01_client_02005e100001")
        heard.platform="mqtt"
        registry.entities[heard.entity_id]=heard
        states[heard.entity_id]=state(heard.entity_id,"home",ssid="Home",bssid="02:00:00:00:00:02")
        rows=inventory(registry,states,[client])
        self.assertEqual(len(rows),3)
        self.assertEqual(rows[-1]["disabled"],"integration")
        self.assertEqual(rows[-1]["mapped"],["Client"])
        self.assertIsNone(rows[-1]["value"])
        self.assertEqual(source_value(states,tracker.entity_id,"ssid",101,60),"Home")
        states[tracker.entity_id]=state(tracker.entity_id,"not_home",ssid="Home")
        self.assertIsNone(source_value(states,tracker.entity_id,"ssid",101,60))
        for invalid in [None, "", "disconnected", "x"*33]:
            self.assertIsNone(ssid(invalid))
