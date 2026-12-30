"""Every connector is read the same way, and no integration is named outside its own file."""

from __future__ import annotations

import ast
import re
import unicodedata
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch
from uuid import UUID

from homeassistant.core import CoreState, State
from homeassistant.util.dt import utc_from_timestamp

from custom_components.ha_network_center.connectors import CONNECTORS, PLAIN, connector
from custom_components.ha_network_center.connectors.base import BY_MAC, WIFI, WIRED, ByDevice, Connector, Infrastructure, ReservationList, Tracker, Words
from custom_components.ha_network_center.model.models import Node, Source
from custom_components.ha_network_center.model.reservations import MAX_RESERVATIONS
from custom_components.ha_network_center.model.topology import Topology
from custom_components.ha_network_center.sources.access_points import Naming, unknown_access_points
from custom_components.ha_network_center.sources.link_quality import tracker_reading
from custom_components.ha_network_center.sources.network_sources import NetworkSources, client_band, connected_through
from custom_components.ha_network_center.sources.provider_settings import SourceStates
from custom_components.ha_network_center.sources.registry import follows_connection, names_by_mac
from custom_components.ha_network_center.sources.wifi import tracker_medium, wifi_report

from .examples import AP_MAC, AP_NAME, RESERVATIONS, TRACKERS

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = ROOT / "custom_components" / "ha_network_center"
TRACKER = "device_tracker.client"
ROUTER, ACCESS_POINT, CLIENT, OTHER = (UUID(int=number) for number in range(1, 5))


def tracked(attributes, state="home", at=100.0):
    return State(TRACKER, state, {"source_type": "router", **(attributes or {})}, last_reported=utc_from_timestamp(at))


def registry_of(domain):
    return SimpleNamespace(async_get=lambda _entity: SimpleNamespace(platform=domain, disabled_by=None, device_id="client"))


def device(*macs, via=None):
    return SimpleNamespace(connections={("mac", mac) for mac in macs}, via_device_id=via)


def devices_of(client_through="point", **more):
    """A device registry: the client, connected through the access point, which hangs from the router."""
    known = {"client": device(via=client_through), "point": device(AP_MAC, via="router"), "router": device("02:00:5e:10:00:0a"), **more}
    return SimpleNamespace(async_get=known.get)


def placed(topology, states, domain, now=101, sources=None, devices=None):
    """The network and the access point the tracker of the client gives it."""
    return (sources or NetworkSources(topology)).attachment(topology.nodes[CLIENT], states, registry_of(domain), now, devices or devices_of())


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
                self.assertEqual(placed(network(), {TRACKER: state}, domain), (str(ROUTER), None))

    def test_the_access_point_a_client_names_places_it_below_its_router_only(self):
        for domain, example in TRACKERS.items():
            for title, topology, expected in (
                ("the declared one", network(), str(ACCESS_POINT)),
                ("of another router's tree", network(Node(OTHER, "Second router", node_type="router"), parent=OTHER), None),
                ("two that match", network(Node(OTHER, AP_NAME, node_type="access_point", parent_id=ROUTER, mac_addresses=(AP_MAC,))), None),
                ("none that matches", network(name="Attic access point", macs=("02:00:5e:10:00:09",)), None),
            ):
                with self.subTest(domain=domain, access_point=title):
                    self.assertEqual(placed(topology, {TRACKER: tracked(example["wifi"])}, domain), (str(ROUTER), expected))

    def test_a_mac_address_written_another_way_and_a_declared_bssid_name_the_access_point(self):
        for written, declared in (("02-00-5E-10-00-01", {}), (AP_MAC, {"macs": (), "bssids": AP_MAC})):
            with self.subTest(written=written):
                topology = network(**declared)
                state = tracked({**TRACKERS["unifi"]["wifi"], "ap_mac": written})
                self.assertEqual(placed(topology, {TRACKER: state}, "unifi")[1], str(ACCESS_POINT))

    def test_the_device_a_client_is_connected_through_is_its_access_point_unless_it_is_the_router(self):
        for title, registry, expected in (
            ("an access point", devices_of(), AP_MAC),
            ("the router itself, which an integration names when it knows no better", devices_of("router"), None),
            ("nothing", devices_of(None), None),
            ("a device that left the registry", devices_of("gone"), None),
            ("an equipment without an address", devices_of(point=device(via="router")), None),
            ("an equipment with two addresses", devices_of(point=device(AP_MAC, "02:00:5e:10:00:02", via="router")), None),
            ("a client without a device", SimpleNamespace(async_get={}.get), None),
        ):
            with self.subTest(through=title):
                self.assertEqual(connected_through(registry, registry_of("livebox").async_get(TRACKER)), expected)
                state = tracked(TRACKERS["livebox"]["wifi"])
                self.assertEqual(placed(network(), {TRACKER: state}, "livebox", devices=registry), (str(ROUTER), expected and str(ACCESS_POINT)))
        self.assertIsNone(connected_through(None, registry_of("livebox").async_get(TRACKER)))
        self.assertIsNone(connected_through(devices_of(), None))

    def test_only_a_connector_that_says_so_reads_the_device_a_client_is_connected_through(self):
        # Most integrations write the router that lists the client there, whichever access point serves it.
        for domain in ("asusrouter", "fritz", "unifi", "tplink_router"):
            with self.subTest(domain=domain):
                self.assertEqual(placed(network(), {TRACKER: tracked({"connection": "wifi"})}, domain), (str(ROUTER), None))

    def test_a_client_that_moves_to_another_repeater_is_placed_there_at_the_next_reading(self):
        second = Node(OTHER, "Attic access point", node_type="access_point", parent_id=ROUTER, mac_addresses=("02:00:5e:10:00:02",))
        topology = network(second)
        sources, state = NetworkSources(topology), tracked(TRACKERS["livebox"]["wifi"])
        self.assertEqual(placed(topology, {TRACKER: state}, "livebox", 101, sources)[1], str(ACCESS_POINT))
        moved = devices_of("attic", attic=device("02:00:5e:10:00:02", via="router"))
        self.assertEqual(placed(topology, {TRACKER: state}, "livebox", 106, sources, moved)[1], str(OTHER))
        self.assertEqual(placed(topology, {TRACKER: state}, "livebox", 111, sources, devices_of("router"))[1], None,
                         "the box alone: the access point is not known any more")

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
                    self.assertIsNone(placed(topology, states, domain)[1])

    def test_a_partial_report_keeps_the_access_point_said_before(self):
        for domain, example in TRACKERS.items():
            topology = network()
            readings = NetworkSources(topology)
            placed(topology, {TRACKER: tracked(example["wifi"])}, domain, 101, readings)
            if "partial" not in example:
                self.assertIsNone(connector(domain).tracker.partial_without, domain)
                continue
            with self.subTest(domain=domain):
                later = tracked(example["partial"], at=110.0)
                self.assertTrue(connector(domain).tracker.incomplete(later.attributes))
                self.assertEqual(placed(topology, {TRACKER: later}, domain, 111, readings)[1], str(ACCESS_POINT))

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
                self.assertEqual([placed(topology, SourceStates(hass, disabled), domain)
                                  for disabled in ((), {domain})], [(str(ROUTER), str(ACCESS_POINT)), (None, None)])


    def test_an_access_point_the_integration_knows_by_name_and_address_is_never_asked_about(self):
        """The contract of an access point: its name and its MAC address, and its clients find it whatever its record is called."""
        for domain, example in TRACKERS.items():
            with self.subTest(domain=domain):
                source, topology = connector(domain), network(name="Our own name")
                rule = source.tracker.access_point
                named = AP_MAC if isinstance(rule, ByDevice) else example["wifi"][rule.attribute]
                naming = Naming(topology.nodes[CLIENT], str(ROUTER), source, "entry", named)
                known = self.known(domain, example["knows"])
                self.assertEqual(known, {AP_MAC: [AP_NAME]}, "Home Assistant defines where an integration says it")
                fills, questions = unknown_access_points(topology, [naming], lambda _entry, known=known: known, {})
                self.assertFalse([question for question in questions if question["state"] == "ask"])
                if isinstance(rule, BY_MAC):
                    self.assertEqual((fills, questions), ([], []), "the address alone names it")
                else:
                    self.assertEqual([(fill["node_id"], fill["name"]) for fill in fills], [(str(ACCESS_POINT), AP_NAME)])

    @staticmethod
    def known(domain, example):
        """What ``names_by_mac`` reads of an integration that has this one tracker, or this one device."""
        module = "custom_components.ha_network_center.sources.registry."
        hass = MagicMock()
        hass.states.get.return_value = tracked(example["tracker"]) if "tracker" in example else None
        entities = [SimpleNamespace(domain="device_tracker", entity_id=TRACKER, platform=domain)] if "tracker" in example else []
        devices = [SimpleNamespace(name=example["device"], connections={("mac", AP_MAC)}, identifiers=set())] if "device" in example else []
        with patch(module + "er.async_entries_for_config_entry", return_value=entities), patch(module + "er.async_get"), \
                patch(module + "dr.async_entries_for_config_entry", return_value=devices), patch(module + "dr.async_get"):
            return names_by_mac(hass, "entry")


class FormatTests(TestCase):
    """What the format itself allows, on integrations that do not exist."""

    def test_the_common_words_need_no_connector(self):
        for attributes, medium, band in (
            ({"connection": "ethernet", "frequency_band": "Wired"}, WIRED, None), ({"connection_type": "LAN", "band": "5G"}, WIRED, None),
            ({"connection": "guestwifi", "frequency_band": "2.4GHz"}, WIFI, 2.4), ({"connection_type": "WLAN"}, WIFI, None),
            ({"wifi": "Main", "band": "5 GHz"}, WIFI, 5), ({"connection_type": "5 GHz-2"}, WIFI, 5), ({"band": 6}, WIFI, 6),
            ({"ssid": "Demo-Home"}, WIFI, None), ({"band": "MLO"}, None, None), ({"connection": True, "band": None}, None, None), ({}, None, None),
            # What stands for the absence of a network names none, and a bare number says nothing of a connection.
            ({"ssid": "<unknown ssid>"}, None, None), ({"ssid": "unknown"}, None, None), ({"ssid": "off"}, None, None), ({"ssid": 5}, None, None),
            ({"connection": 5}, None, None), ({"connection": "2.4"}, None, None), ({"connection": "5G"}, WIFI, 5), ({"connection_type": "5"}, WIFI, 5),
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
        numbered = Tracker(link=Words("connection", {"1": WIFI}))
        self.assertEqual((numbered.read_medium({"connection": 1}), numbered.read_medium({"connection": 2})), (WIFI, None), "its own words may be numbers")

    def test_what_an_integration_leaves_out_of_its_own_attribute_is_read_in_the_common_ones(self):
        own = Tracker(link=Words("connection", {"host": WIFI}), band=Words("radio", {"ng": 2.4}))
        self.assertEqual(own.read_medium({"connection_type": "wired"}), WIRED)
        self.assertEqual(own.read_band({"radio": "ng", "band": "5G"}), 2.4, "its own attribute first")
        self.assertEqual(own.read_band({"radio": "new", "band": "5G"}), 5)

    def test_equipment_may_be_told_by_what_only_clients_have(self):
        rule = Tracker(infrastructure=Infrastructure(client_marks=frozenset({"oui", "name"})))
        self.assertTrue(rule.follows_infrastructure({"mac": AP_MAC}))
        self.assertFalse(rule.follows_infrastructure({"mac": AP_MAC, "name": "Tablet"}))
        self.assertFalse(rule.follows_infrastructure({"mac": AP_MAC, "oui": ""}), "an empty mark is one")
        self.assertFalse(rule.follows_infrastructure({}), "an unavailable tracker says nothing of what it follows")

    def test_a_rate_is_a_figure_that_can_be_one(self):
        rates = connector("tplink_router").tracker.read_rates
        for value in (True, None, "866000", 0, -1, float("nan"), float("inf"), 10**12):
            self.assertEqual(rates({"tx_rate": value, "rx_rate": 780000}), (None, 780.0), value)

    def test_a_tracker_offline_is_told_apart_by_the_kind_the_registry_keeps(self):
        lists, position = (SimpleNamespace(capabilities={"tracking_type": kind}) for kind in ("connection", "position"))
        self.assertTrue(follows_connection(SimpleNamespace(capabilities=None), tracked({})))
        self.assertTrue(follows_connection(lists, None))
        self.assertTrue(follows_connection(lists, State(TRACKER, "unavailable")))
        self.assertFalse(follows_connection(position, State(TRACKER, "unavailable")))
        self.assertFalse(follows_connection(SimpleNamespace(capabilities=None), None))
        self.assertFalse(follows_connection(lists, State(TRACKER, "home", {"source_type": "bluetooth_le"})), "what it says now wins")


class WordTests(TestCase):
    """The words of each integration, one by one: the example of a connector shows one of them."""

    def test_every_word_of_a_connector_means_what_it_says(self):
        for domain, attribute, words in (
            ("tplink_router", "connection", {"host": (WIFI, None), "iot": (WIFI, None), "guest": (WIFI, None), "wired": (WIRED, None)}),
            ("unifi", "radio", {"ng": (WIFI, 2.4), "na": (WIFI, 5), "6e": (WIFI, 6)}),
        ):
            for word, expected in words.items():
                with self.subTest(domain=domain, word=word):
                    source = connector(domain).tracker
                    self.assertEqual((source.read_medium({attribute: word}), source.read_band({attribute: word})), expected)

    def test_a_scan_of_the_network_ranks_below_the_list_of_a_router(self):
        self.assertEqual({domain for domain, found in CONNECTORS.items() if found.tracker.scan}, {"nmap_tracker", "ping"})


class ReservationTests(TestCase):
    def test_the_addresses_a_router_keeps_are_read_whole(self):
        self.assertEqual({domain for domain, found in CONNECTORS.items() if found.reservations}, set(RESERVATIONS))
        for domain, example in RESERVATIONS.items():
            with self.subTest(domain=domain):
                rule = connector(domain).reservations
                self.assertEqual((rule.sensor, rule.read(example["attributes"])), (example["sensor"], example["means"]))

    def test_an_item_that_cannot_be_read_is_left_out_alone(self):
        rule = ReservationList("kept", "items")
        good = {"mac": "02:00:5e:10:00:21", "ip": "192.168.1.57", "name": " a\n\u202eb "}
        broken = [None, 3, "x", {}, {"mac": 5, "ip": "192.168.1.1"}, {"mac": "02:00:5e:10:00:22"}, {"mac": "02:00:5e:10:00:22", "ip": "8.8.8.8"},
                  {"mac": "02:00:5e:10:00:22", "ip": 10 ** 400}, {"mac": "ff:ff:ff:ff:ff:ff", "ip": "192.168.1.2"},
                  {"mac": "02:00:5e:10:00:22", "ip": "192.168.1.58", "enabled": "yes"}]
        self.assertEqual(rule.read({"items": [*broken, good, {**good, "ip": "192.168.1.99"}]}), {"02:00:5e:10:00:21": ("192.168.1.57", "a b")})
        self.assertEqual(rule.read({"items": [{**good, "name": 5}]}), {"02:00:5e:10:00:21": ("192.168.1.57", "")})
        for absent in ({}, {"items": None}, {"items": "x"}, {"items": {"a": 1}}):
            self.assertIsNone(rule.read(absent), absent)
        many = [{"mac": f"02:00:5e:{index >> 16:02x}:{index >> 8 & 255:02x}:{index & 255:02x}", "ip": "192.168.1.9"} for index in range(MAX_RESERVATIONS + 5)]
        self.assertEqual(len(rule.read({"items": many})), MAX_RESERVATIONS)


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

    def test_each_list_of_the_catalogues_is_in_alphabetical_order(self):
        # Without case nor accents; the row of all the other integrations closes its list.
        others = {"Other router integrations", "Les autres intégrations de routeur"}

        def order(name: str) -> tuple[bool, str]:
            plain = unicodedata.normalize("NFD", name.casefold())
            return name in others, "".join(char for char in plain if not unicodedata.combining(char))

        for page, title in (("README.md", "## Supported integrations"), ("docs/fr/README.md", "## Intégrations prises en charge")):
            section = (ROOT / page).read_text().split(f"{title}\n", 1)[1].split("\n## ", 1)[0]
            lists = re.findall(r"^\| ---.*\n((?:\|.*(?:\n|$))+)", section, re.M)
            self.assertEqual(len(lists), 6, page)
            for rows in lists:
                names = [re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", row.split("|")[1]).strip() for row in rows.splitlines()]
                self.assertEqual(names, sorted(names, key=order), page)

    def test_no_integration_that_has_a_connector_is_named_elsewhere_in_the_code(self):
        # What a record stores under the name of an integration belongs to the declared network, and
        # "ping" is also the program the on-demand check runs, and two functions of the agent share the name of an integration.
        allowed = {("model/models.py", Source.KUMA.value), ("addresses/on_demand.py", "ping"), ("agents/messages.py", "ping"),
                   ("agents/messages.py", "upnp")}
        found = set()
        for path in PACKAGE.rglob("*.py"):
            name = path.relative_to(PACKAGE).as_posix()
            if name.startswith("connectors/"):
                continue
            found |= {(name, node.value) for node in ast.walk(ast.parse(path.read_text()))
                      if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in CONNECTORS}
        self.assertEqual(found, allowed)
