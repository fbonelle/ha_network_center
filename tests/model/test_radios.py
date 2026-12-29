"""Declared radios of an access point: validation, the older lists, YAML, and what they say of the clients."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import probatio as vol
import yaml

from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.model.declared_radios import ssid
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.model.refresh_readings import RefreshReadings
from custom_components.ha_network_center.model.equipment_edits import edited_record
from custom_components.ha_network_center.inventory.equipment_merge import _merged_fields
from custom_components.ha_network_center.model.radios import (
    legacy_strings,
    names_of,
    radio_payload,
    radios_of,
    validated_radios,
)
from custom_components.ha_network_center.model.document import NODE, configuration, export_yaml, parse_import_yaml, prepare_import
from custom_components.ha_network_center.sources.wifi_networks import (
    completed_radios,
    deduced_access_point,
    deduced_band,
    link_facts,
    link_radio_place,
    network_issues,
    radio_findings,
)

ROUTER, UPSTAIRS, CELLAR, HALL, CLIENT, PUMP = (str(UUID(int=n)) for n in range(1, 7))
UP_24, UP_5, UP_6 = "5e:e9:31:7a:40:05", "5e:e9:31:7a:40:06", "5e:e9:31:7a:40:07"


def records(**changes):
    """A synthetic house: a router, three access points and two clients on the router's network."""
    base = {
        ROUTER: {"name": "Router", "node_type": "router", "is_root": True,
                 "wifi_radios": [{"band_ghz": 5, "networks": [{"ssid": "home"}]}]},
        UPSTAIRS: {"name": "Upstairs", "node_type": "access_point", "parent_id": ROUTER, "link": "wired",
                   "mac_addresses": ["5c:e9:31:7a:40:04"], "mesh_role": "agent", "backhaul": "wired", "wifi_radios": [
                       {"band_ghz": 2.4, "standard": "wifi6", "max_rate_mbps": 574,
                        "networks": [{"ssid": "home_2g", "bssid": UP_24, "purpose": "iot"}]},
                       {"band_ghz": 5, "standard": "wifi6", "max_rate_mbps": 2402, "channel_width_mhz": 160,
                        "networks": [{"ssid": "home", "bssid": UP_5}, {"ssid": "guests"}]},
                       {"band_ghz": 6, "standard": "wifi6e", "networks": [{"ssid": "home", "bssid": UP_6}]}]},
        CELLAR: {"name": "Cellar", "node_type": "access_point", "parent_id": ROUTER, "link": "wired",
                 "mac_addresses": ["d8:32:14:f9:6d:41"],
                 "wifi_radios": [{"band_ghz": 2.4, "networks": [{"ssid": "cellar"}]}]},
        HALL: {"name": "Hall", "node_type": "access_point", "parent_id": ROUTER, "link": "wired",
               "broadcast_ssids": "home\nhome_2g", "radio_bssids": "5e:e9:31:7a:50:16@5"},
        CLIENT: {"name": "Tablet", "link": "wifi", "assigned_router_id": ROUTER},
        PUMP: {"name": "Heat pump", "link": "wifi", "assigned_router_id": ROUTER},
    }
    for key, change in changes.items():
        base[globals()[key]] = {**base[globals()[key]], **change}
    return [NODE({"node_id": key, **{field: item for field, item in value.items() if item is not None}})
            for key, value in base.items()]


def house(**changes):
    return parse_nodes(records(**changes))


class ValidationTests(TestCase):
    def test_radios_are_normalised_and_bounded(self):
        radios = validated_radios([{"band_ghz": 5.0, "standard": "wifi7", "max_rate_mbps": 5760, "channel_width_mhz": 160,
                                    "networks": [{"ssid": "home", "bssid": "5E-E9-31-7A-40-06", "purpose": "main"}]},
                                   {"networks": [{"ssid": "home"}, {"bssid": UP_24}]}])
        self.assertEqual(radios[0]["band_ghz"], 5)
        self.assertIs(type(radios[0]["band_ghz"]), int, "a whole band is written without a decimal part")
        self.assertEqual(radios[0]["networks"][0]["bssid"], UP_5)
        self.assertEqual(radios[1], {"networks": [{"ssid": "home"}, {"bssid": UP_24}]})
        self.assertEqual(validated_radios([{"band_ghz": 6, "standard": "wifi7", "channel_width_mhz": 320}])[0]["networks"], [])

    def test_what_does_not_exist_is_refused(self):
        refused = {
            "a standard on a band it does not have": [{"band_ghz": 2.4, "standard": "wifi5"}],
            "6 GHz below Wi-Fi 6E": [{"band_ghz": 6, "standard": "wifi6"}],
            "Wi-Fi 6E outside 6 GHz": [{"band_ghz": 5, "standard": "wifi6e"}],
            "an unknown band": [{"band_ghz": 3}],
            "a channel wider than the band": [{"band_ghz": 2.4, "channel_width_mhz": 80}],
            "320 MHz below Wi-Fi 7": [{"band_ghz": 6, "standard": "wifi6e", "channel_width_mhz": 320}],
            "a capacity without a band": [{"max_rate_mbps": 100, "networks": [{"ssid": "home"}]}],
            "a zero capacity": [{"band_ghz": 5, "max_rate_mbps": 0}],
            "two radios without a band": [{"networks": [{"ssid": "a"}]}, {"networks": [{"ssid": "b"}]}],
            "a BSSID declared twice": [{"band_ghz": 5, "networks": [{"ssid": "a", "bssid": UP_5}]},
                                       {"band_ghz": 6, "networks": [{"ssid": "a", "bssid": UP_5}]}],
            "a name twice on one radio": [{"band_ghz": 5, "networks": [{"ssid": "a"}, {"ssid": "a"}]}],
            "a group address": [{"band_ghz": 5, "networks": [{"bssid": "01:00:5e:00:00:01"}]}],
            "a name over 32 octets": [{"band_ghz": 5, "networks": [{"ssid": "é" * 17}]}],
            "a network with nothing": [{"band_ghz": 5, "networks": [{}]}],
            "a purpose without a name": [{"band_ghz": 5, "networks": [{"bssid": UP_5, "purpose": "iot"}]}],
            "an unknown field": [{"band_ghz": 5, "channel": 36}],
            "nine radios": [{"band_ghz": 5}] * 9,
            "seventeen networks": [{"band_ghz": 5, "networks": [{"ssid": f"n{i}"} for i in range(17)]}],
            "something that is not a list": {"band_ghz": 5},
        }
        for reason, value in refused.items():
            with self.assertRaises(vol.Invalid, msg=reason):
                validated_radios(value)

    def test_a_record_describes_its_radios_once_and_only_a_radio_equipment_has_some(self):
        with self.assertRaises(vol.Invalid):
            NODE({"node_id": UPSTAIRS, "name": "Upstairs", "wifi_radios": [], "broadcast_ssids": "home"})
        for field in ({"wifi_radios": [{"band_ghz": 5, "networks": [{"ssid": "home"}]}]}, {"mesh_role": "agent"},
                      {"backhaul": "wireless"}):
            with self.assertRaises(ValueError, msg=str(field)):
                house(CLIENT=field)
        with self.assertRaises(ValueError, msg="a BSSID belongs to one equipment"):
            house(CELLAR={"wifi_radios": [{"band_ghz": 5, "networks": [{"ssid": "cellar", "bssid": UP_5}]}]})


class OlderListsTests(TestCase):
    def test_the_older_lists_read_as_radios_and_back(self):
        record = {"radio_bssids": "02:00:00:00:00:02@5 02:00:00:00:00:03@2.4 02:00:00:00:00:04",
                  "broadcast_ssids": "home\nguests\nhome"}
        radios = radios_of(record)
        self.assertEqual(radios, [
            {"band_ghz": 2.4, "networks": [{"bssid": "02:00:00:00:00:03"}]},
            {"band_ghz": 5, "networks": [{"bssid": "02:00:00:00:00:02"}]},
            {"networks": [{"bssid": "02:00:00:00:00:04"}, {"ssid": "home"}, {"ssid": "guests"}]}])
        self.assertEqual(validated_radios(radios), radios)
        self.assertEqual(legacy_strings(radios), ("02:00:00:00:00:03@2.4 02:00:00:00:00:02@5 02:00:00:00:00:04", "home\nguests"))
        self.assertEqual(radios_of({}), [])

    def test_a_merge_treats_the_radios_as_one_declaration(self):
        described = {"name": "a", "wifi_radios": [{"band_ghz": 5, "networks": [{"ssid": "home"}]}]}
        older = {"name": "b", "radio_bssids": "02:00:00:00:00:02@5", "broadcast_ssids": "home"}
        # A record without radios takes the other record's, in the described form.
        merged, conflicts = _merged_fields({"name": "a"}, older, {})
        self.assertEqual(conflicts, {})
        self.assertEqual(merged["wifi_radios"], radios_of(older))
        self.assertNotIn("radio_bssids", merged)
        # Two different declarations are one choice, whatever form holds each.
        merged, conflicts = _merged_fields(described, older, {})
        self.assertEqual(conflicts, {"wifi_radios": [described["wifi_radios"], radios_of(older)]})
        self.assertEqual(merged["wifi_radios"], described["wifi_radios"])
        merged, _ = _merged_fields(described, older, {"wifi_radios": "secondary"})
        self.assertEqual(merged["wifi_radios"], radios_of(older))
        merged, _ = _merged_fields(older, described, {"wifi_radios": "secondary"})
        self.assertEqual(merged["wifi_radios"], described["wifi_radios"])
        self.assertNotIn("broadcast_ssids", merged)
        # The same declaration on both sides asks nothing.
        self.assertEqual(_merged_fields(described, dict(described, name="b"), {})[1], {})

    def test_the_topology_reads_both_forms_the_same_way(self):
        topology = house()
        hall = topology.nodes[UUID(HALL)]
        self.assertEqual((hall.broadcast_ssids, hall.radio_bssids), ("home\nhome_2g", "5e:e9:31:7a:50:16@5"))
        self.assertEqual(names_of(hall.wifi_radios), {"home", "home_2g"})
        upstairs = topology.nodes[UUID(UPSTAIRS)]
        self.assertEqual(upstairs.broadcast_ssids.splitlines(), ["home_2g", "home", "guests"])
        self.assertEqual(topology.declared_radios.radios[UP_6], UPSTAIRS)
        self.assertEqual(topology.declared_radios.bands[UP_24], 2.4)
        self.assertEqual(radio_payload(upstairs.wifi_radios)[1], {
            "band_ghz": 5, "standard": "wifi6", "max_rate_mbps": 2402, "channel_width_mhz": 160,
            "networks": [{"ssid": "home", "bssid": UP_5}, {"ssid": "guests"}]})


class YamlTests(TestCase):
    def graph(self, text):
        return prepare_import(configuration({}), parse_import_yaml(text), "replace")[0]

    def test_radios_are_written_with_their_networks_and_older_documents_are_still_read(self):
        older = self.graph("""schema_version: 1
nodes:
  router: {name: Router, role: router, root: true}
  hall:
    name: Hall
    role: access_point
    uplink: {parent: router, type: ethernet}
    wifi:
      broadcast_ssids: [home, "2024"]
      radios: [{bssid: "02:00:00:00:00:10", band_ghz: 5}]
""")
        hall = next(node for node in older["nodes"] if node["name"] == "Hall")
        self.assertEqual((hall["radio_bssids"], hall["broadcast_ssids"]), ("02:00:00:00:00:10@5", "home\n2024"))
        exported = yaml.safe_load(export_yaml(older))["nodes"]["hall"]["wifi"]
        self.assertEqual(exported, {"radios": [{"band_ghz": 5, "networks": [{"bssid": "02:00:00:00:00:10"}]},
                                               {"networks": [{"ssid": "home"}, {"ssid": "2024"}]}]},
                         "the export only writes the radios with their networks")
        again = self.graph(export_yaml(older))
        hall = next(node for node in again["nodes"] if node["name"] == "Hall")
        self.assertNotIn("broadcast_ssids", hall)
        self.assertEqual(legacy_strings(hall["wifi_radios"]), ("02:00:00:00:00:10@5", "home\n2024"))
        self.assertEqual(export_yaml(again), export_yaml(older), "the new form reads back to the same document")

    def test_an_older_declaration_the_new_form_cannot_hold_is_exported_as_it_was(self):
        crowded = " ".join(f"02:00:00:00:01:{index:02x}@5" for index in range(17))
        names = "\n".join(f"net{index}" for index in range(17))
        for fields in ({"radio_bssids": crowded}, {"broadcast_ssids": names}, {"radio_bssids": crowded, "broadcast_ssids": "home"}):
            with self.subTest(fields=sorted(fields)):
                older = {"nodes": [{"node_id": str(UUID(int=1)), "name": "Hall", "node_type": "access_point", "is_root": True, **fields}]}
                with self.assertRaises(vol.Invalid):
                    validated_radios(radios_of(older["nodes"][0]))
                again = self.graph(export_yaml(older))
                self.assertEqual({key: again["nodes"][0].get(key) for key in ("radio_bssids", "broadcast_ssids", "wifi_radios")},
                                 {"radio_bssids": fields.get("radio_bssids"), "broadcast_ssids": fields.get("broadcast_ssids"), "wifi_radios": None},
                                 "what a described radio refuses is written the older way, which a document still reads")
                self.assertEqual(export_yaml(again), export_yaml(older))

    def test_a_described_radio_round_trips_with_its_role(self):
        document = """schema_version: 1
nodes:
  router: {name: Router, role: router, root: true}
  upstairs:
    name: Upstairs
    role: access_point
    uplink: {parent: router, type: ethernet}
    wifi:
      mesh_role: agent
      backhaul: wired
      radios:
        - band_ghz: 2.4
          standard: wifi6
          max_rate_mbps: 574
          networks: [{ssid: home_2g, bssid: "5e:e9:31:7a:40:05", purpose: iot}]
        - band_ghz: 6
          standard: wifi6e
          channel_width_mhz: 160
          networks: [{ssid: home}]
"""
        graph = self.graph(document)
        upstairs = next(node for node in graph["nodes"] if node["name"] == "Upstairs")
        self.assertEqual((upstairs["mesh_role"], upstairs["backhaul"], len(upstairs["wifi_radios"])), ("agent", "wired", 2))
        self.assertEqual(yaml.safe_load(export_yaml(graph))["nodes"]["upstairs"]["wifi"],
                         yaml.safe_load(document)["nodes"]["upstairs"]["wifi"])

    def test_radios_given_both_ways_or_wrongly_are_refused_with_their_path(self):
        base = "schema_version: 1\nnodes:\n  ap:\n    name: AP\n    role: access_point\n    wifi:\n"
        for body, path in (("      radios: [{band_ghz: 5, networks: [{ssid: a}]}]\n      broadcast_ssids: [a]\n", "wifi.broadcast_ssids"),
                           ("      radios: [{band_ghz: 2.4, standard: wifi5}]\n", "wifi.radios"),
                           ("      radios: [{band_ghz: 5, networks: [{ssid: a}]}, {bssid: \"02:00:00:00:00:10\"}]\n", "wifi.radios"),
                           ("      mesh_role: leader\n", "wifi.mesh_role")):
            with self.assertRaisesRegex(ValueError, path, msg=body):
                self.graph(base + body)

    def test_a_value_equal_to_the_default_is_not_exported(self):
        saved_by_a_form = {"node_id": ROUTER, "name": "Switch", "node_type": "switch", "is_root": False, "link": "wired",
                           "link_confirmed": False, "speed_mbps": 10000, "unmanaged": True, "strict": False, "sleepy": False,
                           "absence_notify_recovery": False, "access_point_unknown": False, "checkin_tolerance": 0,
                           "importance": "normal", "absence_alert_minutes": 0}
        exported = yaml.safe_load(export_yaml({"schema_version": 1, "nodes": [NODE(saved_by_a_form)], "observer_node_id": None}))
        self.assertEqual(exported["nodes"]["switch"], {
            "id": ROUTER, "name": "Switch", "role": "switch", "uplink": {"type": "ethernet", "speed_mbps": 10000},
            "network": {"unmanaged": True}, "supervision": {"absence_alert_minutes": 0}},
            "a zero delay is a choice of its own and stays; the other values mean what their absence means")
        self.assertEqual(edited_record({"name": "Switch"}, {"unmanaged": True}), {"name": "Switch", "unmanaged": True})
        self.assertEqual(edited_record({"name": "Switch", "unmanaged": True}, {"unmanaged": False}), {"name": "Switch"})


class RicochetTests(TestCase):
    """From an access point to its clients, and from the clients to an access point."""

    def test_a_name_one_access_point_broadcasts_gives_the_access_point(self):
        topology = house()
        tablet = topology.nodes[UUID(CLIENT)]
        self.assertEqual(deduced_access_point(topology, tablet, ROUTER, {"observed_ssid": "cellar"}), CELLAR)
        self.assertIsNone(deduced_access_point(topology, tablet, ROUTER, {"observed_ssid": "home"}), "several radios broadcast it")
        self.assertIsNone(deduced_access_point(topology, tablet, ROUTER, {}), "an unknown name says nothing")
        undeclared = house(HALL={"broadcast_ssids": "", "radio_bssids": ""})
        self.assertIsNone(deduced_access_point(undeclared, tablet, ROUTER, {"observed_ssid": "cellar"}),
                          "an access point that declares nothing could broadcast it")

    def test_a_name_on_a_single_band_gives_the_band(self):
        topology = house()
        self.assertEqual(deduced_band(topology, "home_2g", UPSTAIRS, ROUTER), 2.4)
        self.assertIsNone(deduced_band(topology, "home", UPSTAIRS, ROUTER), "the name is on two bands")
        self.assertIsNone(deduced_band(topology, "home_2g", HALL, ROUTER), "its band is not declared there")
        self.assertIsNone(deduced_band(topology, "home_2g", None, ROUTER), "one access point leaves the band unknown")
        self.assertEqual(deduced_band(topology, "cellar", None, ROUTER), 2.4, "every access point of the tree declares its names")
        self.assertIsNone(deduced_band(topology, None, UPSTAIRS, ROUTER))
        self.assertIsNone(deduced_band(house(HALL={"broadcast_ssids": "", "radio_bssids": ""}), "cellar", None, ROUTER))

    def test_the_radio_gives_the_standard_and_the_declared_capacity(self):
        topology = house()
        self.assertEqual(link_facts(topology, UPSTAIRS, UP_5, None), ("wifi6", 2402))
        self.assertEqual(link_facts(topology, UPSTAIRS, None, 6), ("wifi6e", None))
        self.assertEqual(link_facts(topology, UPSTAIRS, None, None), (None, None))
        self.assertEqual(link_facts(topology, None, UP_5, 5), (None, None))
        self.assertEqual(link_facts(topology, CELLAR, None, 5), (None, None), "no radio of that band")

    def test_two_radios_of_one_band_give_what_they_declare_alike(self):
        low, high = "5e:e9:31:7a:60:01", "5e:e9:31:7a:60:02"

        def router(**second):
            # A router with a low and a high 5 GHz radio, as tri-band routers have.
            return house(ROUTER={"wifi_radios": [
                {"band_ghz": 5, "standard": "wifi7", "max_rate_mbps": 5764, "networks": [{"ssid": "home", "bssid": low}]},
                {"band_ghz": 5, **second, "networks": [{"ssid": "home", "bssid": high}]}]})

        alike = router(standard="wifi7", max_rate_mbps=5764)
        self.assertEqual(link_facts(alike, ROUTER, None, 5), ("wifi7", 5764), "whichever radio serves the client")
        differ = router(standard="wifi7", max_rate_mbps=2882)
        self.assertEqual(link_facts(differ, ROUTER, None, 5), ("wifi7", None), "a capacity they declare differently is not known")
        self.assertEqual(link_facts(differ, ROUTER, high, 5), ("wifi7", 2882), "the BSSID tells the radio")
        self.assertEqual((link_radio_place(differ, ROUTER, low), link_radio_place(differ, ROUTER, high)), (1, 2),
                         "two radios of one band are told apart by their place")
        self.assertIsNone(link_radio_place(differ, ROUTER, None), "without a BSSID the radio is not known")
        self.assertIsNone(link_radio_place(differ, ROUTER, UP_5), "a BSSID of another equipment names no radio here")
        self.assertIsNone(link_radio_place(differ, None, high))
        self.assertIsNone(link_radio_place(house(), UPSTAIRS, UP_5), "the only radio of its band is named by its band alone")
        self.assertEqual(link_facts(router(), ROUTER, None, 5), (None, None), "a radio that declares neither leaves both unknown")

    def test_a_name_of_thirty_two_bytes_is_a_name(self):
        self.assertEqual((ssid("é" * 16), ssid("a" * 32)), ("é" * 16, "a" * 32))
        self.assertEqual((ssid("é" * 16 + "a"), ssid("a" * 33), ssid("  "), ssid(None)), (None, None, None, None))

    def test_what_the_access_point_does_not_declare_is_reported(self):
        topology = house()
        self.assertEqual(network_issues(topology, UPSTAIRS, "cellar", None), ["network_undeclared"])
        self.assertEqual(network_issues(topology, UPSTAIRS, "home_2g", 5), ["band_undeclared"])
        self.assertEqual(network_issues(topology, UPSTAIRS, "home", 6), [])
        self.assertEqual(network_issues(topology, HALL, "home", 6), [], "a band that is not declared contradicts nothing")
        self.assertEqual(network_issues(house(ROUTER={"wifi_radios": None}), ROUTER, "home", 5), [],
                         "an equipment that declares nothing is not asked")
        self.assertEqual(network_issues(topology, None, "home", 5), [])

    def test_a_reported_bssid_completes_one_radio_or_is_only_proposed(self):
        topology = house()
        guests = {"node_id": CLIENT, "ssid": "guests", "bssid": "62:e9:31:7a:40:06", "band": 5, "entity": "sensor.tablet_bssid"}
        fills, proposals = radio_findings(topology, [guests, {**guests, "node_id": PUMP}])
        self.assertEqual((fills, proposals), ([{"node_id": UPSTAIRS, "ssid": "guests", "bssid": "62:e9:31:7a:40:06",
                                               "client_id": CLIENT, "entity": "sensor.tablet_bssid", "band_ghz": 5}], []),
                         "one access point owns the address and declares the name on that band without a BSSID")
        new_name = {"node_id": CLIENT, "ssid": "workshop", "bssid": "66:e9:31:7a:40:06", "band": 5}
        fills, proposals = radio_findings(topology, [new_name])
        self.assertEqual((fills, [(p["node_id"], p["ssid"], p["ambiguous"]) for p in proposals]),
                         ([], [(UPSTAIRS, "workshop", False)]), "a new name is proposed, never written")
        known = {"node_id": CLIENT, "ssid": "home", "bssid": UP_5, "band": 5}
        far = {"node_id": CLIENT, "ssid": "home", "bssid": "5e:e9:31:7a:99:06", "band": 5}
        self.assertEqual(radio_findings(topology, [known, far, {"node_id": CLIENT, "ssid": "home"}]), ([], []))
        self.assertEqual(radio_findings(topology, [{**guests, "bssid": f"62:e9:31:7a:40:{last}"} for last in ("16", "a4", "f6")]), ([], []),
                         "the whole last octet tells the distance, not its last digit")
        named = radio_findings(topology, [{**far, "access_point": HALL}])
        self.assertEqual([(f["node_id"], f["bssid"]) for f in named[0]], [(HALL, "5e:e9:31:7a:99:06")],
                         "the access point a router names owns the address")
        twins = house(CELLAR={"mac_addresses": ["5c:e9:31:7a:40:0a"]})
        fills, proposals = radio_findings(twins, [guests])
        self.assertEqual((fills, sorted((p["node_id"], p["ambiguous"]) for p in proposals)),
                         ([], [(UPSTAIRS, True), (CELLAR, True)]), "two access points could own it: nothing is written")

    def test_a_learned_bssid_goes_to_the_radio_of_its_band(self):
        upstairs = next(r for r in records() if r["node_id"] == UPSTAIRS)
        radios = completed_radios(upstairs, "guests", "62:e9:31:7a:40:06", 5)
        self.assertEqual(radios[1]["networks"][1], {"ssid": "guests", "bssid": "62:e9:31:7a:40:06"})
        self.assertIsNone(completed_radios(upstairs, "guests", UP_5, 5), "the BSSID is already declared")
        self.assertIsNone(completed_radios(upstairs, "guests", "62:e9:31:7a:40:06", 6), "the name is not on that band")
        self.assertIsNotNone(completed_radios(upstairs, "guests", "62:e9:31:7a:40:06", None), "one radio waits for it")
        hall = next(r for r in records() if r["node_id"] == HALL)
        learned = completed_radios(hall, "home", "62:e9:31:7a:50:16", 5)
        self.assertEqual(learned[0], {"band_ghz": 5, "networks": [{"bssid": "5e:e9:31:7a:50:16"},
                                                                 {"ssid": "home", "bssid": "62:e9:31:7a:50:16"}]})
        self.assertIn({"ssid": "home"}, learned[1]["networks"], "the name stays without a band for its other bands")
        self.assertEqual(validated_radios(learned), learned)
        new_band = completed_radios(hall, "home_2g", "62:e9:31:7a:50:15", 2.4)
        self.assertEqual([radio.get("band_ghz") for radio in new_band], [5, 2.4, None])
        without_band = completed_radios(hall, "home", "62:e9:31:7a:50:16", None)
        self.assertIn({"ssid": "home", "bssid": "62:e9:31:7a:50:16"}, without_band[1]["networks"])


class RefreshTests(TestCase):
    """One supervision refresh applies the deductions to the readings."""

    def refresh(self, topology, wifi, runtime=None, **values):
        empty = {"observed_ssid": None, "observed_bssid": None, "radio_ap": None, "reported_medium": None,
                 "wifi_issues": [], "wifi_evidence": {}}
        readings = RefreshReadings(**{
            "network_routers": {UUID(CLIENT): ROUTER, UUID(PUMP): ROUTER}, "estimated_wifi": {}, "sources": None,
            "wifi": {node_id: {**empty, **wifi.get(str(node_id), {})} for node_id in topology.nodes}, **values})
        trees = {}
        runtime = runtime or SimpleNamespace(topology=topology, hass=MagicMock(), _candidate_memo={}, _deductions=(None, {}),
                                             _tree_radios=lambda _: trees)
        Runtime._deduce_from_networks(runtime, readings)
        return readings

    def test_a_client_of_two_radios_of_one_band_takes_what_they_share_or_the_radio_a_listener_hears(self):
        low, high = "5e:e9:31:7a:60:01", "5e:e9:31:7a:60:02"

        def router(rate):
            return house(ROUTER={"wifi_radios": [
                {"band_ghz": 5, "standard": "wifi7", "max_rate_mbps": 5764, "networks": [{"ssid": "home", "bssid": low}]},
                {"band_ghz": 5, "standard": "wifi7", "max_rate_mbps": rate, "networks": [{"ssid": "home", "bssid": high}]}]})

        placed = {"observed_wifi": {UUID(CLIENT): ROUTER}, "wifi_bands": {UUID(CLIENT): (5, "tracker")}}
        alike = self.refresh(router(5764), {}, **placed)
        self.assertEqual(alike.wifi_links[UUID(CLIENT)], {"wifi_standard": "wifi7", "wifi_rate_mbps": 5764},
                         "no listener is needed while both radios declare the same")
        differ = self.refresh(router(2882), {}, **placed)
        self.assertEqual(differ.wifi_links[UUID(CLIENT)], {"wifi_standard": "wifi7"}, "the capacity is not known without a BSSID")
        heard = self.refresh(router(2882), {}, heard_bssids={UUID(CLIENT): high}, **placed)
        self.assertEqual(heard.wifi_links[UUID(CLIENT)], {"wifi_standard": "wifi7", "wifi_rate_mbps": 2882, "wifi_radio_index": 2},
                         "the BSSID a listener hears the client with tells the radio, and its place among those of its band")
        elsewhere = self.refresh(router(2882), {}, heard_bssids={UUID(CLIENT): UP_5}, **placed)
        self.assertEqual(elsewhere.wifi_links[UUID(CLIENT)], {"wifi_standard": "wifi7"},
                         "a BSSID of another access point says nothing of this one")
        own = self.refresh(router(2882), {CLIENT: {"observed_bssid": low}}, heard_bssids={UUID(CLIENT): high}, **placed)
        self.assertEqual(own.wifi_links[UUID(CLIENT)]["wifi_rate_mbps"], 5764, "the client's own BSSID wins over a heard one")
        self.assertEqual(own.wifi_links[UUID(CLIENT)]["wifi_radio_index"], 1, "and names the first radio of the band")

    def test_clients_take_their_access_point_band_and_link_from_the_declared_radios(self):
        topology = house()
        readings = self.refresh(topology, {
            CLIENT: {"observed_ssid": "cellar"},
            PUMP: {"observed_ssid": "home_2g", "observed_bssid": UP_24, "radio_ap": UPSTAIRS}},
            observed_wifi={UUID(PUMP): UPSTAIRS})
        self.assertEqual(readings.estimated_wifi, {UUID(CLIENT): CELLAR})
        self.assertEqual(readings.deduced_wifi, {UUID(CLIENT)})
        self.assertEqual(readings.wifi_bands, {UUID(CLIENT): (2.4, "ssid"), UUID(PUMP): (2.4, "ssid")})
        self.assertEqual(readings.wifi_links, {UUID(PUMP): {"wifi_standard": "wifi6", "wifi_rate_mbps": 574}})
        self.assertEqual((readings.radio_fills, readings.radio_proposals), ([], []))

    def test_the_answers_of_the_declared_radios_are_kept_for_one_topology_only(self):
        """A second refresh answers the same from what the first one kept, and another topology starts over."""
        topology = house()
        runtime = SimpleNamespace(topology=topology, hass=MagicMock(), _candidate_memo={}, _deductions=(None, {}),
                                  _tree_radios=lambda _: {})
        wifi = {CLIENT: {"observed_ssid": "cellar"},
                PUMP: {"observed_ssid": "home_2g", "observed_bssid": UP_24, "radio_ap": UPSTAIRS}}
        first = self.refresh(topology, wifi, runtime, observed_wifi={UUID(PUMP): UPSTAIRS})
        kept = dict(runtime._deductions[1])
        self.assertTrue(kept)
        second = self.refresh(topology, wifi, runtime, observed_wifi={UUID(PUMP): UPSTAIRS})
        self.assertEqual(runtime._deductions[1], kept)
        self.assertEqual((second.estimated_wifi, second.wifi_bands, second.wifi_links),
                         (first.estimated_wifi, first.wifi_bands, first.wifi_links))
        # Each client holds its own copy of what its radio declares.
        self.assertIsNot(second.wifi_links[UUID(PUMP)], first.wifi_links[UUID(PUMP)])
        other = house()
        runtime.topology = other
        self.refresh(other, {}, runtime)
        self.assertIs(runtime._deductions[0], other)
        self.assertEqual(runtime._deductions[1], {})

    def test_a_measured_band_is_kept_and_a_contradiction_is_reported(self):
        topology = house(CLIENT={"parent_id": UPSTAIRS, "assigned_router_id": None})
        readings = self.refresh(topology, {CLIENT: {"observed_ssid": "home_2g"}},
                                wifi_bands={UUID(CLIENT): (5, "tracker")})
        self.assertEqual(readings.wifi_bands[UUID(CLIENT)], (5, "tracker"))
        self.assertEqual(readings.wifi[UUID(CLIENT)]["wifi_issues"], ["band_undeclared"])
        self.assertEqual(readings.wifi_links, {UUID(CLIENT): {"wifi_standard": "wifi6", "wifi_rate_mbps": 2402}})

    def test_a_reported_bssid_reaches_the_findings_with_its_entity(self):
        topology = house()
        readings = self.refresh(topology, {CLIENT: {
            "observed_ssid": "guests", "observed_bssid": "62:e9:31:7a:40:06",
            "wifi_evidence": {"bssid": {"entity": "sensor.tablet_bssid"}}}}, wifi_bands={UUID(CLIENT): (5, "tracker")})
        self.assertEqual([(f["node_id"], f["entity"]) for f in readings.radio_fills], [(UPSTAIRS, "sensor.tablet_bssid")])


class CommandTests(TestCase):
    """The panel declares the radios of an equipment and removes ignored records in one validated write."""

    def setup(self, nodes=None, observer=None):
        from homeassistant.config_entries import ConfigEntryState

        runtime = SimpleNamespace(update_topology=MagicMock(), observer_id=None, publish_fields=MagicMock(),
                                  address_findings={"address_gaps": [], "stale_ignored": [{"node_id": PUMP, "name": "Heat pump"}]})
        self.entry = SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=runtime, entry_id="entry",
                                     data={"nodes": nodes or records(), "observer_node_id": observer}, options={})
        self.hass = MagicMock()
        self.hass.config_entries.async_entries.return_value = [self.entry]
        self.hass.config_entries.async_update_entry.side_effect = lambda entry, **values: vars(entry).update(values)
        target = MagicMock()
        target.user.is_admin = True
        return target

    def stored(self, key):
        return next(node for node in self.entry.data["nodes"] if node["node_id"] == key)

    def test_radios_are_declared_once_validated_and_replace_the_older_lists(self):
        from custom_components.ha_network_center.panel import declaration_commands as commands

        target = self.setup()
        previous = radios_of(self.stored(HALL))
        radios = [{"band_ghz": 5, "standard": "wifi6", "networks": [{"ssid": "home", "bssid": "5E:E9:31:7A:50:16"}]},
                  {"band_ghz": 2.4, "networks": [{"ssid": "home_2g"}]}]
        commands.set_wifi_radios.__wrapped__(self.hass, target, {
            "id": 1, "node_id": HALL, "radios": radios, "previous": previous, "mesh_role": "agent", "backhaul": None})
        hall = self.stored(HALL)
        self.assertEqual((hall["wifi_radios"][0]["networks"][0]["bssid"], hall["mesh_role"]), ("5e:e9:31:7a:50:16", "agent"))
        self.assertFalse({"radio_bssids", "broadcast_ssids", "backhaul"} & set(hall))
        self.entry.runtime_data.update_topology.assert_called_once()
        target.send_result.assert_called_once()
        refused = [
            ({"node_id": HALL, "radios": radios, "previous": previous}, "settings_changed"),
            ({"node_id": HALL, "radios": [{"band_ghz": 2.4, "standard": "wifi5"}], "previous": hall["wifi_radios"]}, "invalid_radios"),
            ({"node_id": HALL, "radios": [{"band_ghz": 5, "networks": [{"ssid": "x", "bssid": UP_5}]}],
              "previous": hall["wifi_radios"]}, "invalid_radios"),
            ({"node_id": CLIENT, "radios": [], "previous": []}, "not_found"),
            ({"node_id": str(UUID(int=99)), "radios": [], "previous": []}, "not_found"),
        ]
        for number, (message, code) in enumerate(refused, 2):
            target.send_error.reset_mock()
            commands.set_wifi_radios.__wrapped__(self.hass, target, {"id": number, **message})
            self.assertEqual(target.send_error.call_args.args[1], code, message)
        self.assertEqual(self.stored(HALL), hall, "nothing is written on refusal")
        commands.set_wifi_radios.__wrapped__(self.hass, target, {"id": 8, "node_id": HALL, "radios": radios[:1],
                                                                 "previous": hall["wifi_radios"]})
        kept = self.stored(HALL)
        self.assertEqual((len(kept["wifi_radios"]), kept["mesh_role"]), (1, "agent"),
                         "a place in the mesh the write does not name is kept: the window sends only what it changed")
        commands.set_wifi_radios.__wrapped__(self.hass, target, {"id": 9, "node_id": HALL, "radios": [],
                                                                 "previous": kept["wifi_radios"], "mesh_role": None})
        self.assertFalse({"wifi_radios", "mesh_role"} & set(self.stored(HALL)), "an emptied declaration leaves no radio")

    def test_only_unreferenced_ignored_records_are_removed(self):
        from custom_components.ha_network_center.panel import equipment_commands as commands

        nodes = records(PUMP={"inventory_hidden": True}, CELLAR={"inventory_hidden": True})
        target = self.setup(nodes, observer=CELLAR)
        run = commands.remove_ignored.__wrapped__.__wrapped__
        erased = object()
        with (patch.object(commands, "record_change") as journal, patch.object(commands, "read_neighbors", AsyncMock(return_value=())),
              patch.object(commands, "departing", return_value=(erased, {"alert_rules": {}})) as departing,
              patch.object(commands, "erase_departed", AsyncMock(return_value=True)) as erase):
            for number, (ids, code) in enumerate((([CLIENT], "invalid_format"), ([CELLAR], "in_use"),
                                                  ([str(UUID(int=99))], "not_found")), 1):
                asyncio.run(run(self.hass, target, {"id": number, "node_ids": ids}))
                self.assertEqual(target.send_error.call_args.args[1], code)
            self.assertEqual(len(self.entry.data["nodes"]), 6)
            asyncio.run(run(self.hass, target, {"id": 5, "node_ids": [PUMP]}))
        self.assertEqual(departing.call_args.args[2], [PUMP])
        self.assertEqual((erase.await_args.args[2:], self.entry.options["alert_rules"]), ((erased, [PUMP]), {}), "what goes with the record goes too")
        self.assertEqual([node["node_id"] for node in self.entry.data["nodes"] if node["node_id"] == PUMP], [])
        target.send_result.assert_called_once_with(5, {"removed": 1})
        self.assertEqual((journal.call_args.args[2], journal.call_args.kwargs["sources"]), ("equipment_removed", ["panel"]))
        self.entry.runtime_data.publish_fields.assert_called_once_with(address_findings={"address_gaps": [], "stale_ignored": []})
