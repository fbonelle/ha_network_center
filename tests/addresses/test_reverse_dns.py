"""The reverse DNS probe: the question it sends, the names it keeps, who it asks and how often."""
import asyncio
import struct
import unittest
from ipaddress import IPv4Network
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.addresses import monitor as addresses, reverse_dns
from custom_components.ha_network_center.addresses.monitor import AddressMonitor
from custom_components.ha_network_center.const import NETWORK_CONTROLS, REVERSE_DNS
from custom_components.ha_network_center.sources.infrastructure import _lease_name_servers
from custom_components.ha_network_center.addresses.reverse_dns import (
    MAX_PER_READING, answer, is_private, private_resolver, question, reverse_name, reverse_names, usable_name,
)


def published(mock, field):
    """The last value the runtime was asked to publish for one snapshot field (``publish_fields``)."""
    return [call.kwargs[field] for call in mock.call_args_list if field in call.kwargs][-1]

MAC = "02:00:00:00:00:01"
ADDRESS = "192.168.1.41"


def name_bytes(name):
    return b"".join(bytes([len(label)]) + label.encode() for label in name.split(".")) + b"\x00"


def reply(query_id, name="laptop.lan", flags=0x8180, kind=12, compressed=True):
    """A reply to the question for ADDRESS: one answer, its owner name compressed as servers write it."""
    asked = question(ADDRESS, query_id)[12:]
    owner = b"\xc0\x0c" if compressed else name_bytes("41.1.168.192.in-addr.arpa")
    data = name_bytes(name)
    return (struct.pack("!HHHHHH", query_id, flags, 1, 1, 0, 0) + asked + owner
            + struct.pack("!HHIH", kind, 1, 300, len(data)) + data)


class PacketTests(TestCase):
    def test_the_question_is_one_ptr_for_the_reversed_address_and_asks_for_no_recursion(self):
        packet = question(ADDRESS, 0x1234)
        self.assertEqual(struct.unpack("!HHHHHH", packet[:12]), (0x1234, 0x0000, 1, 0, 0, 0),
                         "the server answers from what it knows itself and passes the question to nobody")
        self.assertEqual(packet[12:], name_bytes("41.1.168.192.in-addr.arpa") + struct.pack("!HH", 12, 1))

    def test_a_reply_gives_its_name_only_for_the_question_asked(self):
        self.assertEqual(answer(reply(7), 7), "laptop.lan")
        self.assertEqual(answer(reply(7, compressed=False), 7), "laptop.lan")
        self.assertIsNone(answer(reply(8), 7), "another question's reply is not listened to")
        self.assertIsNone(answer(reply(7, flags=0x8183), 7), "a name that does not exist gives nothing")
        self.assertIsNone(answer(reply(7, flags=0x0100), 7), "a question is not a reply")
        self.assertIsNone(answer(reply(7, kind=5), 7), "only a PTR answer names the address")
        self.assertIsNone(answer(reply(7)[:-4], 7))
        self.assertIsNone(answer(b"\x00\x07", 7))
        # A pointer that points to itself ends the reading instead of looping.
        loop = struct.pack("!HHHHHH", 7, 0x8180, 0, 1, 0, 0) + b"\xc0\x0c" + struct.pack("!HHIH", 12, 1, 0, 2) + b"\xc0\x0c"
        self.assertIsNone(answer(loop, 7))

    def test_names_that_say_nothing_are_set_aside(self):
        kept = {"laptop.lan.": "laptop", "Living-Room-TV.home.arpa": "Living-Room-TV", "nas": "nas", "printer2.lan": "printer2",
                "esp_kitchen.local": "esp_kitchen", "host12.lan": "host12"}
        for name, expected in kept.items():
            self.assertEqual(usable_name(name, ADDRESS), expected, name)
        dropped = [None, "", "192-168-1-41.lan", "ip-192-168-1-41.eu.compute.internal", "41.1.168.192.in-addr.arpa", "41-1-168-192.lan",
                   "localhost", "unknown.lan", "02-00-00-00-00-01.lan", "host41.lan", "client-41", "41", "bad name.lan", "é.lan",
                   "-edge.lan", "x" * 64 + ".lan"]
        for name in dropped:
            self.assertIsNone(usable_name(name, ADDRESS), name)

    def test_only_a_private_server_on_the_hosts_own_network_is_asked(self):
        networks = (IPv4Network("192.168.1.0/24"),)
        self.assertEqual(private_resolver(["1.1.1.1", "192.168.1.1"], networks), "192.168.1.1", "a public name server is passed over")
        self.assertEqual(private_resolver(["192.168.9.1", None, "192.168.1.254"], networks), "192.168.1.254",
                         "a private server on another network is not on the host's own")
        self.assertIsNone(private_resolver(["8.8.8.8", "not-an-address", None], networks))
        self.assertIsNone(private_resolver(["192.168.1.1"], ()))
        self.assertEqual([is_private(value) for value in ("10.0.0.1", "172.31.0.1", "172.32.0.1", "100.64.0.1", "bad")],
                         [True, True, False, False, False])
        self.assertEqual(_lease_name_servers({"domain_name_servers": Obj(value="192.168.1.1 bad 1.1.1.1")}), ["192.168.1.1", "1.1.1.1"])
        self.assertEqual(_lease_name_servers({}), [])
        self.assertIs(NETWORK_CONTROLS[REVERSE_DNS], False, "the probe is off unless an administrator turns it on")


class QuestionTests(unittest.IsolatedAsyncioTestCase):
    """The probe against a name server of this test, on the loopback address."""

    async def server(self, respond):
        received = []

        class Server(asyncio.DatagramProtocol):
            def connection_made(self, transport):
                self.transport = transport

            def datagram_received(self, data, addr):
                received.append(data)
                if (packet := respond(data)) is not None:
                    self.transport.sendto(packet, addr)

        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(Server, local_addr=("127.0.0.1", 0))
        self.addCleanup(transport.close)
        self.enterContext(patch.object(reverse_dns, "DNS_PORT", transport.get_extra_info("sockname")[1]))
        return received

    async def test_one_question_one_name(self):
        received = await self.server(lambda data: reply(struct.unpack("!H", data[:2])[0]))
        self.assertEqual(await reverse_name("127.0.0.1", ADDRESS), ("laptop", True))
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0][12:], question(ADDRESS, 0)[12:])

    async def test_a_reply_to_another_question_and_a_silent_server_give_nothing(self):
        await self.server(lambda data: reply((struct.unpack("!H", data[:2])[0] + 1) % 0x10000))
        with patch.object(reverse_dns, "TIMEOUT_SECONDS", 0.05):
            self.assertEqual(await reverse_name("127.0.0.1", ADDRESS), (None, False))

    async def test_a_name_that_only_rewrites_the_address_counts_as_an_answer_without_a_name(self):
        await self.server(lambda data: reply(struct.unpack("!H", data[:2])[0], "192-168-1-41.lan"))
        self.assertEqual(await reverse_name("127.0.0.1", ADDRESS), (None, True))

    async def test_a_silent_server_is_left_alone_and_a_reading_asks_fifty_names_at_most(self):
        with patch.object(reverse_dns, "reverse_name", AsyncMock(return_value=(None, False))) as asked:
            found, sent = await reverse_names("192.168.1.1", [(str(n), ADDRESS) for n in range(10)])
        self.assertEqual((sent, asked.await_count, found), (3, 3, {"0": None, "1": None, "2": None}))
        with patch.object(reverse_dns, "reverse_name", AsyncMock(return_value=("laptop", True))) as asked:
            found, sent = await reverse_names("192.168.1.1", [(str(n), ADDRESS) for n in range(MAX_PER_READING + 20)])
        self.assertEqual((sent, asked.await_count, len(found)), (MAX_PER_READING, MAX_PER_READING, MAX_PER_READING))


class MonitorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.anonymous, self.sourced, self.named, self.ignored, self.public = (str(UUID(int=n)) for n in range(1, 6))
        self.entry = Obj(entry_id="test", options={REVERSE_DNS: True}, data={"nodes": [
            {"node_id": self.anonymous, "name": MAC, "ip": "192.168.1.41"},
            {"node_id": self.sourced, "name": "02:00:00:00:00:02", "ip": "192.168.1.42"},
            {"node_id": self.named, "name": "Printer", "ip": "192.168.1.43"},
            {"node_id": self.ignored, "name": "02:00:00:00:00:04", "ip": "192.168.1.44", "inventory_hidden": True},
            {"node_id": self.public, "name": "02:00:00:00:00:05", "ip": "203.0.113.5"}]})
        self.runtime = MagicMock()
        self.entry.runtime_data = self.runtime
        self.enterContext(patch.object(addresses, "address_store", return_value=AsyncMock()))
        self.monitor = AddressMonitor(MagicMock(), self.entry)
        self.monitor.networks = (IPv4Network("192.168.1.0/24"),)
        self.monitor.nodes = {key: {} for key in (self.anonymous, self.sourced, self.named, self.ignored, self.public)}
        self.monitor.nodes[self.sourced]["hostname"] = "camera"
        self.host = self.enterContext(patch("custom_components.ha_network_center.sources.infrastructure.host_network",
                                            AsyncMock(return_value={"gateway": "192.168.1.1", "name_servers": ["1.1.1.1"]})))
        self.asked = self.enterContext(patch.object(addresses, "reverse_names", AsyncMock(
            side_effect=lambda resolver, waiting: ({key: "laptop" for key, _ in waiting}, len(waiting)))))

    def published(self):
        return published(self.runtime.publish_fields, "reverse_dns")

    async def test_only_anonymous_records_at_a_private_address_are_asked_once_per_cycle(self):
        self.assertTrue(await self.monitor._ask_names(1000.0))
        self.asked.assert_awaited_once_with("192.168.1.1", [(self.anonymous, "192.168.1.41")])
        self.host.assert_awaited_once_with(name_servers=True)
        self.assertEqual(self.monitor.nodes[self.anonymous], {"reverse_at": 1000.0, "reverse_name": "laptop"})
        self.assertEqual(self.published(), {"state": "ok", "proposed": 1, "unnamed": 2, "asked": 1, "named": 1, "at": 1000.0},
                         "the address of the server asked is not published; two records still carry their MAC address as a name")
        self.assertFalse(await self.monitor._ask_names(1000.0 + 86400 - 1))
        self.assertEqual(self.asked.await_args.args[1], [], "an equipment is asked about once per cycle, a day by default")
        self.assertEqual(self.host.await_count, 1, "the name server is looked up only when there is a question")
        self.asked.side_effect = lambda resolver, waiting: ({key: None for key, _ in waiting}, len(waiting))
        self.assertTrue(await self.monitor._ask_names(1000.0 + 86400), "a name that went away is no longer proposed")
        self.assertNotIn("reverse_name", self.monitor.nodes[self.anonymous])
        self.assertEqual(self.published(), {"state": "ok", "proposed": 0, "unnamed": 2, "asked": 1, "named": 0, "at": 1000.0 + 86400})

    async def test_a_name_from_a_source_or_from_the_administrator_ends_the_proposal(self):
        await self.monitor._ask_names(1000.0)
        self.monitor.nodes[self.anonymous]["hostname"] = "from-dhcp"
        self.assertTrue(await self.monitor._ask_names(2000.0))
        self.assertNotIn("reverse_name", self.monitor.nodes[self.anonymous], "a host name a source reports always wins")

    async def test_without_a_private_name_server_nothing_is_sent(self):
        self.host.return_value = {"gateway": "203.0.113.1", "name_servers": ["1.1.1.1", "192.168.9.1"]}
        self.assertFalse(await self.monitor._ask_names(1000.0))
        self.asked.assert_not_awaited()
        self.assertEqual(self.published(), {"state": "unavailable"})
        self.assertNotIn("reverse_at", self.monitor.nodes[self.anonymous], "an unasked equipment waits for the next reading")
        self.entry.options = {REVERSE_DNS: True, "disabled_network_sources": ["network_manager"]}
        self.host.reset_mock()
        await self.monitor._ask_names(2000.0)
        self.host.assert_not_awaited()

    async def test_turned_off_the_probe_sends_nothing_and_keeps_nothing(self):
        await self.monitor._ask_names(1000.0)
        self.asked.reset_mock()
        self.entry.options = {}
        self.assertTrue(await self.monitor._ask_names(2000.0))
        self.asked.assert_not_awaited()
        self.assertEqual(self.monitor.nodes[self.anonymous], {})
        self.assertEqual(self.published(), {"state": "off"})
        self.assertFalse(await self.monitor._ask_names(3000.0))

    async def test_the_counts_are_logged_without_a_name_or_an_address(self):
        with self.assertLogs("custom_components.ha_network_center.addresses.monitor", "INFO") as logs:
            await self.monitor._ask_names(1000.0)
        text = "".join(logs.output)
        self.assertIn("questions=1, names=1", text)
        self.assertFalse(any(private in text for private in ("192.168", "laptop", MAC)))


class PayloadTests(TestCase):
    def test_a_reverse_name_is_proposed_with_its_origin_unless_a_source_names_the_equipment(self):
        from custom_components.ha_network_center.runtime.coordinator import Runtime
        from custom_components.ha_network_center.model.models import Node

        key = UUID(int=1)

        def payload(seen, name=MAC):
            target = Obj(address_monitor=Obj(nodes={str(key): seen}, networks=()), identity_profiles={}, _unseen_router=lambda node, router: None)
            return Runtime._address_payload(target, Node(node_id=key, name=name), False)

        self.assertEqual(payload({"reverse_name": "laptop"}), {"suggested_name": "laptop", "suggested_name_source": "reverse_dns"})
        self.assertEqual(payload({"reverse_name": "laptop", "hostname": "from-dhcp"}), {"suggested_name": "from-dhcp"})
        self.assertEqual(payload({"reverse_name": "laptop"}, name="Laptop"), {})
