"""The broker proposed to a new agent: where another machine finds it, and nothing when that is not certain."""

from __future__ import annotations

import asyncio
import socket
from ipaddress import IPv4Network
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, patch

from custom_components.ha_network_center.addresses import home_broker as module
from custom_components.ha_network_center.addresses.home_broker import container_networks, home_broker, seen_from_elsewhere

HOME = "192.0.2.10"
CONTAINERS = [IPv4Network("172.30.32.0/23")]
ADAPTERS = [
    {"name": "end0", "enabled": True, "default": True, "ipv4": [{"address": HOME, "network_prefix": 24}]},
    {"name": "hassio", "enabled": False, "ipv4": [{"address": "172.30.32.1", "network_prefix": 23}]},
    {"name": "docker0", "enabled": True, "ipv4": [{"address": "172.30.232.1", "network_prefix": 23}, {"address": "none"}]},
    {"name": "lo", "enabled": True, "ipv4": None},
]


class PlaceTests(TestCase):
    def test_a_broker_on_this_machine_is_found_at_its_address(self):
        for host, resolved in (("core-mosquitto", "172.30.33.4"), ("core-mosquitto.local.hass.io", "172.30.33.4"), ("localhost", "127.0.0.1"),
                               ("127.0.0.1", "127.0.0.1"), ("0.0.0.0", "0.0.0.0"), ("::1", None), ("::", None), ("::ffff:127.0.0.1", None), ("172.30.33.4", "172.30.33.4")):
            with self.subTest(host=host):
                self.assertEqual(seen_from_elsewhere(host, resolved, HOME, CONTAINERS), HOME)
                self.assertIsNone(seen_from_elsewhere(host, resolved, None, CONTAINERS), "the address of this machine is not known")

    def test_a_broker_elsewhere_keeps_the_address_or_the_name_it_has(self):
        for host, resolved, seen in (
            ("192.0.2.20", "192.0.2.20", "192.0.2.20"), ("broker.example.org", "198.51.100.7", "broker.example.org"),
            # A name of one word is known by whoever answers here: its address says the same to everybody.
            ("nas", "192.0.2.20", "192.0.2.20"),
            ("2001:db8::7", None, "2001:db8::7"),
        ):
            with self.subTest(host=host):
                self.assertEqual(seen_from_elsewhere(host, resolved, HOME, CONTAINERS), seen)

    def test_a_name_that_does_not_resolve_is_proposed_only_when_it_is_a_whole_one(self):
        self.assertEqual(seen_from_elsewhere("broker.example.org", None, HOME, CONTAINERS), "broker.example.org")
        self.assertIsNone(seen_from_elsewhere("mosquitto", None, HOME, CONTAINERS))

    def test_an_address_of_one_link_is_not_proposed(self):
        for host in ("fe80::1%eth0", "fe80::1"):
            self.assertIsNone(seen_from_elsewhere(host, None, HOME, CONTAINERS))

    def test_the_container_networks_are_those_of_the_machine_whether_enabled_or_not(self):
        self.assertEqual([str(network) for network in container_networks(ADAPTERS)], ["172.30.32.0/23", "172.30.232.0/23"])


class ReadTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.data = {"broker": "core-mosquitto", "port": 1883, "username": "homeassistant", "password": "never told"}
        self.entries = [Obj(data=self.data)]
        self.answer = AsyncMock(return_value=[(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("172.30.33.4", 0))])
        self.hass = Obj(config_entries=Obj(async_loaded_entries=lambda domain: self.entries if domain == "mqtt" else []),
                        loop=Obj(getaddrinfo=self.answer))
        self.source = HOME
        self.issues = set()

    async def read(self):
        from homeassistant.components import network

        registry = Obj(async_get_issue=lambda domain, issue: Obj() if (domain, issue) in self.issues else None)
        with patch.object(module.ir, "async_get", return_value=registry), patch.object(network, "async_get_adapters", AsyncMock(return_value=ADAPTERS)), \
                patch.object(network, "async_get_source_ip", AsyncMock(return_value=self.source)):
            return await home_broker(self.hass)

    async def test_the_broker_of_home_assistant_never_with_its_account(self):
        self.assertEqual(await self.read(), {"host": HOME, "port": 1883, "tls": False})
        self.data["certificate"] = "auto"
        self.data["port"] = 8883
        self.assertEqual(await self.read(), {"host": HOME, "port": 8883, "tls": True})

    async def test_the_port_of_websockets_is_not_the_one_of_an_agent(self):
        self.data.update(transport="websockets", port=9001, certificate="auto")
        self.assertEqual(await self.read(), {"host": HOME, "port": None, "tls": False})

    async def test_the_address_of_the_machine_is_one_of_the_home(self):
        self.source = "172.30.232.1"
        self.assertEqual((await self.read())["host"], HOME, "never the address it has among its containers")

    async def test_a_container_with_a_network_of_its_own_knows_no_address_of_the_home(self):
        self.issues = {("network", module.ISOLATED)}
        self.assertIsNone((await self.read())["host"], "a container of the same machine")
        for host, resolved, seen in (("mosquitto", "192.0.2.30", None), ("nas", "198.51.100.7", "198.51.100.7"), ("broker.example.org", "198.51.100.7", "broker.example.org")):
            with self.subTest(host=host):
                self.data["broker"] = host
                self.answer.return_value = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (resolved, 0))]
                self.assertEqual((await self.read())["host"], seen)

    def test_home_assistant_still_names_that_repair_so(self):
        from homeassistant.components import network

        self.assertIn(f'"{module.ISOLATED}"', Path(network.__file__).read_text())

    async def test_nothing_is_proposed_without_a_broker(self):
        self.data["broker"] = " "
        self.assertEqual(await self.read(), {"host": None, "port": None, "tls": False})
        self.entries = []
        self.assertEqual(await self.read(), {"host": None, "port": None, "tls": False})

    async def test_a_name_nobody_answers_about_does_not_hold_the_window(self):
        for error in (socket.gaierror(), UnicodeError()):
            self.answer.side_effect = error
            self.assertIsNone((await self.read())["host"])

        async def never(*_args, **_kwargs):
            await asyncio.Event().wait()

        self.hass.loop.getaddrinfo = never
        with patch.object(module, "RESOLVE_SECONDS", 0.01):
            self.assertIsNone((await self.read())["host"])

    async def test_the_log_names_neither_the_broker_nor_the_machine(self):
        with self.assertLogs(module.__name__, "DEBUG") as logs:
            await self.read()
        written = " ".join(record.getMessage() for record in logs.records)
        for private in ("core-mosquitto", HOME, "172.30.33.4", "homeassistant", "never told"):
            self.assertNotIn(private, written)
