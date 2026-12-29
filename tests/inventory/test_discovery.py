"""What the native forms propose from the registries: the trackers a router lists, and the sources of one device."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from custom_components.ha_network_center.inventory import discovery

HIDDEN, KNOWN = "hidden-device", "known-device"


def tracker(name, device, **fields):
    return SimpleNamespace(entity_id=f"device_tracker.{name}", platform="demo", domain="device_tracker", disabled_by=None, device_id=device,
                           capabilities=None, **fields)


class RouterTrackerTests(unittest.TestCase):
    def proposed(self, records=(), excluded=(), disabled=(), entries=None):
        entries = entries or [tracker("phone", "phone-device"), tracker("tablet", HIDDEN), tracker("laptop", KNOWN)]
        devices = {device: SimpleNamespace(id=device, disabled_by=None) for device in ("phone-device", HIDDEN, KNOWN)}
        states = {entry.entity_id: SimpleNamespace(state="home", attributes={"source_type": "router"}) for entry in entries}
        hass = SimpleNamespace(states=SimpleNamespace(get=states.get))
        with patch.object(discovery.er, "async_get", return_value=SimpleNamespace(entities={entry.entity_id: entry for entry in entries})), \
                patch.object(discovery.dr, "async_get", return_value=SimpleNamespace(async_get=devices.get)):
            return sorted(entity.partition(".")[2] for entity in discovery.router_trackers(hass, list(records), excluded, disabled))

    def test_what_was_left_out_is_never_proposed_again(self):
        self.assertEqual(self.proposed(), ["laptop", "phone", "tablet"])
        self.assertEqual(self.proposed(excluded=[HIDDEN]), ["laptop", "phone"], "a device left out of the discovery")
        self.assertEqual(self.proposed(records=[{"device_id": HIDDEN, "inventory_hidden": True}]), ["laptop", "phone"], "a record that is ignored")
        self.assertEqual(self.proposed(disabled=["demo"]), [], "a source that is turned off")

    def test_a_device_whose_tracker_is_declared_is_not_asked_about_twice(self):
        self.assertEqual(self.proposed(records=[{"device_id": KNOWN, "router_tracker": "device_tracker.other"}]), ["phone", "tablet"])
        self.assertEqual(self.proposed(records=[{"router_tracker": "device_tracker.phone"}]), ["laptop", "tablet"])


class SuggestedSourceTests(unittest.TestCase):
    def suggested(self, connectivity, power=()):
        entries = {"state_entity": [SimpleNamespace(entity_id=entity, platform=platform) for entity, platform in connectivity],
                   "power_sensor": [SimpleNamespace(entity_id=entity, platform="demo") for entity in power]}
        with patch.object(discovery, "source_candidates", return_value=entries):
            return discovery.suggested_sources(None, "device")

    def test_a_single_source_is_proposed_with_its_kind(self):
        self.assertEqual(self.suggested([("binary_sensor.demo", "ping")], ["sensor.power"]),
                         {"state_entity": "binary_sensor.demo", "state_source": "ping_entity", "power_sensor": "sensor.power"})
        self.assertEqual(self.suggested([("binary_sensor.demo", "demo")]), {"state_entity": "binary_sensor.demo"}, "a kind nobody knows is left to the reader")

    def test_nothing_is_chosen_between_several(self):
        self.assertEqual(self.suggested([("binary_sensor.one", "ping"), ("binary_sensor.two", "ping")], ["sensor.one", "sensor.two"]), {})
        self.assertEqual(self.suggested([]), {})
