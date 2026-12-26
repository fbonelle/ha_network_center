"""Where the networks of the agents lie, two of the same addresses included."""

from __future__ import annotations

from ipaddress import ip_address, ip_network
from unittest import TestCase
from uuid import UUID

from custom_components.ha_network_center.agents.messages import AgentNetwork
from custom_components.ha_network_center.agents.places import MAX_NETWORKS_LEFT, Place, network_key, networks_left, place, with_network_left, without_networks_of
from custom_components.ha_network_center.model.models import Node
from tests.agents.bench import BOX, OFFICE, PHONE, PRINTER

HOME, OTHER = UUID(int=1), UUID(int=2)
LAN = ip_network("192.168.7.0/24")


def network(addresses="192.168.7.0/24", router="192.168.7.1", router_mac=BOX):
    return AgentNetwork("eth0", ip_network(addresses), "192.168.7.5", "02:00:5e:00:aa:01", router, router_mac)


def router(node_id=HOME, **fields):
    return Node(node_id, "Demo router", node_type="router", **fields)


class Places(TestCase):
    def where(self, stood=None, nodes=(), host=(LAN,), neighbours=None, left=()):
        return place(OFFICE, stood or network(), nodes, host, {} if neighbours is None else neighbours, left)

    def test_before_the_networks_of_home_assistant_are_known_nothing_is_another_one(self):
        self.assertEqual(self.where(host=()), Place())

    def test_the_network_of_home_assistant_is_no_question(self):
        self.assertEqual(self.where(), Place(), "the same addresses, and nothing that says otherwise")
        self.assertEqual(self.where(neighbours={"192.168.7.1": BOX}), Place())
        self.assertEqual(self.where(nodes=[router(ip=ip_address("192.168.7.1"))]), Place(router_id=str(HOME)))
        self.assertEqual(self.where(nodes=[router(mac_addresses=(BOX,))]), Place(router_id=str(HOME)))

    def test_the_same_addresses_behind_another_router_are_another_network(self):
        seen = {"192.168.7.1": PHONE}
        self.assertEqual(self.where(neighbours=seen), Place(BOX, None, True))
        nodes = [router(mac_addresses=(PHONE,), ip=ip_address("192.168.7.1"))]
        self.assertEqual(self.where(nodes=nodes, neighbours=seen), Place(BOX, None, True), "its address is that of the router of here")
        nodes.append(router(OTHER, mac_addresses=(BOX,)))
        self.assertEqual(self.where(nodes=nodes, neighbours=seen), Place(str(OTHER), str(OTHER)))

    def test_other_addresses_are_another_network(self):
        stood = network("10.30.0.0/24", "10.30.0.1")
        self.assertEqual(self.where(stood), Place(BOX, None, True))
        self.assertEqual(self.where(stood, left=[BOX]), Place(BOX), "nobody knows, and nobody is asked again")
        self.assertEqual(self.where(stood, nodes=[Node(HOME, "Demo switch", node_type="switch", mac_addresses=(BOX,))]), Place(BOX, None, True),
                         "only a router or a gateway owns a network")
        self.assertEqual(self.where(stood, nodes=[router(mac_addresses=(BOX,)), router(OTHER, mac_addresses=(BOX, PRINTER))]), Place(BOX, None, True),
                         "two records of one address name nobody")

    def test_a_router_without_a_mac_address_is_known_by_the_network_it_declares(self):
        stood = network("10.30.0.0/24", None, None)
        self.assertEqual(self.where(stood), Place(f"{OFFICE}/10.30.0.0/24", None, True))
        self.assertEqual(self.where(stood, nodes=[router(lan_subnets="10.31.0.0/24 10.30.0.0/24")]), Place(str(HOME), str(HOME)))
        named = network("10.30.0.0/24", "10.30.0.1")
        self.assertEqual(self.where(named, nodes=[router(lan_subnets="10.30.0.0/24")]), Place(BOX, None, True),
                         "a network of the same addresses may stand behind another router")

    def test_the_networks_nobody_knows_are_kept_and_bounded(self):
        for stored in (None, "x", 3, {}, [3, None]):
            self.assertEqual(networks_left({"agent_networks_left": stored}), [], stored)
        options = {"other": 1}
        for index in range(MAX_NETWORKS_LEFT + 3):
            options = with_network_left(options, network_key(OFFICE, network(f"10.{index}.0.0/24", None, None)))
        kept = options["agent_networks_left"]
        self.assertEqual((len(kept), kept[0], options["other"]), (MAX_NETWORKS_LEFT, f"{OFFICE}/10.3.0.0/24", 1))
        self.assertEqual(with_network_left(options, kept[0])["agent_networks_left"][-1], kept[0], "one told again is the latest")

    def test_a_removed_agent_takes_along_the_networks_its_identifier_names(self):
        options = {"other": 1, "agent_networks_left": [BOX, f"{OFFICE}/10.3.0.0/24"]}
        self.assertEqual(without_networks_of(options, OFFICE), {"other": 1, "agent_networks_left": [BOX]})
        self.assertEqual(without_networks_of({"other": 1, "agent_networks_left": [f"{OFFICE}/10.3.0.0/24"]}, OFFICE), {"other": 1})
