"""Equipment icon selection with synthetic registry metadata."""

from dataclasses import replace
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import UUID

from custom_components.ha_network_center.sources.icons import equipment_icon
from custom_components.ha_network_center.model.models import Node


class IconTests(unittest.TestCase):
    @patch("custom_components.ha_network_center.sources.icons.er.async_entries_for_device")
    def test_priority_and_ambiguous_device(self, members):
        node = Node(UUID(int=1), "Screen", device_id="demo")
        registry = SimpleNamespace(async_get=lambda _: SimpleNamespace(icon="mdi:monitor"))
        screen = SimpleNamespace(entity_category=None, domain="media_player", device_class=None,
                                 original_device_class="tv", icon=None, original_icon=None)
        members.return_value = [screen]
        self.assertEqual(equipment_icon(node, registry), "mdi:television")
        members.return_value = [screen, SimpleNamespace(**{**vars(screen), "domain": "camera"})]
        self.assertIsNone(equipment_icon(node, registry))
        linked = replace(node, state_entity="binary_sensor.synthetic")
        self.assertEqual(equipment_icon(linked, registry), "mdi:monitor")
        self.assertEqual(equipment_icon(replace(linked, icon="mdi:projector"), registry), "mdi:projector")
