"""The host, as its kernel describes it: which networks count, and who answered on them."""

from __future__ import annotations

import socket
import unittest
from typing import Any
from unittest import mock

from hnc_agent.core import host
from hnc_agent.core.host import Neighbour, describe, neighbours, read_host, read_neighbours

ETH, WLAN = "02:00:5e:00:aa:01", "02:00:5e:00:ff:01"
LINKS = [{"index": 1, "ifname": "lo", "address": "00:00:00:00:00:00"}, {"index": 2, "ifname": "eth0", "address": ETH.upper()},
         {"index": 3, "ifname": "docker0", "address": "02:00:5e:00:cc:01"}, {"index": 4, "ifname": "wlan0", "address": WLAN}, {"index": 5, "ifname": "tun0"}]
ADDRESSES = [{"index": 1, "address": "127.0.0.1", "prefixlen": 8}, {"index": 2, "address": "192.168.1.5", "prefixlen": 24},
             {"index": 3, "address": "172.17.0.1", "prefixlen": 16}, {"index": 5, "address": "10.8.0.2", "prefixlen": 32}]
ROUTES = [{"oif": 2, "gateway": "192.168.1.1"}]
KNOWN = [{"dst": "192.168.1.1", "lladdr": "02:00:5E:00:BB:01"}]


class Described(unittest.TestCase):
    def test_the_private_networks_of_the_host_and_their_routers(self) -> None:
        found = describe(LINKS, ADDRESSES, ROUTES, KNOWN)
        self.assertEqual((found.uplink, found.uplink_mac), ("eth0", ETH))
        self.assertEqual([(item.interface, item.mac, str(item.address), item.router, item.router_mac) for item in found.networks],
                         [("eth0", ETH, "192.168.1.5/24", "192.168.1.1", "02:00:5e:00:bb:01")], "neither containers, nor a tunnel, nor the host itself")
        self.assertEqual(found.addressed, {"eth0", "tun0"}, "a card that carries an address carries a network")
        network = found.holds("192.168.1.77")
        self.assertIs(network, found.networks[0])
        for outside in ("192.168.2.7", "8.8.8.8", "", "printer", "fd00::1"):
            self.assertIsNone(found.holds(outside))

    def test_what_the_kernel_does_not_say_is_left_out(self) -> None:
        nothing = describe([], [], [], [])
        self.assertEqual((nothing.uplink, nothing.uplink_mac, nothing.networks, nothing.addressed), (None, None, (), frozenset()))
        without_route = describe(LINKS, ADDRESSES, [], [])
        self.assertEqual((without_route.uplink, without_route.networks[0].router, without_route.networks[0].router_mac), ("eth0", None, None))
        odd = describe(LINKS, [{"index": 2}, {"index": 2, "address": "x", "prefixlen": 24}, {"index": 9, "address": "192.168.1.9", "prefixlen": 24}], ROUTES, [])
        self.assertEqual((odd.uplink, odd.networks), ("eth0", ()))

    def test_a_router_outside_the_network_is_not_its_router(self) -> None:
        found = describe(LINKS, ADDRESSES, [{"oif": 2, "gateway": "10.1.1.1"}], [])
        self.assertIsNone(found.networks[0].router)

    def test_a_network_set_too_wide_holds_nothing_of_the_internet(self) -> None:
        found = describe(LINKS, [{"index": 2, "address": "192.168.1.5", "prefixlen": 8}], [{"oif": 2, "gateway": "192.1.1.1"}], [])
        self.assertIsNone(found.networks[0].router, "a router that is not private is asked nothing")
        self.assertEqual([found.holds(ip) is not None for ip in ("192.168.200.7", "192.0.2.7", "192.1.1.1")], [True, False, False])

    def test_a_public_address_makes_no_network(self) -> None:
        found = describe(LINKS, [{"index": 2, "address": "203.0.113.5", "prefixlen": 24}], ROUTES, [])
        self.assertEqual((found.networks, found.addressed), ((), frozenset({"eth0"})))


class Neighbours(unittest.TestCase):
    def test_only_a_device_the_kernel_resolved_is_a_neighbour(self) -> None:
        def entry(**changed: Any) -> dict[str, Any]:
            return {"dst": "192.168.1.10", "lladdr": "02:00:5E:00:00:10", "state": 0x02, "cacheinfo": {"ndm_confirmed": 250}, **changed}

        self.assertEqual(neighbours([entry()]), [Neighbour("02:00:5e:00:00:10", "192.168.1.10", 2.5)])
        self.assertEqual(neighbours([entry(cacheinfo=None)])[0].age, 0.0)
        for state in (0x04, 0x08, 0x10):
            self.assertEqual(len(neighbours([entry(state=state)])), 1)
        for changed in ({"state": 0x20}, {"state": 0x01}, {"state": 0x40}, {"state": None}, {"lladdr": None}, {"lladdr": "00:00:00:00:00:00"},
                        {"lladdr": "01:00:5e:00:00:16"}, {"lladdr": "ff:ff:ff:ff:ff:ff"}, {"lladdr": "x"}, {"dst": None}):
            with self.subTest(changed=changed):
                self.assertEqual(neighbours([entry(**changed)]), [])


class ForReal(unittest.IsolatedAsyncioTestCase):
    async def test_this_kernel_is_read(self) -> None:
        # Whatever this machine is: its answers are read without failing, and the loopback never counts.
        found = await read_host()
        self.assertNotIn("lo", found.addressed)
        self.assertTrue(all(isinstance(item, Neighbour) for item in await read_neighbours()))

    async def test_the_messages_of_the_kernel_become_what_describe_reads(self) -> None:
        class Message(dict[str, Any]):
            def get_attr(self, name: str) -> Any:
                return dict(self["attrs"]).get(name)

        class Kernel:
            def __enter__(self) -> Kernel:
                return self

            def __exit__(self, *_exc: object) -> None:
                return None

            def get_links(self) -> list[Message]:
                return [Message(index=2, attrs=[("IFLA_IFNAME", "eth0"), ("IFLA_ADDRESS", ETH)])]

            def get_addr(self, family: int) -> list[Message]:
                assert family == socket.AF_INET
                return [Message(index=2, prefixlen=24, attrs=[("IFA_ADDRESS", "192.168.1.1"), ("IFA_LOCAL", "192.168.1.5")])]

            def get_default_routes(self, family: int) -> list[Message]:
                return [Message(attrs=[("RTA_GATEWAY", "192.168.1.1"), ("RTA_OIF", 2)])]

            def get_neighbours(self, family: int) -> list[Message]:
                return [Message(ifindex=2, state=0x02, attrs=[("NDA_DST", "192.168.1.1"), ("NDA_LLADDR", "02:00:5e:00:bb:01"), ("NDA_CACHEINFO", {"ndm_confirmed": 100})]),
                        Message(ifindex=2, state=0x20, attrs=[("NDA_DST", "192.168.1.9")])]

        with mock.patch.object(host, "IPRoute", Kernel):
            found, around = await read_host(), await read_neighbours()
        self.assertEqual([(str(item.address), item.router_mac) for item in found.networks], [("192.168.1.5/24", "02:00:5e:00:bb:01")])
        self.assertEqual(around, [Neighbour("02:00:5e:00:bb:01", "192.168.1.1", 1.0)])
