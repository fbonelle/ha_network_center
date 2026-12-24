"""Exercise client identity boundaries and the two kinds of placement."""

from unittest import TestCase
from uuid import UUID

from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.inventory.placement import match_clients, placement_candidates, proposed_record


class PlacementTests(TestCase):
    def setUp(self):
        self.router = {"node_id": str(UUID(int=1)), "name": "Gateway", "node_type": "router"}
        self.client = {"node_id": str(UUID(int=2)), "name": "Client", "ip": "192.0.2.20"}
        self.other = {"node_id": str(UUID(int=3)), "name": "Other", "ip": "192.0.2.21"}

    def test_rows_require_exact_consistent_identity(self):
        rows = match_clients("Header\n02-00-00-00-00-02,192.0.2.20\n0200.0000.0002\n"
                             "02:00:00:00:00:02 192.0.2.21\n192.0.2.21\n192.0.2.20 192.0.2.99\n"
                             "999.0.2.20\n\n",
                             [self.client, self.other], {self.client["node_id"]: {"02:00:00:00:00:02"}})
        self.assertEqual([r["status"] for r in rows], ["unknown","matched","duplicate","ambiguous",
                                                       "matched","ambiguous","unknown"])
        self.assertEqual([r["line"] for r in rows], list(range(1, 8)))
        self.assertEqual(rows[1]["node"], self.client["node_id"])
        self.assertEqual(rows[4]["evidence"], "IP")
        shared = match_clients("192.0.2.20", [self.client, {**self.other, "ip": self.client["ip"]}], {})
        self.assertEqual(shared[0]["status"], "ambiguous")

    def test_address_spellings_and_boundaries(self):
        from custom_components.ha_network_center.inventory.placement import line_addresses, mac_address
        self.assertEqual(mac_address("02-AB-00-00-00-02"), "02:ab:00:00:00:02")
        self.assertEqual(mac_address("02ab.0000.0002"), "02:ab:00:00:00:02")
        # One separator throughout, exact group widths, hexadecimal digits only.
        for word in ["02:ab-00:00:00:02", "2:ab:00:00:00:02", "02:ab:00:00:00:0g", "02ab00000002"]:
            self.assertIsNone(mac_address(word))
        macs, ips = line_addresses("lease 02:ab:00:00:00:02, host 192.0.2.20. ok")
        self.assertEqual((macs, ips), ({"02:ab:00:00:00:02"}, {"192.0.2.20"}))
        # Addresses glued to other text, ports, versions and leading zeros are not addresses.
        self.assertEqual(line_addresses("x02:ab:00:00:00:02 192.0.2.20:8080 v1.2.3.4.5 192.0.2.020"), (set(), set()))

    def test_network_membership_is_not_a_physical_edge(self):
        logical = proposed_record(self.client, self.router, "network")
        graph = parse_nodes([self.router, logical])
        self.assertIsNone(graph.nodes[UUID(logical["node_id"])].parent_id)
        physical = proposed_record(logical, self.router, "wired")
        self.assertNotIn("assigned_router_id", physical)
        self.assertTrue(physical["link_confirmed"])
        # Accepting an unknown access point concerns network members only: a physical parent clears it.
        accepted = {**logical, "access_point_unknown": True}
        self.assertTrue(proposed_record(accepted, self.router, "network")["access_point_unknown"])
        self.assertNotIn("access_point_unknown", proposed_record(accepted, self.router, "wired"))
        self.assertEqual(proposed_record(physical, self.router, "network")["assigned_router_id"], self.router["node_id"])
        for dest in [self.client, {**self.router, "node_type":"switch"}]:
            with self.assertRaises(ValueError):
                proposed_record(self.client, dest, "wifi")
        with self.assertRaises(ValueError):
            proposed_record(self.router, self.other, "network")
        with self.assertRaises(ValueError):
            parse_nodes([logical])
        with self.assertRaises(ValueError):
            proposed_record(self.client, self.router, "bridge")


class CandidateTests(TestCase):
    """Which matched rows a placement would change, and why the others are refused."""

    ROUTER, AP, SWITCH, PHONE, PRINTER = (str(UUID(int=n)) for n in range(1, 6))

    def records(self):
        return {
            self.ROUTER: {"node_id": self.ROUTER, "name": "Router", "node_type": "router", "is_root": True},
            self.AP: {"node_id": self.AP, "name": "AP", "node_type": "access_point", "parent_id": self.ROUTER, "link": "wired"},
            self.SWITCH: {"node_id": self.SWITCH, "name": "Switch", "node_type": "switch", "parent_id": self.ROUTER, "link": "wired"},
            self.PHONE: {"node_id": self.PHONE, "name": "Phone", "assigned_router_id": self.ROUTER, "link": "wifi"},
            self.PRINTER: {"node_id": self.PRINTER, "name": "Printer", "parent_id": self.AP, "link": "wifi", "link_confirmed": True},
        }

    def rows(self, *keys):
        return [{"node": key, "line": index, "status": "matched", "evidence": "—"} for index, key in enumerate(keys, 1)]

    def test_matched_client_moves_under_the_access_point(self):
        records = self.records()
        rows = self.rows(self.PHONE)
        changed = placement_candidates(rows, records, records[self.AP], "wifi", parse_nodes(records.values()))
        self.assertEqual(set(changed), {self.PHONE})
        self.assertEqual(changed[self.PHONE]["parent_id"], self.AP)
        self.assertEqual((rows[0]["before"], rows[0]["before_mode"]), (self.ROUTER, "network"))
        # What the window shows and sends back with the write: a member of the router's network declared on Wi-Fi.
        self.assertEqual(rows[0]["seen"], {"parent_id": None, "link": "wifi", "router_id": self.ROUTER})

    def test_a_row_tells_the_router_network_its_record_is_declared_on(self):
        from types import SimpleNamespace

        from custom_components.ha_network_center.runtime.node_rows import NodeRows
        topology = parse_nodes(self.records().values())
        rows = SimpleNamespace(_ports=None, _path_rates=None, link_quality=None)
        self.assertEqual(NodeRows._declared_payload(rows, topology.nodes[UUID(self.PHONE)]), {"assigned_router_id": self.ROUTER})
        self.assertEqual(NodeRows._declared_payload(rows, topology.nodes[UUID(self.PRINTER)]), {},
                         "a record under a parent is on no router's network alone")

    def test_an_ancestor_of_the_destination_is_refused(self):
        records = self.records()
        rows = self.rows(self.ROUTER)
        self.assertEqual(placement_candidates(rows, records, records[self.AP], "wifi", parse_nodes(records.values())), {})
        self.assertEqual(rows[0]["status"], "invalid")

    def test_infrastructure_cannot_become_a_network_member(self):
        records = self.records()
        rows = self.rows(self.AP)
        self.assertEqual(placement_candidates(rows, records, records[self.ROUTER], "network", parse_nodes(records.values())), {})
        self.assertEqual(rows[0]["status"], "invalid")

    def test_unchanged_and_unmatched_rows(self):
        records = self.records()
        rows = [*self.rows(self.PRINTER), {"node": None, "line": 2, "status": "unmatched", "evidence": "—"}]
        self.assertEqual(placement_candidates(rows, records, records[self.AP], "wifi", parse_nodes(records.values())), {})
        self.assertEqual([row["status"] for row in rows], ["unchanged", "unmatched"])
