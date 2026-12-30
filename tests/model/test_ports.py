"""Declared ports of a switch, the capacity of a path, their YAML form and the command that declares them."""
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock
from uuid import UUID

import probatio as vol
import yaml

from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.model.refresh_readings import RefreshReadings
from custom_components.ha_network_center.model.equipment_edits import edited_record
from custom_components.ha_network_center.inventory.placement import proposed_record
from custom_components.ha_network_center.model.ports import (
    applied, declared, path_rates, port_errors, port_facts, validated_ports, without_switch_ports,
)
from custom_components.ha_network_center.model.document import NODE, export_yaml, parse_import_yaml
from custom_components.ha_network_center.model.uplinks import Uplinks

GATEWAY, ROUTER, OFFICE, HALL, AP, LAPTOP, NAS, PRINTER, PHONE = (str(UUID(int=n)) for n in range(1, 10))


def records(**changes):
    """A synthetic house: gateway, router, two switches in a row, an access point with a client, two wired devices."""
    base = {
        GATEWAY: {"name": "Gateway", "node_type": "gateway", "is_root": True},
        ROUTER: {"name": "Router", "node_type": "router", "parent_id": GATEWAY, "link": "wired", "speed_mbps": 10000},
        OFFICE: {"name": "Office switch", "node_type": "switch", "parent_id": ROUTER, "link": "wired", "speed_mbps": 10000},
        HALL: {"name": "Hall switch", "node_type": "switch", "parent_id": OFFICE, "link": "wired", "speed_mbps": 10000,
               "port_count": 8, "port_speed_mbps": 2500, "fast_port_count": 1, "fast_port_speed_mbps": 10000, "uplink_port": 1},
        AP: {"name": "Hall access point", "node_type": "access_point", "parent_id": HALL, "link": "wired", "speed_mbps": 2500,
             "parent_port": 2},
        NAS: {"name": "NAS", "node_type": "server", "parent_id": HALL, "link": "wired", "speed_mbps": 2500},
        PRINTER: {"name": "Printer", "parent_id": HALL, "link": "wired"},
        LAPTOP: {"name": "Laptop", "parent_id": AP, "link": "wifi"},
        PHONE: {"name": "Phone"},
    }
    for key, change in changes.items():
        key = globals()[key]
        base[key] = {field: value for field, value in {**base[key], **change}.items() if value is not None}
    return [{"node_id": key, **record} for key, record in base.items()]


def tree(**changes):
    """The synthetic house as a YAML tree read back into a plain document."""
    return yaml.safe_load(export_yaml({"schema_version": 1, "nodes": records(**changes), "observer_node_id": None}))


def topology(**changes):
    return parse_nodes(records(**changes))


class ValidationTests(TestCase):
    def test_a_record_declares_ports_that_can_be_read(self):
        switch = {"port_count": 8, "port_speed_mbps": 1000, "fast_port_count": 2, "fast_port_speed_mbps": 10000, "uplink_port": 8}
        self.assertEqual(validated_ports(dict(switch)), switch)
        self.assertEqual(validated_ports({"parent_port": 256}), {"parent_port": 256})
        refused = [
            ({"port_count": 0}, "port_count"), ({"port_count": 257}, "port_count"), ({"port_count": True}, "port_count"),
            ({"port_speed_mbps": 1000}, "port_count"), ({"uplink_port": 1}, "port_count"),
            ({"port_count": 8, "port_speed_mbps": 0}, "port_speed_mbps"),
            ({"port_count": 8, "fast_port_speed_mbps": 10_000_001, "fast_port_count": 1}, "fast_port_speed_mbps"),
            ({"port_count": 8, "fast_port_count": 1}, "fast_port_count"),
            ({"port_count": 8, "fast_port_speed_mbps": 10000}, "fast_port_count"),
            ({"port_count": 8, "fast_port_count": 9, "fast_port_speed_mbps": 10000}, "fast_port_count"),
            ({"port_count": 8, "port_speed_mbps": 2500, "fast_port_count": 1, "fast_port_speed_mbps": 2500}, "fast_port_speed_mbps"),
            ({"port_count": 8, "uplink_port": 9}, "uplink_port"),
            ({"parent_port": 0}, "parent_port"), ({"parent_port": 2.0}, "parent_port"),
        ]
        for record, field in refused:
            with self.subTest(record=record), self.assertRaises(vol.Invalid) as raised:
                validated_ports(record)
            self.assertEqual(raised.exception.path, [field])
        with self.assertRaises(vol.Invalid):
            NODE({"node_id": HALL, "name": "Switch", "port_count": 300})

    def test_a_written_tree_is_checked_as_a_whole(self):
        self.assertEqual(port_errors(records()), [])
        cases = {
            "ports on an access point": (dict(AP={"port_count": 4, "parent_port": None}), (AP, "port_count")),
            "an uplink port without an uplink": (dict(HALL={"parent_id": None, "is_root": True, "link": None, "speed_mbps": None},
                                                      GATEWAY={"is_root": None, "parent_id": None}), (HALL, "uplink_port")),
            "a port beyond the count": (dict(AP={"parent_port": 9}), (AP, "parent_port")),
            "a port on a parent that is not a switch": (dict(LAPTOP={"parent_port": 1, "link": "wired"}), (LAPTOP, "parent_port")),
            "a port for a radio link": (dict(AP={"link": "wifi", "speed_mbps": None}), (AP, "parent_port")),
            "the port of the uplink": (dict(AP={"parent_port": 1}), (AP, "parent_port")),
            "a port used twice": (dict(NAS={"parent_port": 2}), (NAS, "parent_port")),
            "a port on a switch that declares none": (dict(HALL={"port_count": None, "port_speed_mbps": None, "fast_port_count": None,
                                                                 "fast_port_speed_mbps": None, "uplink_port": None}), (AP, "parent_port")),
        }
        for name, (changes, expected) in cases.items():
            with self.subTest(name):
                self.assertIn(expected, port_errors(records(**changes)))

    def test_edits_that_make_a_port_meaningless_drop_it(self):
        ap = next(record for record in records() if record["node_id"] == AP)
        self.assertNotIn("parent_port", edited_record(ap, {"parent_id": OFFICE, "link": "wired"}))
        self.assertEqual(edited_record(ap, {"parent_id": HALL})["parent_port"], 2, "the same parent keeps the port")
        self.assertNotIn("parent_port", edited_record(ap, {"link": "wifi"}))
        self.assertNotIn("parent_port", edited_record(ap, {"parent_id": None}))
        office = next(record for record in records() if record["node_id"] == OFFICE)
        self.assertNotIn("parent_port", proposed_record(ap, office, "wired"))
        hall = next(record for record in records() if record["node_id"] == HALL)
        self.assertEqual(without_switch_ports(dict(hall)), hall)
        self.assertFalse({"port_count", "uplink_port", "fast_port_count"} & set(without_switch_ports({**hall, "node_type": "device"})))


class FactTests(TestCase):
    def test_the_ports_in_use_are_deduced_from_what_is_declared_under_the_switch(self):
        ports, issues = port_facts(topology())
        self.assertEqual(ports, {UUID(HALL): {"count": 8, "used": 4, "plugged": 4, "speed_mbps": 2500,
                                              "fast": {"count": 1, "speed_mbps": 10000}, "uplink_port": 1, "assigned": {AP: 2}}})
        self.assertEqual(issues, {})
        # A switch at the top of its network has no uplink port to count.
        root, _ = port_facts(parse_nodes([{"node_id": HALL, "name": "Switch", "node_type": "switch", "is_root": True, "port_count": 5},
                                          {"node_id": NAS, "name": "NAS", "parent_id": HALL, "link": "unknown"},
                                          {"node_id": LAPTOP, "name": "Laptop", "parent_id": HALL, "link": "wifi"}]))
        self.assertEqual(root[UUID(HALL)], {"count": 5, "used": 1, "plugged": 1},
                         "a link of unknown medium under a switch takes a port, a radio link does not")

    def test_contradictions_are_flagged_on_the_record_that_holds_them(self):
        ports, issues = port_facts(topology(HALL={"port_count": 3, "fast_port_count": None, "fast_port_speed_mbps": None},
                                            AP={"parent_port": 3}, NAS={"speed_mbps": 10000, "parent_port": 3},
                                            PRINTER={"parent_port": 7}, LAPTOP={"parent_port": 1}))
        self.assertEqual(ports[UUID(HALL)]["used"], 3)
        self.assertEqual(ports[UUID(HALL)]["plugged"], 4)
        self.assertEqual(issues, {UUID(HALL): ["ports_overflow"], UUID(NAS): ["port_speed_exceeded", "port_shared"],
                                  UUID(PRINTER): ["port_unknown"], UUID(LAPTOP): ["port_unknown"]})
        self.assertEqual(ports[UUID(HALL)]["assigned"], {AP: 3}, "the first record by name keeps a port given twice")
        _, fast = port_facts(topology(NAS={"speed_mbps": 10000}))
        self.assertEqual(fast, {}, "a link as fast as the faster ports contradicts nothing")

    def test_the_smallest_declared_capacity_of_the_path(self):
        graph = topology()
        rates = path_rates(graph, {UUID(PHONE): AP}, {UUID(LAPTOP): 2402, UUID(PHONE): 574})
        self.assertEqual(rates[UUID(LAPTOP)], {"mbps": 2402, "limit": LAPTOP, "hops": [
            {"node_id": LAPTOP, "mbps": 2402}, {"node_id": AP, "mbps": 2500}, {"node_id": HALL, "mbps": 10000},
            {"node_id": OFFICE, "mbps": 10000}, {"node_id": ROUTER, "mbps": 10000}]})
        self.assertEqual((rates[UUID(PHONE)]["mbps"], rates[UUID(PHONE)]["limit"], len(rates[UUID(PHONE)]["hops"])), (574, PHONE, 5),
                         "a client placed under an access point by a reading follows the same path")
        self.assertEqual((rates[UUID(AP)]["mbps"], rates[UUID(AP)]["limit"]), (2500, AP))
        self.assertEqual(rates[UUID(PRINTER)]["hops"][0], {"node_id": PRINTER}, "a link without a declared capacity is named and left out")
        self.assertEqual(rates[UUID(PRINTER)]["mbps"], 10000)
        self.assertNotIn(UUID(GATEWAY), rates, "the top of the network has no path")
        cableless = path_rates(graph, {UUID(PHONE): AP}, {UUID(LAPTOP): 2402, UUID(PHONE): 574}, {UUID(AP)})
        self.assertEqual([hop.get("mbps") for hop in cableless[UUID(LAPTOP)]["hops"]], [2402, None, 10000, 10000, 10000],
                         "an access point that goes on without its cable has no capacity to tell")
        bare = path_rates(topology(ROUTER={"speed_mbps": None}, OFFICE={"speed_mbps": None}, HALL={"speed_mbps": None},
                                   AP={"speed_mbps": None}, NAS={"speed_mbps": None}), {}, {})
        self.assertEqual(bare, {}, "a path that declares no capacity gets no rate")
        self.assertEqual(path_rates(graph, {UUID(PHONE): "not-an-id"}, {}).get(UUID(PHONE)), None)

    def test_a_refresh_publishes_ports_issues_and_rates(self):
        graph = topology(HALL={"port_count": 3, "fast_port_count": None, "fast_port_speed_mbps": None})
        empty = {"observed_ssid": None, "observed_bssid": None, "radio_ap": None, "reported_medium": None,
                 "wifi_issues": ["medium_difference"], "wifi_evidence": {}}
        readings = RefreshReadings(network_routers={}, estimated_wifi={UUID(PHONE): AP}, sources=None,
                                   wifi={key: dict(empty) for key in graph.nodes},
                                   wifi_links={UUID(LAPTOP): {"wifi_rate_mbps": 2402}, UUID(PHONE): {"wifi_standard": "wifi6"}})
        runtime = SimpleNamespace(topology=graph, _port_facts=(None, {}, {}), _path_cache=(None, None, {}), uplinks=Uplinks())
        Runtime._read_ports(runtime, readings)
        self.assertEqual(readings.ports[UUID(HALL)]["plugged"], 4)
        self.assertEqual(readings.wifi[UUID(HALL)]["wifi_issues"], ["medium_difference", "ports_overflow"])
        self.assertEqual(readings.path_rates[UUID(LAPTOP)]["mbps"], 2402)
        self.assertEqual(readings.path_rates[UUID(PHONE)]["limit"], AP, "a radio without a declared rate leaves the client's link out")
        facts = runtime._port_facts
        Runtime._read_ports(runtime, readings)
        self.assertIs(runtime._port_facts, facts, "the declarations are read once per topology")
        rates = readings.path_rates
        Runtime._read_ports(runtime, readings)
        self.assertIs(readings.path_rates, rates, "the paths are computed again only when a placement or a rate changes")
        readings.wifi_links[UUID(LAPTOP)] = {"wifi_rate_mbps": 1201}
        Runtime._read_ports(runtime, readings)
        self.assertEqual(readings.path_rates[UUID(LAPTOP)]["mbps"], 1201)
        self.assertEqual(readings.wifi[UUID(HALL)]["wifi_issues"].count("ports_overflow"), 4)
        runtime.uplinks.known[UUID(AP)] = 5.0
        Runtime._read_ports(runtime, readings)
        self.assertNotIn("mbps", next(hop for hop in readings.path_rates[UUID(LAPTOP)]["hops"] if hop["node_id"] == AP), "a lost cable is read at once")


class YamlTests(TestCase):
    def test_ports_round_trip_through_a_tree(self):
        document = tree()
        hall = document["nodes"]["hall-switch"]
        self.assertEqual(hall["ports"], {"count": 8, "speed_mbps": 2500, "fast": {"count": 1, "speed_mbps": 10000}, "uplink": 1})
        self.assertEqual(document["nodes"]["hall-access-point"]["uplink"]["port"], 2)
        parsed = parse_import_yaml(yaml.safe_dump(document))
        by_id = {record["node_id"]: record for record in parsed["nodes"]}
        self.assertEqual({field: by_id[HALL][field] for field in ("port_count", "port_speed_mbps", "fast_port_count",
                                                                   "fast_port_speed_mbps", "uplink_port")},
                         {"port_count": 8, "port_speed_mbps": 2500, "fast_port_count": 1, "fast_port_speed_mbps": 10000, "uplink_port": 1})
        self.assertEqual(by_id[AP]["parent_port"], 2)

    def test_a_tree_that_contradicts_its_ports_is_refused_with_its_location(self):
        cases = {"nodes.hall-access-point.uplink.port": dict(AP={"parent_port": 9}),
                 "nodes.nas.uplink.port": dict(NAS={"parent_port": 2}),
                 "nodes.hall-access-point.ports.count": dict(AP={"port_count": 4, "parent_port": None})}
        for location, changes in cases.items():
            with self.subTest(location), self.assertRaises(ValueError) as raised:
                parse_import_yaml(yaml.safe_dump(tree(**changes)))
            self.assertIn(location, str(raised.exception))
        document = tree()
        document["nodes"]["hall-switch"]["ports"]["count"] = 0
        with self.assertRaises(ValueError) as raised:
            parse_import_yaml(yaml.safe_dump(document))
        self.assertIn("nodes.hall-switch.ports.count", str(raised.exception))


class CommandTests(TestCase):
    def setup(self, **changes):
        from homeassistant.config_entries import ConfigEntryState

        runtime = SimpleNamespace(update_topology=MagicMock(), observer_id=None)
        self.entry = SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=runtime, entry_id="entry",
                                     data={"nodes": records(**changes), "observer_node_id": None})
        self.hass = MagicMock()
        self.hass.config_entries.async_entries.return_value = [self.entry]
        self.hass.config_entries.async_update_entry.side_effect = lambda entry, data: setattr(entry, "data", data)
        target = MagicMock()
        target.user.is_admin = True
        return target

    def stored(self, key):
        return next(node for node in self.entry.data["nodes"] if node["node_id"] == key)

    def previous(self, switch=HALL):
        return declared({node["node_id"]: node for node in self.entry.data["nodes"]}, switch)

    def call(self, target, number, **message):
        from custom_components.ha_network_center.panel import declaration_commands as commands

        commands.set_switch_ports.__wrapped__(self.hass, target, {"id": number, "node_id": HALL, "previous": self.previous(), **message})

    def test_the_declaration_is_written_once_with_the_ports_it_names(self):
        target = self.setup()
        self.assertEqual(self.previous(), {"ports": {"count": 8, "speed_mbps": 2500, "fast": {"count": 1, "speed_mbps": 10000},
                                                     "uplink_port": 1}, "assignments": {AP: 2}})
        self.call(target, 1, ports={"count": 5, "speed_mbps": 1000, "uplink_port": 5}, assignments={AP: None, NAS: 1, PRINTER: 2})
        hall = self.stored(HALL)
        self.assertEqual({field: hall.get(field) for field in ("port_count", "port_speed_mbps", "fast_port_count", "uplink_port")},
                         {"port_count": 5, "port_speed_mbps": 1000, "fast_port_count": None, "uplink_port": 5})
        self.assertEqual([self.stored(key).get("parent_port") for key in (AP, NAS, PRINTER)], [None, 1, 2])
        self.entry.runtime_data.update_topology.assert_called_once()
        target.send_result.assert_called_once_with(1, {"ports": {"count": 5, "speed_mbps": 1000, "uplink_port": 5},
                                                       "assignments": {NAS: 1, PRINTER: 2}})
        self.assertEqual(self.hass.config_entries.async_update_entry.call_count, 1)

    def test_a_withdrawn_declaration_frees_the_ports_given_on_the_switch(self):
        target = self.setup()
        self.call(target, 1, ports=None)
        self.assertFalse({"port_count", "port_speed_mbps", "fast_port_count", "fast_port_speed_mbps", "uplink_port"} & set(self.stored(HALL)))
        self.assertNotIn("parent_port", self.stored(AP))
        target.send_result.assert_called_once_with(1, {"ports": None, "assignments": {}})

    def test_assignments_sent_as_null_change_no_port_of_the_plugged_records(self):
        from custom_components.ha_network_center.panel.declaration_commands import set_switch_ports

        # The schema accepts null, as the specification says; the handler reads it as no assignment.
        set_switch_ports._ws_schema({"type": "ha_network_center/set_switch_ports", "id": 1, "node_id": HALL,
                                     "ports": {"count": 8}, "assignments": None, "previous": {"ports": None, "assignments": {}}})
        target = self.setup()
        self.call(target, 1, ports={"count": 8, "uplink_port": 1}, assignments=None)
        target.send_error.assert_not_called()
        self.assertEqual(self.stored(AP).get("parent_port"), 2, "a port already given stays as it is")

    def test_what_contradicts_the_tree_or_changed_meanwhile_is_refused(self):
        from custom_components.ha_network_center.panel import declaration_commands as commands

        target = self.setup()
        refused = [
            (dict(ports={"count": 8}, assignments={AP: 9}), "invalid_ports"),
            (dict(ports={"count": 8, "uplink_port": 2}), "invalid_ports"),
            (dict(ports={"count": 8}, assignments={AP: 3, NAS: 3}), "invalid_ports"),
            (dict(ports={"count": 8}, assignments={LAPTOP: 3}), "invalid_ports"),
            (dict(ports={"count": 8, "fast": {"count": 9, "speed_mbps": 10000}}), "invalid_ports"),
            (dict(ports={"count": 8, "speed_mbps": 0}), "invalid_ports"),
        ]
        for number, (message, code) in enumerate(refused):
            with self.subTest(message=message):
                self.call(target, number, **message)
                self.assertEqual(target.send_error.call_args.args[:2], (number, code))
        commands.set_switch_ports.__wrapped__(self.hass, target, {
            "id": 20, "node_id": HALL, "ports": {"count": 8}, "previous": {"ports": None, "assignments": {}}})
        self.assertEqual(target.send_error.call_args.args[:2], (20, "settings_changed"))
        for number, node_id in ((21, AP), (22, str(UUID(int=99)))):
            commands.set_switch_ports.__wrapped__(self.hass, target, {
                "id": number, "node_id": node_id, "ports": {"count": 8}, "previous": {"ports": None, "assignments": {}}})
            self.assertEqual(target.send_error.call_args.args[:2], (number, "not_found"))
        self.hass.config_entries.async_update_entry.assert_not_called()
        target.send_result.assert_not_called()

    def test_the_changed_records_are_the_switch_and_the_ports_that_differ(self):
        by_id = {node["node_id"]: node for node in records()}
        changed = applied(by_id, HALL, {"count": 8, "speed_mbps": 2500, "fast": {"count": 1, "speed_mbps": 10000}, "uplink_port": 1},
                          {NAS: 4})
        self.assertEqual(set(changed), {HALL, NAS}, "a port that is not named again is kept")
        self.assertEqual(changed[HALL], by_id[HALL])
        with self.assertRaises(ValueError):
            applied(by_id, HALL, {"count": 8}, {ROUTER: 1})
