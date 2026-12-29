"""The access points a router names while no record answers to them: what is certain, what is asked, what is proposed."""

from __future__ import annotations

import random
from types import SimpleNamespace
from unittest import TestCase
from uuid import UUID

from homeassistant.core import State
from homeassistant.util.dt import utc_from_timestamp

from custom_components.ha_network_center.connectors import connector
from custom_components.ha_network_center.model.access_point_names import MAX_NAMES, serves_below, tree_records, with_name
from custom_components.ha_network_center.model.models import Node
from custom_components.ha_network_center.model.topology import Topology
from custom_components.ha_network_center.model.refresh_readings import RefreshReadings
from custom_components.ha_network_center.runtime.coordinator import Runtime
from custom_components.ha_network_center.sources.access_points import MAX_QUESTIONS, Naming, questions_left, unknown_access_points

BOX, UPSTAIRS, GARAGE, SECOND, PHONE, TABLET, SPEAKER, SPARE = (UUID(int=number) for number in range(1, 9))
MAC = "02:00:5e:10:00:61"
BY_NAME, BY_MAC = connector("fritz"), connector("unifi")


def tree(*more, box="Box", upstairs="Upstairs", garage="Garage", **changes):
    """A box with its radio, two access points below it, and three clients it reports."""
    values = {BOX: {"name": box, "node_type": "router", "is_root": True},
              UPSTAIRS: {"name": upstairs, "node_type": "access_point", "parent_id": BOX},
              GARAGE: {"name": garage, "node_type": "access_point", "parent_id": BOX},
              **{node: {"name": name, "router_tracker": f"device_tracker.{name.lower()}", "tracker_router_id": BOX, "network_max_age": 300}
                 for node, name in ((PHONE, "Phone"), (TABLET, "Tablet"), (SPEAKER, "Speaker"))}}
    for node, change in changes.items():
        values[globals()[node]].update(change)
    return Topology((*(Node(node, **fields) for node, fields in values.items()), *more))


def asked(topology, named, *, source=BY_NAME, clients=(PHONE, TABLET, SPEAKER), devices=None, heard=None, left=()):
    """What is certain and what is asked when clients name an access point; ``named`` may differ per client."""
    names = named if isinstance(named, dict) else dict.fromkeys(clients, named)
    fills, questions = unknown_access_points(
        topology, [Naming(topology.nodes[node], str(BOX), source, "entry", name) for node, name in names.items()],
        lambda _entry: devices or {}, heard or {})
    return fills, questions_left(questions, left)


class QuestionTests(TestCase):
    def one(self, *args, **kwargs):
        fills, questions = asked(*args, **kwargs)
        self.assertEqual((len(fills), len(questions)), (0, 1))
        return questions[0]

    def test_a_name_no_record_has_is_asked_once_for_all_its_clients(self):
        question = self.one(tree(), "fritz.box")
        self.assertEqual({key: value for key, value in question.items() if key != "suggestion"}, {
            "router_id": str(BOX), "reported": "fritz.box", "by": "name", "integration": "FRITZ!Box Tools", "state": "ask",
            "node_ids": sorted(map(str, (PHONE, TABLET, SPEAKER)))})
        self.assertEqual(asked(tree(), {PHONE: "fritz.box", TABLET: " FRITZ.box "})[1][0]["node_ids"], sorted(map(str, (PHONE, TABLET))),
                         "written another way, it is the same access point")

    def test_a_name_a_record_answers_to_is_not_asked(self):
        for title, topology in (("its own name", tree(box="fritz.box")), ("the name its router gives", tree(BOX={"reported_ap_name": "Main\nfritz.box"}))):
            with self.subTest(title):
                self.assertEqual(asked(topology, "fritz.box"), ([], []))

    def test_the_name_given_by_the_router_wins_over_the_name_of_another_record(self):
        topology = tree(upstairs="fritz.box", BOX={"reported_ap_name": "fritz.box"})
        self.assertEqual(topology.declared_radios.ap_names[str(BOX), "fritz.box"], [str(BOX)])

    def test_nobody_waits_nothing_is_asked(self):
        placed = {"parent_id": UPSTAIRS}
        self.assertEqual(asked(tree(PHONE=placed, TABLET=placed, SPEAKER=placed), "fritz.box"), ([], []))

    def test_an_answer_i_do_not_know_keeps_the_clients_out_and_proposes_nothing(self):
        question = self.one(tree(), "fritz.box", left={(str(BOX), "fritz.box")})
        self.assertEqual(question["state"], "left")
        self.assertNotIn("suggestion", question)

    def test_the_questions_are_bounded_the_most_clients_first(self):
        many = [Node(UUID(int=100 + number), f"Client {number}", tracker_router_id=BOX, router_tracker=f"device_tracker.c{number}") for number in range(40)]
        topology = tree(*many)
        names = {node.node_id: f"point {number}" for number, node in enumerate(many)} | {PHONE: "busy", TABLET: "busy"}
        questions = asked(topology, names)[1]
        self.assertEqual((len(questions), questions[0]["reported"]), (MAX_QUESTIONS, "busy"))


class CertainTests(TestCase):
    def test_the_address_the_integration_gives_with_the_name_designates_the_record(self):
        fills, questions = asked(tree(UPSTAIRS={"mac_addresses": (MAC,)}), "repeater", devices={MAC: ["Repeater"]})
        self.assertEqual(fills, [{"node_id": str(UPSTAIRS), "router_id": str(BOX), "name": "repeater", "source": "fritz", "count": 3}])
        self.assertEqual([question["state"] for question in questions], ["certain"], "its clients are not asked about meanwhile")
        self.assertEqual(asked(tree(UPSTAIRS={"radio_bssids": MAC}), "repeater", devices={MAC: ["Repeater"]})[0][0]["node_id"], str(UPSTAIRS))

    def test_two_records_of_one_name_are_told_apart_by_the_address(self):
        fills, _ = asked(tree(upstairs="Hall", garage="Hall", GARAGE={"mac_addresses": (MAC,)}), "hall", devices={MAC: ["Hall"]})
        self.assertEqual(fills[0]["node_id"], str(GARAGE))

    def test_a_device_that_shares_the_name_or_two_access_points_prove_nothing(self):
        speaker = "02:00:5e:10:00:70"
        fills, _ = asked(tree(UPSTAIRS={"mac_addresses": (MAC,)}, SPEAKER={"mac_addresses": (speaker,)}), "repeater",
                         devices={MAC: ["Repeater"], speaker: ["repeater"]})
        self.assertEqual(fills[0]["node_id"], str(UPSTAIRS), "a speaker of that name is no access point")
        fills, questions = asked(tree(UPSTAIRS={"mac_addresses": (MAC,)}, GARAGE={"mac_addresses": (speaker,)}), "repeater",
                                 devices={MAC: ["Repeater"], speaker: ["repeater"]})
        self.assertEqual((fills, questions[0]["state"]), ([], "ask"))

    def test_an_answer_i_do_not_know_gives_way_to_a_certainty(self):
        fills, _ = asked(tree(UPSTAIRS={"mac_addresses": (MAC,)}), "repeater", devices={MAC: ["Repeater"]}, left={(str(BOX), "repeater")})
        self.assertEqual(len(fills), 1)


class SuggestionTests(TestCase):
    def suggested(self, *args, **kwargs):
        return asked(*args, **kwargs)[1][0].get("suggestion")

    def test_the_last_access_point_nobody_named_is_proposed(self):
        names = {PHONE: "fritz.box", TABLET: "upstairs", SPEAKER: "garage"}
        self.assertEqual(self.suggested(tree(), names), {"node_id": str(BOX), "reason": "only"})
        self.assertIsNone(self.suggested(tree(), {PHONE: "fritz.box", TABLET: "upstairs"}), "two are left: nothing is proposed")

    def test_the_clients_already_placed_tell_which_one_it_is(self):
        topology = tree(PHONE={"parent_id": GARAGE}, TABLET={"parent_id": GARAGE})
        self.assertEqual(self.suggested(topology, "point"), {"node_id": str(GARAGE), "reason": "declared", "count": 2})
        self.assertIsNone(self.suggested(tree(PHONE={"parent_id": GARAGE}, TABLET={"parent_id": UPSTAIRS}), "point"), "they disagree")

    def test_a_clear_majority_heard_by_the_listener_proposes_it(self):
        heard = {PHONE: str(UPSTAIRS), TABLET: str(UPSTAIRS), SPEAKER: str(GARAGE)}
        self.assertEqual(self.suggested(tree(), "point", heard=heard), {"node_id": str(UPSTAIRS), "reason": "heard", "count": 2})
        self.assertIsNone(self.suggested(tree(), "point", heard={PHONE: str(UPSTAIRS), TABLET: str(GARAGE)}))

    def test_a_record_that_is_not_yet_an_access_point_is_proposed(self):
        for title, spare, reason, devices in (
            ("its address", {"name": "Repeater", "mac_addresses": (MAC,)}, "mac", {MAC: ["point"]}),
            ("its name", {"name": "Point"}, "name", {}),
            ("an access point that hangs from nothing", {"name": "Point", "node_type": "access_point"}, "name", {}),
        ):
            with self.subTest(title):
                self.assertEqual(self.suggested(tree(Node(SPARE, **spare)), "point", devices=devices), {"node_id": str(SPARE), "reason": reason})
        self.assertIsNone(self.suggested(tree(Node(SPARE, "Point", node_type="switch")), "point"), "a switch serves no Wi-Fi client")
        self.assertIsNone(self.suggested(tree(), {PHONE: "tablet", TABLET: "tablet"}), "a client is not its own access point")

    def test_an_address_is_asked_with_the_name_home_assistant_knows(self):
        question = asked(tree(UPSTAIRS={"mac_addresses": ("02:00:5e:10:00:62",)}, BOX={"mac_addresses": ("02:00:5e:10:00:63",)}), MAC,
                         source=BY_MAC, devices={MAC: ["U6 Garage"]})[1][0]
        self.assertEqual((question["by"], question["label"], question["suggestion"]),
                         ("mac", "U6 Garage", {"node_id": str(GARAGE), "reason": "no_mac"}))
        self.assertEqual(asked(tree(GARAGE={"mac_addresses": (MAC,)}), MAC, source=BY_MAC), ([], []), "an address a record carries answers")
        self.assertEqual(asked(tree(garage="U6 garage"), MAC, source=BY_MAC, devices={MAC: ["U6 Garage"]})[1][0]["suggestion"]["reason"], "name")


class RecordTests(TestCase):
    def test_what_a_record_changes_to_serve_below_a_router(self):
        other = Node(SECOND, "Second", node_type="router")
        topology = tree(other, Node(SPARE, "Spare"), Node(UUID(int=20), "Away", node_type="access_point", parent_id=SECOND),
                        Node(UUID(int=21), "Under", parent_id=UPSTAIRS))
        for node, expected in ((BOX, {}), (UPSTAIRS, {}), (SPARE, {"node_type": "access_point", "parent_id": str(BOX)}), (SECOND, None),
                               (UUID(int=20), None), (UUID(int=21), {"node_type": "access_point"})):
            with self.subTest(node=node):
                self.assertEqual(serves_below(topology, topology.nodes[node], BOX), expected)

    def test_a_name_belongs_to_one_record_and_the_oldest_leaves_first(self):
        records = {"a": {"reported_ap_name": "One\nTwo"}, "b": {}, "c": {"reported_ap_name": "two"}}
        self.assertEqual(with_name(records, records, "b", " Two "),
                         {"a": {"reported_ap_name": "One"}, "b": {"reported_ap_name": "Two"}, "c": {"reported_ap_name": None}})
        self.assertEqual(with_name(records, records, None, "one"), {"a": {"reported_ap_name": "Two"}})
        self.assertEqual(with_name({"a": {"reported_ap_name": "One"}}, ["a"], "a", "ONE"), {}, "it holds it already")
        full = {"a": {"reported_ap_name": "\n".join(f"n{number}" for number in range(MAX_NAMES))}}
        self.assertEqual(with_name(full, full, "a", "new")["a"]["reported_ap_name"].split("\n"), [*(f"n{n}" for n in range(1, MAX_NAMES)), "new"])

    def test_the_records_below_a_router(self):
        topology = tree(Node(SECOND, "Second", node_type="router"))
        self.assertEqual(set(tree_records(topology, str(BOX), {str(BOX): {}, str(UPSTAIRS): {}, str(SECOND): {}})), {str(BOX), str(UPSTAIRS)})
        self.assertEqual(tree_records(topology, str(UUID(int=99)), {str(BOX): {}}), [])


class RefreshTests(TestCase):
    """One refresh reads the names from the trackers that count, and tells what it found on the clients."""

    def refresh(self, topology, states, left=frozenset(), platform="fritz"):
        registry = SimpleNamespace(async_get=lambda _entity: SimpleNamespace(platform=platform, config_entry_id=None))
        runtime = SimpleNamespace(topology=topology, hass=None, source_states=SimpleNamespace(get=states.get), access_points_left=left,
                                  _ap_questions_told=None)
        readings = RefreshReadings(network_routers={}, estimated_wifi={}, wifi={}, sources=None)
        Runtime._name_access_points(runtime, readings, registry, 1000.0)
        return readings

    @staticmethod
    def tracker(state="home", at=990.0, **attributes):
        return State("device_tracker.any", state, {"connection_type": "WLAN", "connected_to": "fritz.box", **attributes},
                     last_reported=utc_from_timestamp(at))

    def test_only_a_present_client_on_wifi_that_was_read_lately_counts(self):
        states = {"device_tracker.phone": self.tracker(), "device_tracker.tablet": self.tracker("not_home"),
                  "device_tracker.speaker": self.tracker(at=100.0)}
        readings = self.refresh(tree(), states)
        self.assertEqual(readings.unknown_aps, {PHONE: "fritz.box"})
        states["device_tracker.phone"] = self.tracker(connection_type="LAN")
        self.assertEqual(self.refresh(tree(), states).ap_questions, [], "a cable names no access point")
        self.assertEqual(self.refresh(tree(), {"device_tracker.phone": self.tracker()}, platform="livebox").ap_questions, [],
                         "an integration that names no access point asks nothing")

    def test_whatever_a_tracker_writes_the_refresh_goes_on(self):
        chance = random.Random(15)
        values = (None, "", " ", 5, True, [], {}, "fritz.box", "\n", "x" * 5000, "02:00:5e:10:00:61", "ff:ff:ff:ff:ff:ff", float("nan"))
        for platform, attribute in (("fritz", "connected_to"), ("unifi", "ap_mac"), ("tplink_router", "ap_name")):
            for _ in range(200):
                states = {f"device_tracker.{name}": self.tracker(**{attribute: chance.choice(values), "essid": "Demo", "connection": "host"})
                          for name in ("phone", "tablet", "speaker")}
                readings = self.refresh(tree(), states, platform=platform)
                self.assertEqual(set(map(str, readings.unknown_aps)), {node for question in readings.ap_questions for node in question["node_ids"]})
