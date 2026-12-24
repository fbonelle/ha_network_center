"""Registry access stays on the Core 2026.12 device model without deprecated reads."""
from types import SimpleNamespace
import unittest

from custom_components.ha_network_center.inventory.discovery import device_entry_ids


class DeviceEntryIdTests(unittest.TestCase):
    def test_single_entry_devices_use_config_entry_id_only(self):
        class Device:
            config_entry_id = "router"
            is_composite_device = False

            @property
            def config_entries(self):
                raise AssertionError("config_entries is deprecated for single-entry devices")

        self.assertEqual(device_entry_ids(Device()), {"router"})

    def test_composite_devices_keep_every_entry(self):
        device = SimpleNamespace(config_entry_id="router", is_composite_device=True, config_entries={"router", "tracker"})
        self.assertEqual(device_entry_ids(device), {"router", "tracker"})

    def test_objects_without_config_entry_id_fall_back(self):
        self.assertEqual(device_entry_ids(SimpleNamespace(config_entries=["entry"])), {"entry"})
        self.assertEqual(device_entry_ids(SimpleNamespace()), set())


if __name__ == "__main__":
    unittest.main()
