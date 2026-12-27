"""What an agent says is read field by field: nothing it writes can fail a reading or pass a bound."""

from __future__ import annotations

import json
import random
from ipaddress import IPv4Network
from unittest import TestCase

from custom_components.ha_network_center.agents.messages import (
    DEVICES_LIMIT,
    FUNCTIONS,
    MESSAGE_LIMIT,
    SERVICES_LIMIT,
    TEXT_LIMIT,
    Asked,
    read_asked,
    read_found,
    read_info,
    read_values,
)
from .bench import BOX, CARD, NOW, PHONE, PRINTER, device, found, info


class Info(TestCase):
    def test_what_an_agent_says_of_itself_is_read(self):
        read = read_info(info(on=("sweep", "mdns"), encrypted=True), NOW)
        self.assertEqual((read.name, read.version, read.encrypted, read.listener, read.interface), ("Office", "2026.12.3.18", True, CARD, "wl0"))
        network = read.networks[0]
        self.assertEqual((network.network, network.address, network.mac, network.router, network.router_mac),
                         (IPv4Network("192.168.7.0/24"), "192.168.7.5", "02:00:5e:00:aa:01", "192.168.7.1", BOX))
        self.assertEqual(set(read.functions), set(FUNCTIONS))
        self.assertEqual((read.functions["sweep"].state, dict(read.functions["sweep"].figures)), ("on", {"every": 300, "at": NOW, "count": 2}))
        self.assertEqual(read.functions["ping"].state, "off")

    def test_a_network_that_cannot_be_is_left_out(self):
        good = json.loads(info())["networks"][0]
        for changed in ({"network": "203.0.113.0/24", "address": "203.0.113.5"}, {"address": "192.168.8.5"}, {"address": "8.8.8.8"}, {"network": "x"},
                        {"network": 7}, {"address": None}, {"interface": "a b"}, {"network": "0.0.0.0/0"}, {"network": "192.168.7.5/24"}):
            with self.subTest(changed=changed):
                self.assertEqual(read_info(info(networks=[{**good, **changed}]), NOW).networks, ())
        self.assertIsNone(read_info(info(networks=[{**good, "router": "192.168.9.1"}]), NOW).networks[0].router)
        self.assertEqual(len(read_info(info(networks=[good] * 50), NOW).networks), 8)

    def test_a_reason_nobody_knows_reads_as_a_failure(self):
        functions = {"sweep": {"state": "unavailable", "reason": "too_large"}, "dhcp": {"state": "unavailable", "reason": "192.168.7.5"},
                     "mdns": {"state": "unavailable"}, "upnp": {"state": "on", "reason": "failed"}, "ping": {"state": "asleep"}, "names": 3, "telepathy": {"state": "on"}}
        read = read_info(info(functions=functions), NOW).functions
        self.assertEqual({key: (value.state, value.reason) for key, value in read.items()}, {
            "sweep": ("unavailable", "too_large"), "dhcp": ("unavailable", "failed"), "mdns": ("unavailable", "failed"), "upnp": ("on", None)})

    def test_figures_that_are_none_are_left_out(self):
        functions = {"sweep": {"state": "on", "every": -1, "count": True, "at": NOW + 1e9, "answering": "3", "outside": 1e400}}
        self.assertEqual(dict(read_info(info(functions=functions), NOW).functions["sweep"].figures), {})
        ahead = read_info(info(functions={"sweep": {"state": "on", "at": NOW + 60}}), NOW).functions["sweep"].figures["at"]
        self.assertEqual(ahead, NOW, "a clock a little ahead says now")

    def test_a_message_that_cannot_be_read_is_set_aside_whole(self):
        for payload in (b"", b"[]", b"{", b"\xff\xfe", b"7", b"{}", b'{"functions": []}', b"[" * 100_000, b" " * (MESSAGE_LIMIT + 1)):
            with self.subTest(payload=payload[:12]):
                self.assertIsNone(read_info(payload, NOW))
                self.assertIsNone(read_found("sweep", payload, NOW))
        self.assertIsNone(read_asked(b"{}"))

    def test_a_name_is_one_bounded_line(self):
        self.assertEqual(read_info(info(name=" The\n garage\x00 "), NOW).name, "The garage")
        self.assertEqual(len(read_info(info(name="a" * 5000), NOW).name), TEXT_LIMIT)
        self.assertEqual(read_info(info(name=""), NOW).name, "Agent")


class Orders(TestCase):
    def test_what_an_agent_applies_is_read_as_it_was_asked(self):
        asked = Asked(frozenset({"sweep", "ping"}), ("192.168.7.10",))
        self.assertEqual(asked.message(), '{"functions":["ping","sweep"],"followed":["192.168.7.10"]}')
        self.assertEqual(read_asked(asked.message().encode()), asked)
        self.assertEqual(read_asked(b'{"functions":["sweep","telepathy",3],"followed":["8.8.8.8",7]}'), Asked(frozenset({"sweep"})))
        self.assertIsNone(read_asked(b'{"functions":"sweep"}'))


class Found(TestCase):
    def test_a_setting_that_cannot_be_is_left_out_alone(self):
        own = {"log_level": "INFO", "sweep_every": 300, "ping_every": 60, "ask_every": 86_400, "wifi_dwell_ms": 1_000, "wifi_away_after": 900}
        self.assertEqual(read_values(own), own)
        self.assertEqual(read_values({**own, "log_level": "LOUD", "sweep_every": 1, "ping_every": 60.0, "ask_every": True, "of_a_later_version": 3}),
                         {"wifi_dwell_ms": 1_000, "wifi_away_after": 900})
        for raw in (None, [], "INFO", 3, {"log_level": ["INFO"]}):
            self.assertEqual(read_values(raw), {}, repr(raw))
        told = read_info(info(settings=own), NOW)
        self.assertEqual((told and told.settings, read_info(info(), NOW).settings), (own, {}), "an agent of an earlier version has none")
        asked = Asked(frozenset({"ping"}), (), {"sweep_every": 60, "log_level": "DEBUG"})
        self.assertEqual(asked.message(), '{"functions":["ping"],"followed":[],"settings":{"log_level":"DEBUG","sweep_every":60}}')
        self.assertEqual(read_asked(asked.message().encode()), asked)

    def test_each_function_says_its_own_facts(self):
        said = {"hostname": "phone", "vendor": "v", "name": "Printer", "model": "P1", "manufacturer": "Acme", "type": "MediaRenderer", "netbios": "PC",
                "dns": "pc.lan", "snmp": "sw", "description": "OS", "services": ["_ipp._tcp · 631"], "alive": True, "ms": 3.2}
        for function, facts in (("sweep", set()), ("dhcp", {"hostname", "vendor"}), ("mdns", {"name", "model", "manufacturer"}),
                                ("upnp", {"type", "name", "manufacturer", "model"}), ("names", {"netbios", "dns", "snmp", "description", "manufacturer", "model"}), ("ping", set())):
            with self.subTest(function=function):
                (read,) = read_found(function, found(device(10, **said)), NOW)
                self.assertEqual((set(read.facts), read.services, read.alive), (facts, ("_ipp._tcp · 631",) if function == "mdns" else (), True if function == "ping" else None))

    def test_what_an_earlier_agent_took_for_a_model_is_left_out(self):
        (read,) = read_found("upnp", found(device(10, type="WFADevice", model="Wi-Fi Protected Setup Router", manufacturer="Acme")), NOW)
        self.assertEqual(dict(read.facts), {"manufacturer": "Acme"})
        (read,) = read_found("mdns", found(device(10, name="Files", model="MacPro7,1@ECOLOR=226,226,224")), NOW)
        self.assertEqual(dict(read.facts), {"name": "Files"})

    def test_a_device_that_cannot_be_is_left_out_alone(self):
        good = device(10)
        rows = [good, {**good, "at": None}, {**good, "at": NOW + 1e7}, {**good, "ip": "8.8.8.8", "mac": None}, {"at": NOW}, {**good, "ip": "8.8.8.8"},
                {**good, "mac": "ff:ff:ff:ff:ff:ff", "ip": None}, "x", None, 3]
        read = read_found("sweep", found(*rows), NOW)
        self.assertEqual([(item.ip, item.mac) for item in read], [("192.168.7.10", PRINTER), (None, PRINTER)], "one whose address is public keeps its MAC address")
        self.assertEqual(read_found("ping", found(device(10), device(11, PHONE, alive="yes"), device(12, alive=False, ms=4)), NOW)[0].ms, None)

    def test_what_is_read_is_bounded(self):
        many = found(*(device(index % 250, None, services=[f"_a._tcp · {port}" for port in range(30)], name="n" * 900) for index in range(600)))
        read = read_found("mdns", many, NOW)
        self.assertEqual((len(read), len(read[0].services), len(read[0].facts["name"])), (DEVICES_LIMIT, SERVICES_LIMIT, TEXT_LIMIT))
        self.assertEqual(read_found("mdns", found(device(1, services=["<b>", 3, "_x._tcp · 9999999"])), NOW)[0].services, ())

    def test_whatever_is_written_is_read_without_failing(self):
        source = random.Random(18)
        values = (None, True, -1, 0, 1e308, 10 ** 400, "", "x", "192.168.7.9", PRINTER, "\x00" * 9, [], [1], {}, {"a": 1}, NOW, "é" * 400)

        def scramble(value):
            if source.random() < 0.25:
                return source.choice(values)
            if isinstance(value, dict):
                return {key: scramble(item) for key, item in value.items()}
            return [scramble(item) for item in value] if isinstance(value, list) else value

        message = json.loads(info(on=("sweep", "mdns")))
        listed = {"devices": [device(10, name="a", services=["_ipp._tcp · 631"], alive=True), device(11, PHONE)]}
        for _ in range(1500):
            said = json.dumps(scramble(message)).encode()
            if (read := read_info(said, NOW)) is not None:
                self.assertTrue(all(network.address and network.interface for network in read.networks))
                read_asked(said)
            for function in FUNCTIONS:
                for item in read_found(function, json.dumps(scramble(listed)).encode(), NOW) or ():
                    self.assertTrue((item.ip or item.mac) and 0 < item.at <= NOW)
