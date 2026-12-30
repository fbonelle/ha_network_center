"""The reverse DNS probe: the question it sends, the names it keeps, who it asks and how often."""
import unittest
from ipaddress import IPv4Network
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

from custom_components.ha_network_center.addresses import monitor as addresses
from custom_components.ha_network_center.addresses.monitor import AddressMonitor
from custom_components.ha_network_center.const import NETWORK_CONTROLS, REVERSE_DNS
from custom_components.ha_network_center.sources.infrastructure import _lease_name_servers


def published(mock, field):
    """The last value the runtime was asked to publish for one snapshot field (``publish_fields``)."""
    return [call.kwargs[field] for call in mock.call_args_list if field in call.kwargs][-1]

MAC = "02:00:00:00:00:01"
ADDRESS = "192.168.1.41"


class SettingTests(TestCase):
    def test_the_probe_is_off_and_reads_the_name_servers_of_the_lease(self):
        self.assertEqual(_lease_name_servers({"domain_name_servers": Obj(value="192.168.1.1 bad 1.1.1.1")}), ["192.168.1.1", "1.1.1.1"])
        self.assertEqual(_lease_name_servers({}), [])
        self.assertIs(NETWORK_CONTROLS[REVERSE_DNS], False, "the probe is off unless an administrator turns it on")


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
        self.runtime.agent_watch.elsewhere.return_value = None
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
            target = Obj(address_monitor=Obj(nodes={str(key): seen}, networks=()), identity_profiles={}, assigned={}, _unseen_router=lambda node, router: None)
            return Runtime._address_payload(target, Node(node_id=key, name=name), False)

        self.assertEqual(payload({"reverse_name": "laptop"}), {"suggested_name": "laptop", "suggested_name_source": "reverse_dns"})
        self.assertEqual(payload({"reverse_name": "laptop", "hostname": "from-dhcp"}), {"suggested_name": "from-dhcp"})
        self.assertEqual(payload({"reverse_name": "laptop"}, name="Laptop"), {})
