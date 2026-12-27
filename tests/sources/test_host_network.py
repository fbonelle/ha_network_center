"""Whether Home Assistant stands on the network of the home, as Home Assistant itself says."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace as Obj
from unittest import TestCase
from unittest.mock import patch

from custom_components.ha_network_center.const import VIRTUAL_NEIGHBORS
from custom_components.ha_network_center.inventory import network_inventory
from custom_components.ha_network_center.inventory.network_inventory import arp_neighbors, neighbor_reader
from custom_components.ha_network_center.sources import host_network
from custom_components.ha_network_center.sources.host_network import ISOLATED, isolated


class IsolatedTests(TestCase):
    def registry(self, *issues):
        return patch.object(host_network.ir, "async_get", return_value=Obj(
            async_get_issue=lambda domain, issue: Obj() if (domain, issue) in issues else None))

    def test_the_repair_of_home_assistant_says_it_and_nothing_else_does(self):
        hass = Obj()
        with self.registry():
            self.assertFalse(isolated(hass))
        with self.registry(("network", ISOLATED)):
            self.assertTrue(isolated(hass))
        with self.registry(("hassio", ISOLATED), ("network", "other")):
            self.assertFalse(isolated(hass), "the repair of the network integration alone")

    def test_home_assistant_still_names_that_repair_so(self):
        from homeassistant.components import network

        self.assertIn(f'"{ISOLATED}"', Path(network.__file__).read_text())

    def test_the_neighbours_of_an_isolated_container_are_container_networks(self):
        hass = Obj()
        with patch.object(network_inventory, "isolated", return_value=False):
            reader = neighbor_reader(hass, {})
            self.assertEqual((reader.func, reader.keywords), (arp_neighbors, {"include_virtual": False}))
            self.assertEqual(neighbor_reader(hass, {VIRTUAL_NEIGHBORS: True}).keywords, {"include_virtual": True})
        with patch.object(network_inventory, "isolated", return_value=True):
            # Every neighbour is then another container of the machine: read only when container networks are asked for.
            self.assertEqual(neighbor_reader(hass, {})(), [])
            reader = neighbor_reader(hass, {VIRTUAL_NEIGHBORS: True})
            self.assertEqual((reader.func, reader.keywords), (arp_neighbors, {"include_virtual": True}))
