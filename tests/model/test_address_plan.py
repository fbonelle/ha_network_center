"""The address plan: declared ranges, how addresses are assigned, occupancy, findings and the sweep it bounds."""
import unittest
from ipaddress import IPv4Address, IPv4Network
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import probatio as vol
import yaml

from custom_components.ha_network_center.addresses import monitor as addresses
from custom_components.ha_network_center.model.address_plan import (
    SCOPE_LISTED, address_plans, declared, handed_out, in_another_network, listed_for, owners, plan_network, sweep_scope,
    validated_ranges, without_ranges,
)
from custom_components.ha_network_center.addresses.address_sweep import sweep_plan, sweep_status, unknown_devices
from custom_components.ha_network_center.addresses.monitor import AddressMonitor
from custom_components.ha_network_center.inventory.network_inventory import NETWORK
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.model.equipment_edits import edited_record
from custom_components.ha_network_center.model.reservations import Reservations, assignment
from custom_components.ha_network_center.model.document import NODE, export_yaml, parse_import_yaml

ROUTER, GATEWAY, NAS, PRINTER, PHONE, CAMERA, OLD, SWITCH = (str(UUID(int=n)) for n in range(1, 9))
AWAY, AWAY_TV, AWAY_PHONE = (str(UUID(int=n)) for n in range(21, 24))
LAN = IPv4Network("192.168.1.0/24")


def records(**changes):
    """A synthetic network: a router that owns 192.168.1.0/24, behind a gateway on another network."""
    base = {
        GATEWAY: {"name": "Gateway", "node_type": "gateway", "is_root": True, "ip": "192.168.10.1"},
        ROUTER: {"name": "Router", "node_type": "router", "parent_id": GATEWAY, "ip": "192.168.1.1",
                 "dhcp_range": ["192.168.1.50", "192.168.1.199"], "static_ranges": [["192.168.1.2", "192.168.1.49"]]},
        SWITCH: {"name": "Switch", "node_type": "switch", "parent_id": ROUTER, "ip": "192.168.1.3", "ip_assignment": "static"},
        NAS: {"name": "NAS", "parent_id": SWITCH, "ip": "192.168.1.57", "ip_assignment": "reserved"},
        PRINTER: {"name": "Printer", "parent_id": SWITCH, "ip": "192.168.1.88"},
        PHONE: {"name": "Phone", "ip": "192.168.1.94", "importance": "ignored"},
        CAMERA: {"name": "Camera", "parent_id": SWITCH, "ip": "192.168.1.120", "ip_assignment": "static"},
        OLD: {"name": "Old tablet", "ip": "192.168.1.240", "inventory_hidden": True},
    }
    for key, change in changes.items():
        key = globals()[key]
        base[key] = {field: value for field, value in {**base[key], **change}.items() if value is not None}
    return [{"node_id": key, **record} for key, record in base.items()]


def tracking_of(nodes):
    return {record["node_id"]: "ignore" if record.get("inventory_hidden")
            else "observe" if record.get("importance") == "ignored" else "supervise" for record in nodes}


def plan(nodes=None, unknown=(), changes=None, networks=(LAN,)):
    nodes = nodes if nodes is not None else records()
    return address_plans(nodes, networks, list(unknown), changes or {}, tracking_of(nodes))


def mac(last):
    return f"02:00:00:00:00:{last:02x}"


class ReservationTests(TestCase):
    """A router whose integration gives the addresses it keeps: that list says what is fixed, not the declarations."""

    def setUp(self):
        self.nodes = records(NAS={"mac_addresses": [mac(1), mac(2)], "ip_assignment": None}, PRINTER={"mac_addresses": [mac(3)]},
                             CAMERA={"mac_addresses": [mac(4)]}, SWITCH={"mac_addresses": [mac(5)], "ip_assignment": "reserved"},
                             PHONE={"mac_addresses": [mac(6)]})
        self.nas = next(record for record in self.nodes if record["node_id"] == NAS)

    def plan(self, kept, to_sort=(), nodes=None, **more):
        nodes = nodes or self.nodes
        listed = Reservations("tplink_router", 10.0, kept, **more)
        return address_plans(nodes, (LAN,), [], {}, tracking_of(nodes), listed={ROUTER: listed}, to_sort=to_sort)[0]

    @staticmethod
    def kinds(found):
        return {item["node_id"]: item["kind"] for item in found["addresses"]}

    def test_the_list_of_the_router_says_what_is_reserved(self):
        found = self.plan({mac(2): ("192.168.1.57", "nas"), mac(4): ("192.168.1.120", "camera")})
        self.assertEqual(self.kinds(found), {ROUTER: "router", SWITCH: "unreserved", NAS: "reserved", PRINTER: "unreserved", PHONE: "dynamic",
                                             CAMERA: "static", OLD: "ignored"}, "an address set on the equipment stays the administrator's word")
        self.assertEqual(found["reservations"], {"source": "tplink_router", "count": 2, "matched": 2})
        self.assertEqual((found["findings"]["unreserved"], found["findings"]["reservation_missing"]), ([PRINTER], [SWITCH]),
                         "declared reserved, unknown to its router: told once, for what it is")
        self.assertEqual(found["kept"], [])

    def test_an_address_kept_for_an_equipment_that_uses_another_one(self):
        self.nas["mac_addresses"] = [mac(1)]
        found = self.plan({mac(1): ("192.168.1.60", "nas"), mac(3): ("192.168.1.60", "printer")})
        self.assertEqual(found["findings"]["reserved_elsewhere"], [{"node_id": NAS, "reserved": "192.168.1.60"}, {"node_id": PRINTER, "reserved": "192.168.1.60"}])
        self.assertEqual((self.kinds(found)[NAS], found["kept"]), ("reserved", [{"ip": "192.168.1.60", "node_id": NAS}]))
        self.assertEqual(found["counts"]["free"], self.plan({})["counts"]["free"], "a page of an earlier version draws the address kept as a free one")
        self.nas["mac_addresses"] = [mac(1), mac(2)]
        both = self.plan({mac(1): ("192.168.1.60", "nas"), mac(2): ("192.168.1.61", "nas wifi")})
        self.assertEqual(both["findings"]["reserved_elsewhere"], [{"node_id": NAS, "reserved": "192.168.1.60"}], "an address is kept for each of its interfaces")

    def test_an_equipment_with_two_interfaces(self):
        """One address is kept, for one of them: the other takes the address it is given."""
        used = self.plan({mac(1): ("192.168.1.60", "nas"), mac(2): ("192.168.1.57", "nas wifi")})
        self.assertNotIn("reserved_elsewhere", used["findings"], "one of its interfaces uses the address kept for the other")
        self.assertEqual(self.kinds(self.plan({mac(2): ("192.168.1.57", "nas")}))[NAS], "reserved")
        other = self.plan({mac(2): ("192.168.1.60", "nas")})
        self.assertNotIn("reserved_elsewhere", other["findings"], "it is on its other interface")
        self.assertEqual((self.kinds(other)[NAS], NAS in other["findings"]["unreserved"]), ("unreserved", True), "that address can change")
        self.assertEqual(other["kept"], [{"ip": "192.168.1.60", "node_id": NAS}])
        self.nas["ip_assignment"] = "reserved"
        self.assertIn(NAS, self.plan({mac(2): ("192.168.1.60", "nas")})["findings"]["reservation_missing"], "declared reserved, at an address its router does not keep")

    def test_a_reservation_for_nobody_known(self):
        found = self.plan({mac(9): ("192.168.1.200", "old box"), mac(8): ("192.168.1.61", ""), mac(7): ("192.168.1.62", "to sort"),
                           mac(10): ("192.168.9.9", "another network"), mac(11): ("192.168.1.255", "broadcast")}, {mac(7)})
        self.assertEqual(found["findings"]["reservation_unknown"], [{"ip": "192.168.1.61", "mac": mac(8)}, {"ip": "192.168.1.200", "mac": mac(9), "name": "old box"}])
        self.assertEqual(found["kept"], [{"ip": "192.168.1.61"}, {"ip": "192.168.1.62", "name": "to sort"}, {"ip": "192.168.1.200", "name": "old box"}])
        self.assertEqual(found["reservations"], {"source": "tplink_router", "count": 3, "matched": 0})

    def test_a_list_no_longer_given_says_when_it_was_read(self):
        found = self.plan({}, current=False)
        self.assertEqual(found["reservations"], {"source": "tplink_router", "count": 0, "matched": 0, "at": 10.0})

    def test_without_a_list_nothing_changes(self):
        found = plan(self.nodes)[0]
        self.assertFalse({"kept", "reservations"} & set(found))
        self.assertEqual(self.kinds(found)[SWITCH], "reserved")

    def test_each_record_reads_the_list_of_its_own_router(self):
        listed = Reservations("tplink_router", 10.0, {})
        own = listed_for(self.nodes, (LAN,), {ROUTER: listed})
        self.assertEqual(set(own), {SWITCH, NAS, PRINTER, PHONE, CAMERA, OLD}, "neither the router nor the gateway of another network")
        self.assertEqual(listed_for(self.nodes, (LAN,), {GATEWAY: listed}), {}, "a router whose network is not known")
        self.assertEqual(listed_for(self.nodes, (LAN,), {}), {})
        # Two networks of the same addresses: the list of one says nothing of the devices of the other.
        nodes = [*self.nodes, {"node_id": AWAY, "name": "Second router", "node_type": "router", "ip": "192.168.1.1"},
                 {"node_id": AWAY_TV, "name": "Away TV", "ip": "192.168.1.88", "assigned_router_id": AWAY}]
        self.assertEqual(set(listed_for(nodes, (LAN,), {AWAY: listed}, {AWAY: LAN})), {AWAY_TV})

    def test_how_an_address_is_assigned(self):
        listed = Reservations("tplink_router", 1.0, {mac(1): ("192.168.1.57", "")})
        for record, there, expected in (({}, None, "dynamic"), ({"ip_assignment": "reserved"}, None, "reserved"), ({"ip_assignment": "reserved"}, listed, "dynamic"),
                                        ({"mac_addresses": [mac(1)]}, listed, "reserved"), ({"mac_addresses": [mac(1)], "ip_assignment": "static"}, listed, "static")):
            self.assertEqual(assignment(record, there), expected, record)


class TwoNetworksOfTheSameAddressesTests(TestCase):
    """A second home behind its own router, on the addresses of the first: an agent stands there."""

    def setUp(self):
        self.nodes = [*records(), {"node_id": AWAY, "name": "Second router", "node_type": "router", "ip": "192.168.1.1"},
                      {"node_id": AWAY_TV, "name": "Away TV", "ip": "192.168.1.88", "assigned_router_id": AWAY},
                      {"node_id": AWAY_PHONE, "name": "Away phone", "ip": "192.168.1.94"}]
        self.unknown = [{"ip": "192.168.1.200", "name": "here"}, {"ip": "192.168.1.200", "name": "there", "site": AWAY},
                        {"ip": "192.168.1.201", "name": "somewhere", "site": "02:00:00:00:00:99"}]

    def plans(self, elsewhere, routers=None):
        found = address_plans(self.nodes, (LAN,), self.unknown, {}, tracking_of(self.nodes), elsewhere, {AWAY_PHONE: AWAY} if routers is None else routers)
        return {item["node_id"]: {entry["ip"]: entry.get("node_id") or entry.get("name") for entry in item["addresses"]} for item in found}

    def test_each_keeps_its_own_devices(self):
        plans = self.plans({AWAY: LAN})
        self.assertEqual(plans[AWAY], {"192.168.1.1": AWAY, "192.168.1.88": AWAY_TV, "192.168.1.94": AWAY_PHONE, "192.168.1.200": "there"})
        self.assertEqual({ip: plans[ROUTER][ip] for ip in ("192.168.1.1", "192.168.1.88", "192.168.1.94", "192.168.1.200")},
                         {"192.168.1.1": ROUTER, "192.168.1.88": PRINTER, "192.168.1.94": PHONE, "192.168.1.200": "here"})
        self.assertNotIn("192.168.1.201", {**plans[ROUTER], **plans[AWAY]}, "a device of a network nobody declared is in no plan")

    def test_the_owner_of_a_network_an_agent_stands_on_declares_its_ranges(self):
        away = next(record for record in self.nodes if record["node_id"] == AWAY)
        self.assertTrue(in_another_network(self.nodes, (LAN,), away), "without the agent it would stand on the network of here")
        self.assertFalse(in_another_network(self.nodes, (LAN,), away, {AWAY: LAN}))
        home = next(record for record in self.nodes if record["node_id"] == ROUTER)
        self.assertFalse(in_another_network(self.nodes, (LAN,), home, {AWAY: LAN}))

    def test_a_network_of_other_addresses_is_drawn_from_what_the_agent_reads(self):
        other = IPv4Network("10.30.0.0/24")
        self.nodes[-2]["ip"] = "10.30.0.20"
        self.unknown = [{"ip": "10.30.0.21", "name": "there", "site": AWAY}]
        self.assertEqual(self.plans({AWAY: other})[AWAY], {"10.30.0.20": AWAY_TV, "10.30.0.21": "there"})


class ValidationTests(TestCase):
    def test_ranges_are_private_ordered_and_apart(self):
        router = {"node_type": "router", "dhcp_range": ["192.168.001.50".replace("001", "1"), "192.168.1.199"],
                  "static_ranges": [["192.168.1.2", "192.168.1.49"], ["192.168.1.200", "192.168.1.220"]]}
        self.assertEqual(validated_ranges(dict(router))["dhcp_range"], ["192.168.1.50", "192.168.1.199"])
        self.assertEqual(validated_ranges({"ip_assignment": "reserved"}), {"ip_assignment": "reserved"})
        refused = [
            ({"node_type": "switch", "dhcp_range": ["192.168.1.2", "192.168.1.9"]}, "dhcp_range"),
            ({"node_type": "router", "dhcp_range": ["192.168.1.9", "192.168.1.2"]}, "dhcp_range"),
            ({"node_type": "router", "dhcp_range": ["192.168.1.9"]}, "dhcp_range"),
            ({"node_type": "router", "dhcp_range": ["192.168.1.9", 12]}, "dhcp_range"),
            ({"node_type": "router", "dhcp_range": ["8.8.8.1", "8.8.8.9"]}, "dhcp_range"),
            ({"node_type": "router", "dhcp_range": ["10.0.0.1", "192.168.1.9"]}, "dhcp_range"),
            ({"node_type": "router", "dhcp_range": ["10.0.0.1", "10.2.0.1"]}, "dhcp_range"),
            ({"node_type": "gateway", "static_ranges": [["192.168.1.2", "bad"]]}, "static_ranges"),
            ({"node_type": "gateway", "static_ranges": [["192.168.1.2", "192.168.1.9"]] * 9}, "static_ranges"),
            ({"node_type": "router", "dhcp_range": ["192.168.1.50", "192.168.1.99"],
              "static_ranges": [["192.168.1.90", "192.168.1.120"]]}, "static_ranges"),
            ({"ip_assignment": "sometimes"}, "ip_assignment"),
        ]
        for record, field in refused:
            with self.subTest(record=record), self.assertRaises(vol.Invalid) as raised:
                validated_ranges(record)
            self.assertEqual(raised.exception.path, [field])
        with self.assertRaises(vol.Invalid):
            NODE({"node_id": ROUTER, "name": "Router", "node_type": "router", "dhcp_range": ["192.168.1.9", "192.168.1.2"]})

    def test_edits_keep_the_declarations_that_still_mean_something(self):
        router = next(record for record in records() if record["node_id"] == ROUTER)
        self.assertEqual(without_ranges(dict(router)), router)
        self.assertFalse({"dhcp_range", "static_ranges"} & set(without_ranges({**router, "node_type": "switch"})))
        nas = next(record for record in records() if record["node_id"] == NAS)
        self.assertNotIn("ip_assignment", edited_record(nas, {"ip_assignment": "dynamic"}))
        self.assertEqual(edited_record(nas, {"ip_assignment": "static"})["ip_assignment"], "static")
        self.assertEqual(edited_record(nas, {"name": "Storage"})["ip_assignment"], "reserved")
        self.assertEqual(declared(router), {"dhcp_range": ["192.168.1.50", "192.168.1.199"], "static_ranges": [["192.168.1.2", "192.168.1.49"]]})
        self.assertEqual(declared({}), {"dhcp_range": None, "static_ranges": []})

    def test_ranges_and_assignments_round_trip_through_a_tree(self):
        document = yaml.safe_load(export_yaml({"schema_version": 1, "nodes": records(), "observer_node_id": None}))
        network = document["nodes"]["router"]["network"]
        self.assertEqual((network["dhcp_range"], network["static_ranges"]),
                         (["192.168.1.50", "192.168.1.199"], [["192.168.1.2", "192.168.1.49"]]))
        self.assertEqual(document["nodes"]["nas"]["network"]["assignment"], "reserved")
        self.assertNotIn("assignment", document["nodes"]["printer"]["network"], "dynamic is what an absent value means")
        parsed = {record["node_id"]: record for record in parse_import_yaml(yaml.safe_dump(document))["nodes"]}
        self.assertEqual(parsed[ROUTER]["dhcp_range"], ["192.168.1.50", "192.168.1.199"])
        self.assertEqual(parsed[CAMERA]["ip_assignment"], "static")
        document["nodes"]["router"]["network"]["dhcp_range"] = ["192.168.1.99", "192.168.1.50"]
        with self.assertRaises(ValueError) as raised:
            parse_import_yaml(yaml.safe_dump(document))
        self.assertIn("nodes.router.network.dhcp_range", str(raised.exception))
        node = parse_nodes(records()).nodes[UUID(ROUTER)]
        self.assertEqual((node.dhcp_range, node.static_ranges), (("192.168.1.50", "192.168.1.199"), (("192.168.1.2", "192.168.1.49"),)))


class PlanTests(TestCase):
    def test_a_network_belongs_to_the_router_whose_address_it_holds(self):
        by_id = {record["node_id"]: record for record in records()}
        self.assertEqual(plan_network(by_id[ROUTER], (LAN,)), LAN)
        self.assertIsNone(plan_network(by_id[GATEWAY], (LAN,)), "a gateway on a network nobody describes has no plan")
        self.assertEqual(plan_network({**by_id[GATEWAY], "lan_subnets": "192.168.10.0/24"}, (LAN,)), IPv4Network("192.168.10.0/24"))
        self.assertEqual(plan_network({"lan_subnets": "bad 10.0.0.0/24"}, ()), IPv4Network("10.0.0.0/24"))
        self.assertIsNone(plan_network({"ip": "not-an-address"}, (LAN,)))
        twins = [*records(), {"node_id": str(UUID(int=20)), "name": "A second router", "node_type": "router", "ip": "192.168.1.254"}]
        self.assertEqual([(owner["name"], str(network)) for owner, network in owners(twins, (LAN,))],
                         [("A second router", "192.168.1.0/24")], "a network two routers could own goes to the first by name")

    def test_occupancy_kinds_counts_and_findings(self):
        unknown = [{"ip": "192.168.1.37", "name": "02:00:00:00:00:99"}, {"ip": "192.168.1.143", "name": "Tablet"},
                   {"ip": "192.168.9.9", "name": "Elsewhere"}, {"ip": "192.168.1.57", "name": "Duplicate of the NAS"}]
        changed = {NAS: {"at": 500.0, "before": "192.168.1.57", "after": "192.168.1.61"}, PRINTER: {"at": 1.0, "before": "a", "after": "b"}}
        [found] = plan(unknown=unknown, changes=changed)
        self.assertEqual((found["node_id"], found["network"], found["first"], found["size"], found["grid"]),
                         (ROUTER, "192.168.1.0/24", "192.168.1.1", 254, True))
        kinds = {item["ip"]: item["kind"] for item in found["addresses"]}
        self.assertEqual(kinds, {"192.168.1.1": "router", "192.168.1.3": "static", "192.168.1.37": "unknown",
                                 "192.168.1.57": "reserved", "192.168.1.88": "unreserved", "192.168.1.94": "dynamic",
                                 "192.168.1.120": "static", "192.168.1.143": "unknown", "192.168.1.240": "ignored"})
        self.assertEqual(found["counts"], {"occupied": 9, "free": 245, "reserved": 1, "static": 2, "dynamic": 1,
                                           "unreserved": 1, "unknown": 2, "ignored": 1})
        self.assertEqual(found["findings"], {
            "unreserved": [PRINTER],
            "changed": [{"node_id": NAS, "at": 500.0, "before": "192.168.1.57", "after": "192.168.1.61"}],
            "static_in_dhcp": [CAMERA],
            "unknown": [{"ip": "192.168.1.37", "name": "02:00:00:00:00:99", "in_static": True},
                        {"ip": "192.168.1.143", "name": "Tablet"}],
        })
        self.assertFalse(found["all_dhcp"])

    def test_a_network_handed_out_entirely_by_dhcp(self):
        nodes = records(ROUTER={"dhcp_range": ["192.168.1.2", "192.168.1.254"], "static_ranges": None})
        [found] = plan(nodes)
        self.assertTrue(found["all_dhcp"])
        self.assertEqual(found["findings"], {"unreserved": [PRINTER], "static_in_dhcp": [SWITCH, CAMERA]})
        self.assertNotIn("outside", found["findings"], "the router's own address is not asked to be in a range")

    def test_an_address_outside_every_declared_range_and_a_network_without_ranges(self):
        [found] = plan(records(PRINTER={"ip": "192.168.1.230"}))
        self.assertEqual(found["findings"]["outside"], [PRINTER])
        [bare] = plan(records(ROUTER={"dhcp_range": None, "static_ranges": None}))
        self.assertEqual((bare["dhcp_range"], bare["static_ranges"], bare["all_dhcp"]), (None, [], False))
        self.assertEqual(set(bare["findings"]), {"unreserved"}, "without ranges nothing can be outside them")
        self.assertEqual(plan(networks=()), [], "a router whose network is not known has no plan")
        large = plan(records(ROUTER={"lan_subnets": "192.168.0.0/21", "dhcp_range": None, "static_ranges": None}), networks=())
        self.assertEqual((large[0]["size"], large[0]["grid"]), (2046, False), "a large network is described without one cell per address")

    def test_the_alert_knows_an_address_dhcp_hands_out(self):
        self.assertTrue(handed_out(records(), "192.168.1.120", (LAN,)))
        self.assertFalse(handed_out(records(), "192.168.1.3", (LAN,)))
        self.assertFalse(handed_out(records(), "bad", (LAN,)))
        self.assertFalse(handed_out(records(ROUTER={"dhcp_range": None}), "192.168.1.120", (LAN,)))
        self.assertFalse(handed_out(records(), "192.168.1.120"), "a router whose network is not known hands out nothing")
        # The range of a router that sits on another router's network describes no network.
        second = records(SWITCH={"node_type": "router", "dhcp_range": ["192.168.1.200", "192.168.1.220"]},
                         ROUTER={"dhcp_range": None})
        self.assertFalse(handed_out(second, "192.168.1.210", (LAN,)))
        self.assertTrue(in_another_network(second, (LAN,), second[2]))
        self.assertFalse(in_another_network(second, (LAN,), second[1]), "the owner of a network is on its own network")
        self.assertFalse(in_another_network(second, (LAN,), second[0]), "the gateway is on a network nobody describes")

    def test_two_holders_of_one_address_are_named_together(self):
        clash = records(PRINTER={"ip": "192.168.1.57"})
        [found] = plan(clash, unknown=[{"ip": "192.168.1.57", "name": "Tablet"}, {"ip": "192.168.1.60", "name": "Speaker"}])
        self.assertEqual(found["findings"]["shared"], [{"ip": "192.168.1.57", "node_ids": [NAS, PRINTER]}],
                         "a device seen at a record's address is most often that record under another report")
        self.assertEqual([item for item in found["addresses"] if item["ip"] == "192.168.1.57"],
                         [{"ip": "192.168.1.57", "kind": "reserved", "node_id": NAS}], "the address keeps one cell, its first holder's")
        self.assertEqual(found["findings"]["unknown"], [{"ip": "192.168.1.60", "name": "Speaker"}])
        self.assertNotIn("shared", plan()[0]["findings"])

    def test_a_network_too_large_for_one_cell_per_address_is_still_described_at_once(self):
        wide = IPv4Network("10.0.0.0/8")
        nodes = records(ROUTER={"lan_subnets": "10.0.0.0/8", "ip": "10.0.0.1", "static_ranges": None,
                                "dhcp_range": ["10.0.0.2", "10.255.255.254"]})
        [found] = plan(nodes, networks=(wide,))
        self.assertEqual((found["all_dhcp"], found["grid"], found["size"]), (True, False, 2 ** 24 - 2))
        nodes = records(ROUTER={"lan_subnets": "10.0.0.0/8", "ip": "10.0.0.1", "static_ranges": None,
                                "dhcp_range": ["10.0.0.3", "10.255.255.254"]})
        self.assertFalse(plan(nodes, networks=(wide,))[0]["all_dhcp"], "an address left out of the range is not handed out")
        self.assertEqual(sweep_scope(nodes, (wide,), []), {wide: 2 ** 24 - 4}, "ranges beyond any sweep are counted, not listed")
        self.assertGreater(2 ** 24 - 4, SCOPE_LISTED)


class SweepTests(TestCase):
    adapters = [{"name": "eth0", "enabled": True, "ipv4": [{"address": "192.168.1.10", "network_prefix": 24}]}]

    def test_declared_ranges_bound_the_sweep_and_known_addresses_stay_asked(self):
        scope = sweep_scope(records(), (LAN,), ["192.168.1.240", "192.168.1.1", "192.168.9.9", "bad"])
        asked = {str(address) for address in scope[LAN]}
        self.assertEqual(len(asked), 48 + 150 + 2, "both ranges, plus the two known addresses outside them")
        self.assertTrue({"192.168.1.2", "192.168.1.199", "192.168.1.240", "192.168.1.1"} <= asked)
        self.assertNotIn("192.168.1.200", asked)
        targets, state, bounded = sweep_plan(self.adapters, scope)
        self.assertEqual((state, len(targets), bounded), ("ok", 253, False),
                         "a network that fits in one sweep is asked whole: a device nobody knows is found wherever it sits")
        self.assertIn("192.168.1.200", targets)
        self.assertNotIn("192.168.1.10", targets, "the host's own address is still left out")
        self.assertEqual(sweep_scope(records(ROUTER={"dhcp_range": None, "static_ranges": None}), (LAN,), []), {},
                         "without a declared range the network is swept whole")
        self.assertEqual(sweep_plan(self.adapters, {})[:2], (targets, "ok"))

    def test_a_prefix_that_reaches_beyond_the_private_blocks_never_takes_the_sweep_outside_them(self):
        # An adapter of 192.168.1.1/15 covers 192.168.0.0 to 192.169.255.255: the second half is public.
        wide = IPv4Network("192.168.0.0/15")
        adapters = [{"name": "eth0", "enabled": True, "ipv4": [{"address": "192.168.1.1", "network_prefix": 15}]}]
        scope = {wide: [IPv4Address(value) for value in ("192.168.1.2", "192.168.1.5", "192.169.1.8")]}
        targets, state, bounded = sweep_plan(adapters, scope)
        self.assertEqual((targets, state, bounded), (["192.168.1.2", "192.168.1.5"], "ok", True),
                         "a public address a declaration names is never swept")

    def test_a_large_network_with_a_declared_range_can_be_swept(self):
        wide = IPv4Network("192.168.0.0/21")
        adapters = [{"name": "eth0", "enabled": True, "ipv4": [{"address": "192.168.0.10", "network_prefix": 21}]}]
        self.assertEqual(sweep_plan(adapters)[:2], ([], "too_large"))
        nodes = records(ROUTER={"lan_subnets": "192.168.0.0/21", "ip": "192.168.0.1", "static_ranges": None,
                                "dhcp_range": ["192.168.1.50", "192.168.1.199"]})
        scope = sweep_scope(nodes, (wide,), [])
        targets, state, bounded = sweep_plan(adapters, scope)
        self.assertEqual((state, len(targets), bounded), ("ok", 150, True), "beyond the limit the declared ranges bound the sweep")
        known = sweep_scope(nodes, (wide,), ["192.168.5.9"])
        self.assertIn("192.168.5.9", sweep_plan(adapters, known)[0], "an address already known outside the ranges stays asked")
        self.assertEqual(sweep_plan(adapters, {wide: 100_000}), ([], "too_large", False), "ranges that are only counted are too large")
        nodes = records(ROUTER={"lan_subnets": "192.168.0.0/21", "ip": "192.168.0.1", "static_ranges": None,
                                "dhcp_range": ["192.168.1.1", "192.168.3.254"]})
        self.assertEqual(sweep_plan(adapters, sweep_scope(nodes, (wide,), []))[:2], ([], "too_large"), "the limit applies to what is asked")
        # A range of a network the host is not attached to bounds nothing.
        self.assertEqual(sweep_scope(records(), (IPv4Network("10.0.0.0/24"),), []), {})

    def test_the_status_says_when_ranges_bound_the_sweep(self):
        rows = [{"node": None, "policy": "review", "ips": ["192.168.1.60"], "name": "Tablet"},
                {"node": None, "policy": "ignore", "ips": ["192.168.1.61"], "name": "Ignored"},
                {"node": NAS, "policy": "supervise", "ips": ["192.168.1.57"], "name": "NAS"}]
        status = sweep_status("ok", ["192.168.1.60"], [("02:00:00:00:00:01", "192.168.1.60")], rows, True)
        self.assertEqual(status, {"state": "ok", "addresses": 1, "answered": 1, "unknown": 1, "limited": True})
        self.assertNotIn("limited", sweep_status("ok", ["192.168.1.60"], [], rows))
        self.assertEqual(unknown_devices(rows), [{"ip": "192.168.1.60", "name": "Tablet"}])
        stated = [{"node": None, "policy": "review", "ips": ["192.168.1.60", "192.168.1.61"], "name": "Tablet",
                   "ip_rank": {"192.168.1.60": NETWORK, "192.168.1.61": NETWORK + 1}}]
        self.assertEqual(unknown_devices(stated), [{"ip": "192.168.1.60", "name": "Tablet"}],
                         "an address a device only stated about itself places nobody on the network")


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.entry = SimpleNamespace(entry_id="test", options={}, data={"nodes": records()})
        self.runtime = MagicMock()
        self.runtime.alert_address_change.return_value = False
        self.entry.runtime_data = self.runtime
        self.enterContext(patch.object(addresses, "address_store", return_value=AsyncMock()))
        self.monitor = AddressMonitor(MagicMock(), self.entry)
        self.monitor.networks = (LAN,)

    def change(self, key, before, after, state, listed=None):
        record = next(record for record in self.entry.data["nodes"] if record["node_id"] == key)
        return self.monitor._address_change(record, state, before, after, ["dhcp"], {SWITCH: 3}, 100.0, "stamp", listed)

    async def test_where_the_list_of_the_router_is_read_the_plan_says_it_and_no_change_is_kept(self):
        for listed in (Reservations("tplink_router", 1.0, {}), Reservations("tplink_router", 1.0, {mac(1): ("192.168.1.61", "")})):
            state = {}
            self.change(NAS, "192.168.1.57", "192.168.1.61", state, listed)
            self.assertNotIn("fixed_change", state)
        state = {}
        self.change(CAMERA, "192.168.1.120", "192.168.1.61", state, Reservations("tplink_router", 1.0, {}))
        self.assertIn("fixed_change", state, "an address set on the equipment is known to no router")

    async def test_a_reading_uses_the_list_of_the_router_for_every_record(self):
        """The trackers of one record say nothing of how the next one gets its address."""
        nodes = [{**record, "device_id": None} for record in self.entry.data["nodes"]]
        self.entry.data = {"nodes": nodes}
        kept = Reservations("tplink_router", 1.0, {mac(1): ("192.168.1.57", "")})
        self.monitor.reservations = {ROUTER: kept}
        self.runtime.listed_reservations.side_effect = lambda records: {record["node_id"]: kept for record in records}
        change = {"at": 1.0, "before": "a", "after": "b"}
        self.monitor.nodes = {key: {"fixed_change": dict(change)} for key in (PRINTER, NAS, CAMERA)}
        rows = [{"node": key, "key": key, "policy": "supervise", "trackers": ["device_tracker.synthetic"], "macs": [], "ips": [], "reports": [], "sources": []}
                for key in (PRINTER, NAS, CAMERA)]
        with patch.object(addresses, "listed_tracker", return_value={}) as listed, patch.object(self.monitor, "_identity", return_value=None), \
                patch.object(self.monitor, "_announced", return_value=[]), patch.object(self.monitor, "_findings", return_value=self.monitor.findings):
            self.monitor._apply(rows, {}, 100.0, "stamp")
            self.assertEqual(listed.call_count, 3)
        self.assertEqual([key for key, state in self.monitor.nodes.items() if "fixed_change" in state], [CAMERA],
                         "the router says the others itself; an address set on the equipment is the administrator's word")

    async def test_a_fixed_address_that_changes_stays_to_review_until_it_comes_back_or_is_acknowledged(self):
        state = {}
        self.change(NAS, "192.168.1.57", "192.168.1.61", state)
        self.assertEqual(state["fixed_change"], {"at": 100.0, "before": "192.168.1.57", "after": "192.168.1.61"})
        self.change(NAS, "192.168.1.61", "192.168.1.62", state)
        self.assertEqual(state["fixed_change"]["before"], "192.168.1.57", "the address it should have had is kept")
        self.change(NAS, "192.168.1.62", "192.168.1.57", state)
        self.assertNotIn("fixed_change", state, "an address that came back has not changed")
        dynamic = {}
        self.change(PRINTER, "192.168.1.88", "192.168.1.89", dynamic)
        self.assertEqual(dynamic, {}, "a dynamic address is free to change")
        self.monitor.nodes = {NAS: {"fixed_change": {"at": 1.0, "before": "a", "after": "b"},
                                    "backbone_change": {"at": 1.0, "before": "a", "after": "b"}}}
        before = self.monitor.readings
        self.assertEqual(await self.monitor.acknowledge_changes([NAS, PRINTER]), 1)
        self.assertEqual(self.monitor.nodes[NAS], {}, "one acknowledgement takes the change out of To do and out of the plan")
        self.assertEqual(self.monitor.readings, before + 1)
        self.runtime.request_refresh.assert_called_once_with(None)
        self.assertEqual(await self.monitor.acknowledge_changes([NAS]), 0, "nothing is left to acknowledge")

    async def test_the_alert_adds_how_to_fix_a_movable_backbone_address(self):
        self.change(SWITCH, "192.168.1.3", "192.168.1.60", {})
        self.assertFalse(self.runtime.alert_address_change.call_args.args[5], "an address set on the equipment is not handed out")
        self.entry.data = {"nodes": records(SWITCH={"ip_assignment": None})}
        self.change(SWITCH, "192.168.1.3", "192.168.1.60", {})
        self.assertTrue(self.runtime.alert_address_change.call_args.args[5])
        self.change(SWITCH, "192.168.1.3", "192.168.1.20", {})
        self.assertFalse(self.runtime.alert_address_change.call_args.args[5], "outside the DHCP range nothing hands it out")
        self.entry.data = {"nodes": records(SWITCH={"ip_assignment": None, "mac_addresses": [mac(5), mac(6)]})}
        for address, movable in (("192.168.1.60", False), ("192.168.1.61", True)):
            self.change(SWITCH, "192.168.1.60", address, {}, Reservations("tplink_router", 1.0, {mac(5): ("192.168.1.60", "")}))
            self.assertEqual(self.runtime.alert_address_change.call_args.args[5], movable, "the new address is the one that counts")


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    def runtime(self, nodes):
        with patch("custom_components.ha_network_center.storage.incident_journal.Store"):
            runtime = Runtime(MagicMock(), parse_nodes(nodes), "synthetic-entry", None)
        runtime.address_monitor = SimpleNamespace(entry=SimpleNamespace(data={"nodes": nodes}), networks=(LAN,), readings=1, reservations={}, to_sort=frozenset(),
                                                  unknown=[{"ip": "192.168.1.37", "name": "Tablet"}],
                                                  nodes={NAS: {"fixed_change": {"at": 5.0, "before": "a", "after": "b"}}})
        return runtime

    async def test_the_plans_follow_the_records_and_the_readings(self):
        runtime = self.runtime(records())
        first = runtime._address_plans({})
        self.assertEqual((len(first), first[0]["counts"]["unknown"], first[0]["findings"]["changed"][0]["node_id"]), (1, 1, NAS))
        self.assertIs(runtime._address_plans({}), first, "an unchanged tree and reading are not computed again")
        runtime.address_monitor.readings = 2
        runtime.address_monitor.unknown = []
        self.assertNotIn("unknown", runtime._address_plans({})[0]["counts"])
        runtime.address_monitor.entry.data = {"nodes": records(NAS={"ip_assignment": None})}
        self.assertEqual(runtime._address_plans({})[0]["findings"]["unreserved"], [NAS, PRINTER])
        runtime.address_monitor.readings = 0
        self.assertIsNone(runtime._address_plans({}), "before the first reading nothing is known of the networks")
        runtime.address_monitor = None
        self.assertIsNone(runtime._address_plans({}))

    async def test_the_alert_says_how_to_keep_the_address(self):
        runtime = self.runtime(records())
        runtime.absence_store = AsyncMock(async_delay_save=MagicMock())
        runtime.hass.async_create_task = MagicMock(side_effect=lambda job, *args: job.close())
        runtime.address_alert = {"enabled": True, "target": None}
        self.assertTrue(runtime.alert_address_change(SWITCH, "Switch", "192.168.1.3", "192.168.1.60", 0, True))
        message = next(iter(runtime.pending_notices.values()))["message"]
        self.assertEqual(message, "192.168.1.3 → 192.168.1.60 · The address is in the DHCP range: reserve one on the router so that it stops changing")


class CommandTests(TestCase):
    def setup(self):
        from homeassistant.config_entries import ConfigEntryState

        runtime = SimpleNamespace(update_topology=MagicMock(), observer_id=None, agent_watch=SimpleNamespace(routers_elsewhere=dict))
        self.entry = SimpleNamespace(state=ConfigEntryState.LOADED, runtime_data=runtime, entry_id="entry",
                                     data={"nodes": records(), "observer_node_id": None})
        self.hass = MagicMock()
        self.hass.config_entries.async_entries.return_value = [self.entry]
        self.hass.config_entries.async_update_entry.side_effect = lambda entry, data: setattr(entry, "data", data)
        target = MagicMock()
        target.user.is_admin = True
        return target

    def stored(self, key):
        return next(node for node in self.entry.data["nodes"] if node["node_id"] == key)

    def call(self, target, number, node_id=ROUTER, **message):
        from custom_components.ha_network_center.panel import declaration_commands as commands

        commands.set_address_ranges.__wrapped__(self.hass, target, {
            "id": number, "node_id": node_id, "static_ranges": [], "previous": declared(self.stored(ROUTER)), **message})

    def test_ranges_are_declared_once_validated_and_withdrawn_the_same_way(self):
        target = self.setup()
        self.call(target, 1, dhcp_range=["192.168.1.2", "192.168.1.254"])
        router = self.stored(ROUTER)
        self.assertEqual(router["dhcp_range"], ["192.168.1.2", "192.168.1.254"])
        self.assertNotIn("static_ranges", router)
        target.send_result.assert_called_once_with(1, {"dhcp_range": ["192.168.1.2", "192.168.1.254"], "static_ranges": []})
        self.entry.runtime_data.update_topology.assert_called_once()
        self.call(target, 2, dhcp_range=None)
        self.assertFalse({"dhcp_range", "static_ranges"} & set(self.stored(ROUTER)))

    def test_what_cannot_be_a_range_or_changed_meanwhile_is_refused(self):
        from custom_components.ha_network_center.panel import declaration_commands as commands

        target = self.setup()
        refused = [
            (dict(dhcp_range=["192.168.1.99", "192.168.1.50"]), "invalid_ranges"),
            (dict(dhcp_range=["192.168.1.50", "192.168.1.99"], static_ranges=[["192.168.1.90", "192.168.1.120"]]), "invalid_ranges"),
            (dict(dhcp_range=["1.1.1.1", "1.1.1.9"]), "invalid_ranges"),
            (dict(dhcp_range=None, node_id=SWITCH), "not_found"),
            (dict(dhcp_range=None, node_id=str(UUID(int=99))), "not_found"),
        ]
        # A second router on the network of the first describes no network of its own.
        self.entry.data = {**self.entry.data, "nodes": records(SWITCH={"node_type": "router"})}
        self.entry.runtime_data.address_monitor = SimpleNamespace(networks=(LAN,))
        for number, (message, code) in enumerate(refused):
            with self.subTest(message=message):
                self.call(target, number, **message)
                self.assertEqual(target.send_error.call_args.args[:2], (number, code))
        commands.set_address_ranges.__wrapped__(self.hass, target, {
            "id": 20, "node_id": ROUTER, "dhcp_range": None, "static_ranges": [], "previous": {"dhcp_range": None, "static_ranges": []}})
        self.assertEqual(target.send_error.call_args.args[:2], (20, "settings_changed"))
        self.hass.config_entries.async_update_entry.assert_not_called()

    def test_addresses_are_declared_reserved_in_one_write(self):
        from custom_components.ha_network_center.panel import websocket_api

        target = self.setup()
        self.entry.runtime_data.snapshot = {}
        with patch.object(websocket_api, "record_change"):
            websocket_api.update_nodes.__wrapped__(self.hass, target, {"id": 1, "node_ids": [PRINTER, CAMERA], "ip_assignment": "reserved"})
        self.assertEqual([self.stored(key)["ip_assignment"] for key in (PRINTER, CAMERA)], ["reserved", "reserved"])
        self.assertEqual(self.hass.config_entries.async_update_entry.call_count, 1)
        self.assertEqual(IPv4Address(self.stored(PRINTER)["ip"]), IPv4Address("192.168.1.88"))
