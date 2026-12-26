"""The networks of the host from one reading to the next: what moved, and which networks it left."""

from __future__ import annotations

import dataclasses
import unittest
from ipaddress import IPv4Interface, IPv4Network

from harness import HOST
from hnc_agent.core.host import Host, Network
from hnc_agent.core.networks import Change, Networks

HOME, OTHER = "02:00:5e:00:bb:01", "02:00:5e:00:bb:09"
LAN = IPv4Network("192.168.1.0/24")


def on(*networks: tuple[str, str | None], interface: str = "eth0") -> Host:
    """A host on some networks, each its address with the MAC address of its router."""
    return dataclasses.replace(HOST, networks=tuple(Network(interface, HOST.networks[0].mac, IPv4Interface(address), None, router) for address, router in networks))


class Moves(unittest.TestCase):
    def readings(self, *hosts: Host) -> list[Change]:
        networks = Networks()
        return [networks.read(host) for host in hosts]

    def test_the_same_networks_are_no_change_and_a_router_heard_at_last_neither(self) -> None:
        first, again, heard, silent, back = self.readings(on(("192.168.1.5/24", None)), on(("192.168.1.5/24", None)), on(("192.168.1.5/24", HOME)),
                                                          on(("192.168.1.5/24", None)), on(("192.168.1.5/24", HOME)))
        self.assertEqual((first.moved, first.kept), (True, None), "the first reading")
        self.assertEqual({again, heard, silent, back}, {Change(False)})

    def test_the_same_addresses_behind_another_router_are_another_network(self) -> None:
        self.assertEqual(self.readings(on(("192.168.1.5/24", HOME)), on(("192.168.1.5/24", OTHER)))[1], Change(True, ()))
        # Its cable was out meanwhile, and its new router was not heard at once.
        moves = self.readings(on(("192.168.1.5/24", HOME)), on(), on(("192.168.1.5/24", None)), on(("192.168.1.5/24", OTHER)))
        self.assertEqual(moves[1:], [Change(True), Change(True), Change(True, ())])
        moves = self.readings(on(("192.168.1.5/24", HOME)), on(), on(("192.168.1.5/24", HOME)))
        self.assertEqual(moves[1:], [Change(True), Change(True)], "back where it was, it left nothing")

    def test_a_network_that_joins_or_goes(self) -> None:
        joined, gone = self.readings(on(("192.168.1.5/24", HOME)), on(("192.168.1.5/24", HOME), ("10.0.0.5/29", OTHER)), on(("192.168.1.5/24", HOME)))[1:]
        self.assertEqual((joined, gone), (Change(True), Change(True, (LAN,))))
        self.assertEqual(self.readings(on(("192.168.1.5/24", HOME)), on(("10.0.0.5/29", OTHER)))[1], Change(True, ()))

    def test_another_address_or_interface_on_the_same_network_leaves_none(self) -> None:
        self.assertEqual(self.readings(on(("192.168.1.5/24", HOME)), on(("192.168.1.9/24", HOME)))[1], Change(True))
        self.assertEqual(self.readings(on(("192.168.1.5/24", HOME)), on(("192.168.1.5/24", HOME), interface="wlan0"))[1], Change(True))


if __name__ == "__main__":
    unittest.main()
