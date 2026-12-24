"""Every connector is read the same way, and no integration is named outside its own file."""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import UUID

from homeassistant.core import CoreState, State
from homeassistant.util.dt import utc_from_timestamp

from custom_components.ha_network_center.connectors import CONNECTORS, PLAIN, connector
from custom_components.ha_network_center.connectors.base import WIFI, WIRED, Connector, Infrastructure, Tracker, Words
from custom_components.ha_network_center.model.models import Node, Source
from custom_components.ha_network_center.model.topology import Topology
from custom_components.ha_network_center.sources.link_quality import tracker_reading
from custom_components.ha_network_center.sources.network_sources import NetworkSources, client_band
from custom_components.ha_network_center.sources.provider_settings import SourceStates
from custom_components.ha_network_center.sources.registry import follows_connection
from custom_components.ha_network_center.sources.wifi import tracker_medium, wifi_report

from .examples import AP_MAC, AP_NAME, TRACKERS

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "custom_components" / "ha_network_center"
TRACKER = "device_tracker.client"
ROUTER, ACCESS_POINT, CLIENT, OTHER = (UUID(int=number) for number in range(1, 5))


def tracked(attributes, state="home", at=100.0):
    return State(TRACKER, state, {"source_type": "router", **(attributes or {})}, last_reported=utc_from_timestamp(at))


def registry_of(domain):
    return SimpleNamespace(async_get=lambda _entity: SimpleNamespace(platform=domain, disabled_by=None))


def network(*more, name=AP_NAME, macs=(AP_MAC,), bssids="", parent=ROUTER):
    """A router, an access point below it and the client that router reports."""
    return Topology((
        Node(ROUTER, "Router", node_type="router"),
        Node(ACCESS_POINT, name, node_type="access_point", parent_id=parent, mac_addresses=macs, radio_bssids=bssids),
        Node(CLIENT, "Client", router_tracker=TRACKER, tracker_router_id=ROUTER, network_max_age=300), *more))


class TrackerTests(TestCase):
    """The same checks on the trackers of every connector that reads them its own way."""

    def test_every_connector_that_reads_trackers_has_its_example(self):
        self.assertEqual({domain for domain, found in CONNECTORS.items() if found.tracker != Tracker() and not found.tracker.scan}, set(TRACKERS))

    def test_a_client_on_wifi_reads_whole(self):
        for domain, example in TRACKERS.items():
            with self.subTest(domain=domain):
                source, state, reads = connector(domain), tracked(example["wifi"]), example["reads"]
                self.assertEqual(tracker_medium(state, source), WIFI)
                self.assertEqual(client_band(state, 101, 300, source), reads["band"])
                self.assertEqual(source.tracker.read_rates(state.attributes), reads["rates"])
                self.assertFalse(source.tracker.incomplete(state.attributes))
                self.assertFalse(source.tracker.follows_infrastructure(state.attributes))
                report = wifi_report(network(), {TRACKER: state}, 101, registry=registry_of(domain))[CLIENT]
                self.assertEqual((report["observed_ssid"], report["reported_medium"]), (reads["network"], WIFI))

    def test_a_client_on_a_cable_has_neither_band_nor_access_point(self):
        for domain, example in TRACKERS.items():
            if (attributes := example["wired"]) is None:
                continue
            with self.subTest(domain=domain):
                source, state = connector(domain), tracked(attributes)
                self.assertEqual((tracker_medium(state, source), client_band(state, 101, 300, source)), (WIRED, None))
                self.assertFalse(source.tracker.incomplete(attributes), "a cable has nothing more to say")
                self.assertEqual(tracker_reading(state, domain, 101, 300), {})
                placed = NetworkSources(network()).attachment(network().nodes[CLIENT], {TRACKER: state}, registry_of(domain), 101)
                self.assertEqual(placed, (str(ROUTER), None))

    def test_the_access_point_a_client_names_places_it_below_its_router_only(self):
        for domain, example in TRACKERS.items():
            for title, topology, expected in (
                ("the declared one", network(), str(ACCESS_POINT)),
                ("of another router's tree", network(Node(OTHER, "Second router", node_type="router"), parent=OTHER), None),
                ("two that match", network(Node(OTHER, AP_NAME, node_type="access_point", parent_id=ROUTER, mac_addresses=(AP_MAC,))), None),
                ("none that matches", network(name="Attic access point", macs=("02:00:5e:10:00:09",)), None),
            ):
                with self.subTest(domain=domain, access_point=title):
                    placed = NetworkSources(topology).attachment(topology.nodes[CLIENT], {TRACKER: tracked(example["wifi"])}, registry_of(domain), 101)
                    self.assertEqual(placed, (str(ROUTER), expected))

    def test_a_mac_address_written_another_way_and_a_declared_bssid_name_the_access_point(self):
        for written, declared in (("02-00-5E-10-00-01", {}), (AP_MAC, {"macs": (), "bssids": AP_MAC})):
            with self.subTest(written=written):
                topology = network(**declared)
                state = tracked({**TRACKERS["unifi"]["wifi"], "ap_mac": written})
                self.assertEqual(NetworkSources(topology).attachment(topology.nodes[CLIENT], {TRACKER: state}, registry_of("unifi"), 101)[1], str(ACCESS_POINT))

    def test_an_absent_an_unavailable_and_an_old_report_say_nothing(self):
        for domain, example in TRACKERS.items():
            source = connector(domain)
            for title, state in (("absent", tracked(example["wifi"], "not_home")), ("unavailable", tracked({}, "unavailable")),
                                 ("old", tracked(example["wifi"], at=-500.0)), ("missing", None)):
                with self.subTest(domain=domain, report=title):
                    self.assertIsNone(client_band(state, 101, 300, source))
                    self.assertEqual(tracker_reading(state, domain, 101, 300), {})
                    states = {} if state is None else {TRACKER: state}
                    topology = network()
                    self.assertIsNone(NetworkSources(topology).attachment(topology.nodes[CLIENT], states, registry_of(domain), 101)[1])

    def test_a_partial_report_keeps_the_access_point_said_before(self):
        for domain, example in TRACKERS.items():
            topology = network()
            readings, client = NetworkSources(topology), topology.nodes[CLIENT]
            readings.attachment(client, {TRACKER: tracked(example["wifi"])}, registry_of(domain), 101)
            if "partial" not in example:
                self.assertIsNone(connector(domain).tracker.partial_without, domain)
                continue
            with self.subTest(domain=domain):
                later = tracked(example["partial"], at=110.0)
                self.assertTrue(connector(domain).tracker.incomplete(later.attributes))
                self.assertEqual(readings.attachment(client, {TRACKER: later}, registry_of(domain), 111)[1], str(ACCESS_POINT))

    def test_the_tracker_of_an_access_point_is_not_a_client(self):
        for domain, example in TRACKERS.items():
            rule = connector(domain).tracker
            self.assertEqual(rule.follows_infrastructure(example.get("equipment", {})), "equipment" in example, domain)

    def test_a_source_turned_off_is_read_by_nothing(self):
        for domain, example in TRACKERS.items():
            with self.subTest(domain=domain), patch("custom_components.ha_network_center.sources.provider_settings.er.async_get",
                                                    return_value=registry_of(domain)):
                hass = MagicMock(state=CoreState.running)
                hass.states.get.return_value = tracked(example["wifi"])
                topology = network()
                self.assertEqual([NetworkSources(topology).attachment(topology.nodes[CLIENT], SourceStates(hass, disabled), registry_of(domain), 101)
                                  for disabled in ((), {domain})], [(str(ROUTER), str(ACCESS_POINT)), (None, None)])


class FormatTests(TestCase):
    """What the format itself allows, on integrations that do not exist."""

    def test_the_common_words_need_no_connector(self):
        for attributes, medium, band in (
            ({"connection": "ethernet", "frequency_band": "Wired"}, WIRED, None), ({"connection_type": "LAN", "band": "5G"}, WIRED, None),
            ({"connection": "guestwifi", "frequency_band": "2.4GHz"}, WIFI, 2.4), ({"connection_type": "WLAN"}, WIFI, None),
            ({"wifi": "Main", "band": "5 GHz"}, WIFI, 5), ({"connection_type": "5 GHz-2"}, WIFI, 5), ({"band": 6}, WIFI, 6),
            ({"ssid": "Demo-Home"}, WIFI, None), ({"band": "MLO"}, None, None), ({"connection": True, "band": None}, None, None), ({}, None, None),
        ):
            with self.subTest(attributes=attributes):
                self.assertEqual((PLAIN.tracker.read_medium(attributes), PLAIN.tracker.read_band(attributes)), (medium, band))
        self.assertIs(connector("unknown_router"), PLAIN)
        self.assertIs(connector(None), PLAIN)

    def test_one_word_may_say_wifi_and_the_band_and_an_unknown_one_says_nothing(self):
        mesh = Tracker(link=Words("connection_type", {"band2_4": 2.4, "band5": 5}), infrastructure=Infrastructure("device_type", frozenset({"node"})))
        self.assertEqual((mesh.read_medium({"connection_type": "Band5"}), mesh.read_band({"connection_type": "Band5"})), (WIFI, 5))
        self.assertEqual((mesh.read_medium({"connection_type": "wired"}), mesh.read_band({"connection_type": "wired"})), (WIRED, None))
        self.assertIsNone(mesh.read_medium({"connection_type": "band9"}))
        self.assertTrue(mesh.follows_infrastructure({"device_type": "Node"}))
        self.assertFalse(mesh.follows_infrastructure({"device_type": "client"}))
        self.assertFalse(mesh.follows_infrastructure({}))

    def test_a_tracker_offline_is_told_apart_by_the_kind_the_registry_keeps(self):
        lists, position = (SimpleNamespace(capabilities={"tracking_type": kind}) for kind in ("connection", "position"))
        self.assertTrue(follows_connection(SimpleNamespace(capabilities=None), tracked({})))
        self.assertTrue(follows_connection(lists, None))
        self.assertTrue(follows_connection(lists, State(TRACKER, "unavailable")))
        self.assertFalse(follows_connection(position, State(TRACKER, "unavailable")))
        self.assertFalse(follows_connection(SimpleNamespace(capabilities=None), None))
        self.assertFalse(follows_connection(lists, State(TRACKER, "home", {"source_type": "bluetooth_le"})), "what it says now wins")


class CatalogueTests(TestCase):
    """The folder, its list, the documentation and the rest of the code agree."""

    def test_every_file_is_in_the_list_under_the_name_of_its_integration(self):
        files = {path.stem for path in (PACKAGE / "connectors").glob("*.py")} - {"__init__", "base"}
        self.assertEqual(files, set(CONNECTORS))
        for domain, found in CONNECTORS.items():
            self.assertIsInstance(found, Connector)
            self.assertTrue(found.domain == domain and found.name, domain)

    def test_every_connector_is_in_both_catalogues(self):
        for page in ("README.md", "docs/fr/README.md"):
            text = (ROOT / page).read_text()
            for domain in CONNECTORS:
                self.assertTrue(f"/integrations/{domain}/" in text or CONNECTORS[domain].name in text, f"{domain} is missing from {page}")

    def test_no_integration_that_has_a_connector_is_named_elsewhere_in_the_code(self):
        # What a record stores under the name of an integration belongs to the declared network, and
        # "ping" is also the program the on-demand check runs.
        allowed = {("model/models.py", Source.KUMA.value), ("addresses/on_demand.py", "ping")}
        found = set()
        for path in PACKAGE.rglob("*.py"):
            name = path.relative_to(PACKAGE).as_posix()
            if name.startswith("connectors/"):
                continue
            found |= {(name, node.value) for node in ast.walk(ast.parse(path.read_text()))
                      if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in CONNECTORS}
        self.assertEqual(found, allowed)
