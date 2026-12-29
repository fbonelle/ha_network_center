"""The questions asked on a network: what each sends, whom it listens to, and what it keeps of the answer.

Each question is really asked, of a responder of the test on the loopback address: the answers
are built here byte by byte, apart from the libraries that read them.
"""
import ast
import asyncio
import struct
import sys
import threading
import unittest
from ipaddress import IPv4Address, IPv4Network
from pathlib import Path
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from pyasn1.codec.ber import decoder, encoder
from pysnmp.proto import api

import custom_components.ha_network_center.probes as package
from custom_components.ha_network_center.probes import asking, dns_names, netbios, snmp
from custom_components.ha_network_center.probes.asking import MAX_PER_READING, ask_all
from custom_components.ha_network_center.probes.dns_names import mdns_name, reverse_name, reverse_names
from custom_components.ha_network_center.probes.names import usable_name
from custom_components.ha_network_center.probes.netbios import netbios_name
from custom_components.ha_network_center.probes.networks import is_container_interface, is_private, private_resolver
from custom_components.ha_network_center.probes.snmp import SnmpReader, snmp_values
from custom_components.ha_network_center.probes.sweep import host_count, whole_networks

ADDRESS = "192.168.1.41"
V2C = api.PROTOCOL_MODULES[api.SNMP_VERSION_2C]


def name_bytes(name):
    return b"".join(bytes([len(label)]) + label.encode() for label in name.split(".")) + b"\x00"


def identifier(data):
    return struct.unpack("!H", data[:2])[0]


# The one question a reverse name asks about ADDRESS, as it stands in a packet.
ASKED = name_bytes("41.1.168.192.in-addr.arpa") + struct.pack("!HH", 12, 1)


def ptr_reply(query_id, name="laptop.lan", flags=0x8180, kind=12, compressed=True):
    """A reply to that question: one answer, its owner name compressed as servers write it."""
    owner = b"\xc0\x0c" if compressed else name_bytes("41.1.168.192.in-addr.arpa")
    data = name_bytes(name)
    return struct.pack("!HHHHHH", query_id, flags, 1, 1, 0, 0) + ASKED + owner + struct.pack("!HHIH", kind, 1, 300, len(data)) + data


def nbstat_reply(query_id, names, flags=0x8400):
    """A node status reply listing (name, suffix, group) entries and a MAC address."""
    table = bytes([len(names)]) + b"".join(
        name.encode().ljust(15, b" ") + bytes([suffix]) + struct.pack("!H", 0x8400 if group else 0x0400)
        for name, suffix, group in names) + bytes(6)
    owner = b"\x20" + b"CK" + b"AA" * 15 + b"\x00"
    return struct.pack("!HHHHHH", query_id, flags, 0, 1, 0, 0) + owner + struct.pack("!HHIH", 0x21, 1, 0, len(table)) + table


class NameTests(TestCase):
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

    def test_the_interfaces_of_containers_are_no_network_of_the_home(self):
        for name, containers in (("eth0", False), ("enp3s0", False), ("wlan0", False), ("br0", False), ("lo", True), ("docker0", True),
                                 ("br-0123456789ab", True), ("veth12ab", True), ("hassio", True), ("podman1", True)):
            self.assertIs(is_container_interface(name), containers, name)

    def test_snmp_values_keep_what_says_something(self):
        values = snmp_values([
            ("1.3.6.1.2.1.1.1.0", V2C.OctetString("Exemplar EP-2350W,\n firmware 1.4")),
            ("1.3.6.1.2.1.1.5.0", V2C.OctetString("printer.office.lan")),
            ("1.3.6.1.2.1.47.1.1.1.1.12.1", V2C.OctetString("Unknown")),
            ("1.3.6.1.2.1.47.1.1.1.1.13.1", V2C.NoSuchInstance()),
        ])
        self.assertEqual(values, {"description": "Exemplar EP-2350W, firmware 1.4", "name": "printer"},
                         "a placeholder or a missing variable gives nothing, and a qualified name keeps its first label")
        self.assertEqual(snmp_values([("1.3.6.1.2.1.1.5.0", V2C.OctetString("localhost"))]), {})


class SweepTests(TestCase):
    def test_every_address_of_small_private_networks_is_asked_but_those_of_whoever_asks(self):
        network = IPv4Network("192.168.1.0/29")
        self.assertEqual(whole_networks([network], [IPv4Address("192.168.1.2")]),
                         (["192.168.1.1", "192.168.1.3", "192.168.1.4", "192.168.1.5", "192.168.1.6"], "ok"))
        self.assertEqual(whole_networks([], []), ([], "no_network"))
        self.assertEqual(whole_networks([IPv4Network("192.168.0.0/22")], []), ([], "too_large"))
        self.assertEqual(whole_networks([IPv4Network("192.168.0.0/24"), IPv4Network("192.168.1.0/24"), IPv4Network("10.0.0.0/29")], [])[1], "too_large",
                         "the limit applies to all of them together")
        self.assertEqual(whole_networks([IPv4Network("203.0.113.0/29")], []), ([], "ok"), "a public address is never asked")

    def test_a_network_counts_the_addresses_of_its_hosts(self):
        self.assertEqual([host_count([IPv4Network(network)]) for network in ("192.168.0.0/23", "192.168.1.0/24", "192.168.1.0/30", "192.168.1.1/32")],
                         [510, 254, 2, 0])
        self.assertEqual(whole_networks([IPv4Network("192.168.0.0/23")], [])[1], "ok", "the largest network a sweep asks whole")


class QuestionTests(unittest.IsolatedAsyncioTestCase):
    """Each question against a responder of this test, on the loopback address."""

    def setUp(self):
        self.enterContext(patch.object(asking, "TIMEOUT_SECONDS", 0.2))

    async def responder(self, module, port_name, respond):
        received = []

        class Server(asyncio.DatagramProtocol):
            def connection_made(self, transport):
                self.transport = transport

            def datagram_received(self, data, addr):
                received.append((data, addr))
                for packet in respond(data) or ():
                    self.transport.sendto(packet, addr)

        transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(Server, local_addr=("127.0.0.1", 0))
        self.addCleanup(transport.close)
        self.enterContext(patch.object(module, port_name, transport.get_extra_info("sockname")[1]))
        return received

    async def test_one_ptr_question_that_asks_for_no_recursion(self):
        received = await self.responder(dns_names, "DNS_PORT", lambda data: [ptr_reply(identifier(data))])
        self.assertEqual(await reverse_name("127.0.0.1", ADDRESS), ("laptop", True))
        self.assertEqual(len(received), 1)
        self.assertEqual(struct.unpack("!HHHHHH", received[0][0][:12])[1:], (0x0000, 1, 0, 0, 0),
                         "the server answers from what it knows itself and passes the question to nobody")
        self.assertEqual(received[0][0][12:], ASKED)

    async def test_a_reply_gives_its_name_only_for_the_question_asked(self):
        # A pointer that points to itself ends the reading instead of looping.
        loop = struct.pack("!HHHHH", 0x8180, 0, 1, 0, 0) + b"\xc0\x0c" + struct.pack("!HHIH", 12, 1, 0, 2) + b"\xc0\x0c"
        cases = {
            "a name that is not compressed": (lambda data: [ptr_reply(identifier(data), compressed=False)], ("laptop", True)),
            "the reply to another question": (lambda data: [ptr_reply((identifier(data) + 1) % 0x10000)], (None, False)),
            "another reply before the good one": (lambda data: [ptr_reply((identifier(data) + 1) % 0x10000, "other.lan"), ptr_reply(identifier(data))],
                                                  ("laptop", True)),
            "a name that does not exist": (lambda data: [ptr_reply(identifier(data), flags=0x8183)], (None, True)),
            "a question is not a reply": (lambda data: [ptr_reply(identifier(data), flags=0x0100)], (None, False)),
            "only a PTR answer names the address": (lambda data: [ptr_reply(identifier(data), kind=5)], (None, True)),
            "a truncated reply": (lambda data: [ptr_reply(identifier(data))[:-4]], (None, False)),
            "two bytes": (lambda data: [data[:2]], (None, False)),
            "a loop": (lambda data: [data[:2] + loop], (None, False)),
            "a name that only rewrites the address": (lambda data: [ptr_reply(identifier(data), "192-168-1-41.lan")], (None, True)),
            "nobody": (lambda data: None, (None, False)),
        }
        for told, (respond, expected) in cases.items():
            with self.subTest(told):
                await self.responder(dns_names, "DNS_PORT", respond)
                self.assertEqual(await reverse_name("127.0.0.1", ADDRESS), expected)

    async def test_a_silent_server_is_left_alone_and_a_reading_asks_fifty_names_at_most(self):
        with patch.object(dns_names, "reverse_name", AsyncMock(return_value=(None, False))) as asked:
            found, sent = await reverse_names("192.168.1.1", [(str(n), ADDRESS) for n in range(10)])
        self.assertEqual((sent, asked.await_count, found), (3, 3, {"0": None, "1": None, "2": None}))
        with patch.object(dns_names, "reverse_name", AsyncMock(return_value=("laptop", True))) as asked:
            found, sent = await reverse_names("192.168.1.1", [(str(n), ADDRESS) for n in range(MAX_PER_READING + 20)])
        self.assertEqual((sent, asked.await_count, len(found)), (MAX_PER_READING, MAX_PER_READING, MAX_PER_READING))

    async def test_mdns_asks_the_device_directly_from_another_port(self):
        # The direct reply a responder gives to a question that did not come from port 5353 (RFC 6762, §6.7).
        received = await self.responder(dns_names, "MDNS_PORT", lambda data: [ptr_reply(identifier(data), "nas-salon.local", flags=0x8400)])
        with patch.object(dns_names, "MDNS_PORT", dns_names.MDNS_PORT):
            self.assertEqual(await dns_names._ask("127.0.0.1", dns_names.MDNS_PORT, ADDRESS), ("nas-salon", True))
            await mdns_name("127.0.0.1")
        self.assertEqual(received[1][0][12:], name_bytes("1.0.0.127.in-addr.arpa") + struct.pack("!HH", 12, 1), "a device is asked its own address")
        self.assertNotEqual(received[0][1][1], 5353, "a question from port 5353 would be answered to the whole network")

    async def test_netbios_asks_one_node_status_and_keeps_the_name_of_the_machine(self):
        table = [("WORKGROUP", 0x00, True), ("NAS-SALON", 0x00, False), ("NAS-SALON", 0x20, False)]
        received = await self.responder(netbios, "NETBIOS_PORT", lambda data: [nbstat_reply(identifier(data), table)])
        self.assertEqual(await netbios_name("127.0.0.1"), ("NAS-SALON", True))
        self.assertEqual(len(received), 1)
        self.assertEqual(received[0][0][2:], struct.pack("!HHHHH", 0, 1, 0, 0, 0) + b"\x20CK" + b"AA" * 15 + b"\x00" + struct.pack("!HH", 0x21, 1),
                         "one node status request, for every name of the machine")

    async def test_a_netbios_answer_that_names_no_machine_gives_nothing(self):
        cases = {
            "a workgroup alone": (lambda data: [nbstat_reply(identifier(data), [("WORKGROUP", 0x00, True)])], (None, True)),
            "the reply to another question": (lambda data: [nbstat_reply((identifier(data) + 1) % 0x10000, [("PC", 0x20, False)])], (None, False)),
            "a truncated table": (lambda data: [nbstat_reply(identifier(data), [("PC", 0x20, False)])[:56]], (None, False)),
            "a name in another alphabet": (lambda data: [nbstat_reply(identifier(data), [("ПК", 0x20, False)])], (None, False)),
            "two bytes": (lambda data: [data[:2]], (None, False)),
            "nobody": (lambda data: None, (None, False)),
        }
        for told, (respond, expected) in cases.items():
            with self.subTest(told):
                await self.responder(netbios, "NETBIOS_PORT", respond)
                self.assertEqual(await netbios_name("127.0.0.1"), expected)

    async def test_a_machine_that_answers_beside_the_question_holds_nobody(self):
        await self.responder(netbios, "NETBIOS_PORT", lambda data: [nbstat_reply((identifier(data) + 1) % 0x10000, [("PC", 0x20, False)])] * 200)
        started = asyncio.get_running_loop().time()
        self.assertEqual(await netbios_name("127.0.0.1"), (None, False))
        self.assertLess(asyncio.get_running_loop().time() - started, 1)

    async def test_snmp_reads_the_identity_with_one_get(self):
        values = {"1.3.6.1.2.1.1.1.0": V2C.OctetString("Exemplar EP-2350W, firmware 1.4"),
                  "1.3.6.1.2.1.1.5.0": V2C.OctetString("printer"),
                  "1.3.6.1.2.1.47.1.1.1.1.12.1": V2C.OctetString("Exemplar Print"),
                  "1.3.6.1.2.1.47.1.1.1.1.13.1": V2C.OctetString("EP-2350W")}
        requests = []

        def respond(data):
            message, _ = decoder.decode(data, asn1Spec=V2C.Message())
            requests.append((str(V2C.apiMessage.get_community(message)), V2C.apiMessage.get_pdu(message).tagSet))
            request = V2C.apiMessage.get_pdu(message)
            response = V2C.apiPDU.get_response(request)
            V2C.apiPDU.set_varbinds(response, [(oid, values.get(str(oid), V2C.NoSuchObject()))
                                               for oid, _ in V2C.apiPDU.get_varbinds(request)])
            V2C.apiMessage.set_pdu(message, response)
            return encoder.encode(message)

        await self.responder(snmp, "SNMP_PORT", lambda data: [respond(data)])
        reader = SnmpReader()
        loop = asyncio.get_running_loop()
        await reader.ready(lambda job: loop.run_in_executor(None, job))
        self.addCleanup(reader.close)
        found, answered = await reader.identity("127.0.0.1")
        self.assertTrue(answered)
        self.assertEqual(found, {"description": "Exemplar EP-2350W, firmware 1.4", "name": "printer",
                                 "manufacturer": "Exemplar Print", "model": "EP-2350W"})
        self.assertEqual(requests, [("public", V2C.GetRequestPDU.tagSet)], "one GET with the community public, never a SET")

    async def test_a_reading_asks_fifty_devices_at_most_four_at_a_time(self):
        running = peak = 0

        async def ask(address):
            nonlocal running, peak
            running += 1
            peak = max(peak, running)
            await asyncio.sleep(0)
            running -= 1
            return "name", True

        found, answered = await ask_all([(str(n), ADDRESS) for n in range(MAX_PER_READING + 10)], ask)
        self.assertEqual((len(found), answered, peak), (MAX_PER_READING, MAX_PER_READING, 4))


# Files read on the event loop's thread while _AUDIT["on"] holds; an audit hook cannot be
# removed, so one is installed for the whole test process and switched by that flag.
_AUDIT: dict = {"on": False, "events": []}


def _read_by_coverage():
    """Whether the file is read by what measures the coverage: the source of a function, the first time it runs."""
    frame = sys._getframe(2)
    while frame is not None:
        if frame.f_globals.get("__name__") == "coverage.python":
            return True
        frame = frame.f_back
    return False


def _audit(event, args):
    if _AUDIT["on"] and event in ("open", "os.listdir", "os.scandir") and threading.current_thread() is threading.main_thread():
        if not _read_by_coverage():
            _AUDIT["events"].append(event)


sys.addaudithook(_audit)


class LoadTests(unittest.IsolatedAsyncioTestCase):
    """What a library needs is read before the first question, never in the event loop."""

    async def asyncSetUp(self):
        # The debug mode of a test loop reads the sources of whoever waits: that is not the libraries.
        asyncio.get_running_loop().set_debug(False)

    async def test_the_first_question_reads_no_file_in_the_event_loop(self):
        # pysnmp lists and loads its MIB modules lazily at the first request; Home Assistant
        # reports such reads as blocking calls. The modules are loaded when the engine is built,
        # outside the loop, so the first question to a device neither lists nor opens a file.
        reader = SnmpReader()
        loop = asyncio.get_running_loop()
        await reader.ready(lambda job: loop.run_in_executor(None, job))
        _AUDIT["events"].clear()
        try:
            with patch.object(asking, "TIMEOUT_SECONDS", 0.2):
                _AUDIT["on"] = True
                # The loopback answers nothing on the SNMP port: the request times out unanswered.
                answer = await reader.identity("127.0.0.1")
        finally:
            _AUDIT["on"] = False
            reader.close()
        self.assertEqual(answer, ({}, False))
        self.assertEqual(_AUDIT["events"], [], "no MIB module is listed or read at the first request")

    async def test_a_name_is_asked_without_reading_a_file(self):
        _AUDIT["events"].clear()
        with patch.object(asking, "TIMEOUT_SECONDS", 0.05):
            _AUDIT["on"] = True
            try:
                await reverse_name("127.0.0.1", ADDRESS)
            finally:
                _AUDIT["on"] = False
        self.assertEqual(_AUDIT["events"], [])


class ShapeTests(TestCase):
    def test_the_folder_depends_on_nothing_of_the_integration_nor_of_home_assistant(self):
        """The agent carries these files as they are."""
        allowed = {"dns", "nmb", "pysnmp", "pyasn1", "zeroconf"}
        for path in Path(package.__file__).parent.glob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.ImportFrom) and node.level:
                    self.assertEqual(node.level, 1, f"{path.name} reads outside the folder")
                    continue
                for name in [node.module] if isinstance(node, ast.ImportFrom) else [alias.name for alias in node.names] if isinstance(node, ast.Import) else []:
                    root = name.split(".")[0]
                    self.assertTrue(root in allowed or root in sys.stdlib_module_names, f"{path.name} reads {root}")
