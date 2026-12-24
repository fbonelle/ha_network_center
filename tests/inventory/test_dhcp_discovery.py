"""Synthetic cache and registry evidence and the two-stage options flow."""

from types import SimpleNamespace as Obj
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from homeassistant.components.dhcp.models import DATA_DHCP, DHCPData, DhcpMatchers

from custom_components.ha_network_center.config_flow import TopologyOptions
from custom_components.ha_network_center.inventory.dhcp_discovery import preview


class DhcpPreviewTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.mac = "020000000001"
        cache = DHCPData(DhcpMatchers(set(), {}, {}))
        self.cache = cache.address_data
        self.cache[self.mac] = {"ip": "192.0.2.1", "hostname": "test"}
        self.hass = Obj(data={DATA_DHCP: cache}, config=Obj(components={"dhcp"}))
        self.device = Obj(id="one", name="Lab", name_by_user=None, disabled_by=None,
                          connections={("mac", "02:00:00:00:00:01")}, identifiers=set())
        self.devices = [self.device]
        self.nodes = [{"node_id": "client", "name": "Printer", "ip": "192.0.2.1"}]
        self.enterContext(patch("custom_components.ha_network_center.inventory.dhcp_discovery.dr.async_get",
                                return_value=Obj(devices=self.devices)))

    def test_identity_and_conflicts(self):
        def rows(excluded=()):
            return preview(self.hass, self.nodes, excluded)
        self.assertEqual(rows()[0]["client"].device_id, "one")
        self.assertEqual(rows({"one"})[1]["unavailable"], 1)
        self.nodes.append(dict(self.nodes[0], node_id="two"))
        self.assertEqual(rows()[1]["ambiguous"], 2)
        self.nodes.pop()
        self.devices.append(Obj(**{**vars(self.device), "id": "two"}))
        self.assertEqual(rows()[1]["ambiguous"], 1)
        self.devices.pop()
        self.cache["020000000002"] = self.cache[self.mac].copy()
        self.assertEqual(rows()[1]["ambiguous"], 1)
        self.cache["020000000002"]["ip"] = "192.0.2.2"
        self.nodes.append(dict(self.nodes[0], node_id="two", ip="192.0.2.2"))
        self.assertEqual(rows()[1]["unmatched"], 1)
        self.device.connections.add(("mac", "02:00:00:00:00:02"))
        self.assertEqual(rows()[1]["ambiguous"], 2)
        self.nodes[0]["device_id"] = "one"
        self.assertEqual(rows()[1]["unavailable"], 1)
        self.assertFalse(rows()[0])

    async def test_confirmation_rechecks_current_evidence(self):
        flow = Mock(hass=self.hass, config_entry=Obj(data={"nodes": self.nodes}, options={}))
        step = TopologyOptions.async_step_dhcp_preview
        await step(flow)
        flow._apply_graph.assert_not_called()
        self.assertIn("client", flow.dhcp_matches)
        self.cache[self.mac]["ip"] = "192.0.2.22"
        await step(flow, {"node_id":"client"})
        flow._apply_graph.assert_not_called()
        flow.async_abort.assert_called_with(reason="configuration_changed")
        self.cache[self.mac]["ip"] = "192.0.2.1"
        await step(flow)
        await step(flow, {"node_id":"client"})
        flow._apply_graph.assert_called_once_with([{**self.nodes[0], "device_id":"one"}], None)
        self.assertNotIn("device_id", self.nodes[0])
