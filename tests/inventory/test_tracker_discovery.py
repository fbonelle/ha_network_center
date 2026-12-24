"""Association suggestions never use addresses assigned by DHCP or access point names."""

from types import SimpleNamespace as Record
from unittest import TestCase
from unittest.mock import patch

from custom_components.ha_network_center.inventory.discovery import tracker_matches


class TrackerMatchTests(TestCase):
    def test_interface_identity_beats_matching_names_and_router_sources_are_scoped(self):
        client = Record(id="observed", connections={("mac", "02:00:00:00:00:01")}, identifiers=set(),
                        name="Client", name_by_user=None)
        devices = {
            "other": Record(id="other", connections=client.connections, identifiers=set(), config_entries={"other"}),
            "router": Record(id="router", connections=set(), identifiers=set(), config_entries={"one"}),
        }
        records = [
            {"node_id": "name", "name": "Client"},
            {"node_id": "identity", "name": "Another name", "device_id": "other"},
            {"node_id": "first", "name": "Router", "node_type": "router", "device_id": "router"},
            {"node_id": "previous", "name": "Previous client", "router_tracker": "device_tracker.old",
             "tracker_router_id": "second"},
        ]
        with (patch("custom_components.ha_network_center.inventory.discovery.dr.async_get",
                    return_value=Record(async_get=devices.get)),
              patch("custom_components.ha_network_center.inventory.discovery.er.async_get",
                    return_value=Record(async_get=lambda _: Record(config_entry_id="one")))):
            self.assertEqual(tracker_matches(None, Record(config_entry_id="one"), client, records),
                             (["identity"], ["name"], ["first", "second"]))
            self.assertEqual(tracker_matches(None, Record(config_entry_id="different"), client, records)[2], [])
