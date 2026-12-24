"""Read actual Home Assistant state shapes through the network adapter boundary."""

from dataclasses import replace
from types import SimpleNamespace
from unittest import TestCase
from uuid import UUID

from homeassistant.core import State
from homeassistant.util.dt import utc_from_timestamp

from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.sources.network_sources import NetworkSources
from custom_components.ha_network_center.model.topology import Topology


def sample(entity, value, time=100, **attributes):
    return State(entity, value, attributes, last_reported=utc_from_timestamp(time))


class NetworkSourceTests(TestCase):
    def setUp(self):
        self.router = Node(UUID(int=1), "Router", node_type="router")
        self.ap = Node(UUID(int=2), "AP", node_type="access_point", parent_id=self.router.node_id,
                       radio_bssids="02:00:00:00:00:02")
        self.client = Node(UUID(int=3), "Client", router_tracker="device_tracker.client",
                           tracker_router_id=self.router.node_id, bssid_entity="sensor.radio",
                           network_max_age=20)
        self.sources = NetworkSources(Topology((self.router, self.ap, self.client)))
        self.states = {}
        self.registry = SimpleNamespace(async_get=lambda _: SimpleNamespace(platform=self.platform))

    def read(self, now):
        return self.sources.attachment(self.client, self.states, self.registry, now)

    def test_livebox_wired_tracker_and_independent_radio(self):
        self.platform = "livebox"
        self.states["device_tracker.client"] = sample("device_tracker.client", "home", connection="ethernet")
        self.assertEqual(self.read(101), (str(self.router.node_id), None))
        self.states["sensor.radio"] = sample("sensor.radio", "02-00-00-00-00-02")
        self.assertEqual(self.read(102), (str(self.router.node_id), str(self.ap.node_id)))
        self.states.clear()
        self.assertEqual(self.read(119), (str(self.router.node_id), str(self.ap.node_id)))
        self.assertEqual(self.read(120), (None, None))

    def test_tplink_association_conflict_and_disconnect(self):
        self.platform = "tplink_router"
        tracker = self.client.router_tracker
        self.states[tracker] = sample(tracker, "home", connection="host", ap_name="AP")
        self.assertEqual(self.read(101)[1], str(self.ap.node_id))
        self.states[tracker] = sample(tracker, "home", 102, connection="host", ap_name="Router")
        self.states["sensor.radio"] = sample("sensor.radio", self.ap.radio_bssids, 102)
        self.assertEqual(self.read(103), (str(self.router.node_id), None))
        self.states[tracker] = sample(tracker, "not_home", 104)
        self.states["sensor.radio"] = sample("sensor.radio", "disconnected", 104)
        self.assertEqual(self.read(105), (None, None))

    def test_reported_ap_names_are_scoped_and_unambiguous(self):
        self.platform = "tplink_router"
        ap = replace(self.ap, reported_ap_name="Upstairs")
        remote = replace(ap, node_id=UUID(int=4), parent_id=None, radio_bssids="")
        self.sources = NetworkSources(Topology((self.router, ap, self.client, remote)))
        tracker = self.client.router_tracker
        self.states[tracker] = sample(tracker, "home", connection="host", ap_name=" upstairs ")
        self.assertEqual(self.read(101)[1], str(ap.node_id))
        self.sources = NetworkSources(Topology((self.router, ap, self.client, replace(remote, parent_id=self.router.node_id))))
        self.assertEqual(self.read(102), (str(self.router.node_id), None))
        router = replace(self.router, reported_ap_name="*Router")
        self.sources = NetworkSources(Topology((router, ap, self.client)))
        self.states[tracker] = sample(tracker, "home", connection="host", ap_name="*Router")
        self.assertEqual(self.read(103)[1], str(router.node_id))

    def test_missing_access_point_detail_names_the_router_and_cause(self):
        self.platform = "tplink_router"
        topology = Topology((self.router, self.ap, self.client))
        tracker = self.client.router_tracker
        options = {}
        missing = lambda: NetworkSources.missing_ap_detail(  # noqa: E731
            topology, self.states, self.registry, lambda _entry: options)
        self.assertEqual(missing(), [])
        self.states[tracker] = sample(tracker, "home", connection="host")
        told = {"router_id": str(self.router.node_id), "domain": "tplink_router", "integration": "TP-Link Router",
                "option": {"en": "Collect ap_name/signal of EasyMesh clients", "fr": "Collecter ap_name/signal des clients EasyMesh"}}
        self.assertEqual(missing(), [{**told, "cause": "option_off"}])
        # With the EasyMesh collection on and still no access point, the collection has stopped.
        options["support_mesh_clients"] = True
        self.assertEqual(missing(), [{**told, "cause": "collection_stopped"}])
        self.states[tracker] = sample(tracker, "home", connection="host", ap_name="AP")
        self.assertEqual(missing(), [])
        # Wired clients, absent clients and other platforms never carry an access point.
        self.states[tracker] = sample(tracker, "home", connection="wired")
        self.assertEqual(missing(), [])
        self.states[tracker] = sample(tracker, "not_home", connection="host")
        self.assertEqual(missing(), [])
        self.platform = "livebox"
        self.states[tracker] = sample(tracker, "home", connection="host")
        self.assertEqual(missing(), [])

    def test_band_changes_independently_of_parent(self):
        entity = self.client.router_tracker
        for attributes, expected in [
            ({"band": "2G"}, 2.4), ({"frequency_band": "5GHz"}, 5),
            ({"connection_type": "5 GHz-2"}, 5), ({"band": "6G"}, 6),
            ({"band": "MLO"}, None), ({"connection": "wired", "band": "5G"}, None),
        ]:
            with self.subTest(attributes=attributes):
                self.states[entity] = sample(entity, "home", **attributes)
                self.assertEqual(self.sources.band(self.client, self.states, 101)[0], expected)
        self.states[entity] = sample(entity, "not_home", band="6G")
        self.assertEqual(self.sources.band(self.client, self.states, 101), (None, None))

    def test_single_band_radio_requires_an_available_client_bssid(self):
        ap = replace(self.ap, radio_bssids=self.ap.radio_bssids + "@2.4")
        sources = NetworkSources(Topology((ap, self.router, self.client)))
        entity = self.client.bssid_entity
        self.states[entity] = sample(entity, self.ap.radio_bssids)
        self.assertEqual(sources.band(self.client, self.states, 101), (2.4, "bssid"))
        # A BSSID sensor publishes on change: an old value holds while the entity is available.
        self.assertEqual(sources.band(self.client, self.states, 120), (2.4, "bssid"))
        self.states[entity] = sample(entity, "unavailable")
        self.assertEqual(sources.band(self.client, self.states, 120), (None, None))
        self.states[entity] = sample(entity, self.ap.radio_bssids)
        self.assertEqual(sources.band(replace(self.client, link="wired"), self.states, 101), (None, None))
        with self.assertRaises(ValueError):
            Topology((self.router, replace(ap, radio_bssids=self.ap.radio_bssids + "@8")))

    def test_invalid_bindings_and_ambiguous_radios(self):
        for node in (replace(self.client, router_tracker=None),
                     replace(self.client, tracker_router_id=self.client.node_id),
                     replace(self.client, radio_bssids=self.ap.radio_bssids),
                     replace(self.client, node_type="router", radio_bssids="invalid"),
                     replace(self.client, node_type="router", radio_bssids=self.ap.radio_bssids)):
            with self.subTest(node=node), self.assertRaises(ValueError):
                Topology((self.router, self.ap, node))
