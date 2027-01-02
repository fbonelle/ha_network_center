"""The Wi-Fi networks of the home: which access points make one, what each is for, and what an older declaration still says."""

import random
import unittest
from uuid import UUID

import probatio as vol

from custom_components.ha_network_center.model.document import NODE, configuration, export_yaml, parse_import_yaml, prepare_import
from custom_components.ha_network_center.model.radios import validated_radios
from custom_components.ha_network_center.model.topology import parse_nodes
from custom_components.ha_network_center.model.wifi_networks import (
    GOALS, MAX_LABEL, MAX_PROFILES, PURPOSES, declared_by, edited_uses, head_of, published_radios, settled_for, validated_profiles, wifi_networks)

BOX, ROUTER, HALL, UP, CELLAR, SWITCH, ALONE = (str(UUID(int=number)) for number in range(1, 8))


def radio(band, *names):
    """A radio with its networks, each a name or a name and the use declared on it."""
    return {**({"band_ghz": band} if band else {}), "networks": [
        {"ssid": item} if isinstance(item, str) else {"ssid": item[0], **({"purpose": item[1]} if item[1] else {})} for item in names]}


def point(key, *radios, parent=ROUTER, kind="access_point", networks=None, **more):
    return {"node_id": key, "name": key[-2:], "node_type": kind, **({"parent_id": parent} if parent else {}), "wifi_radios": list(radios),
            **({"wifi_networks": networks} if networks is not None else {}), **more}


def home(*points, router=(), networks=None):
    return [point(BOX, kind="gateway", parent=None), point(ROUTER, *router, kind="router", parent=BOX, networks=networks),
            {"node_id": SWITCH, "name": "Switch", "node_type": "switch", "parent_id": ROUTER}, *points]


def told(records):
    """Each network by the access point or router that holds it and its name: its state, its use, and the access points that broadcast it."""
    return {(item["router_id"], item["ssid"]): (item["state"], item.get("purpose"), [one["node_id"] for one in item["access_points"]])
            for item in (network.payload() for network in wifi_networks(records))}


class DomainTests(unittest.TestCase):
    """One name within the network of one router."""

    def test_one_name_on_four_access_points_of_one_router_is_one_network(self):
        records = home(point(HALL, radio(5, "Demo"), radio(2.4, "Demo", "Objects")), point(UP, radio(5, "Demo"), parent=SWITCH), point(CELLAR, radio(None, "Demo"), parent=HALL),
                       router=(radio(6, "Demo"),))
        self.assertEqual(told(records), {(ROUTER, "Demo"): ("unset", None, [ROUTER, HALL, UP, CELLAR]), (ROUTER, "Objects"): ("unset", None, [HALL])})
        [demo, _] = [network.payload() for network in wifi_networks(records)]
        self.assertEqual([(one["node_id"], one["bands"], one.get("no_band")) for one in demo["access_points"]],
                         [(ROUTER, [6], None), (HALL, [2.4, 5], None), (UP, [5], None), (CELLAR, [], True)])

    def test_another_router_another_case_a_space_or_no_name_is_never_the_same(self):
        records = home(point(HALL, radio(5, "Demo", "demo", "Demo ")), point(ALONE, radio(5, "Demo"), parent=None), router=(radio(5, "Demo"),))
        records[0]["wifi_radios"] = [{"band_ghz": 5, "networks": [{"ssid": "Demo"}, {"bssid": "02:00:5e:00:aa:01"}]}]
        self.assertEqual(set(told(records)), {(BOX, "Demo"), (ROUTER, "Demo"), (ROUTER, "demo"), (ROUTER, "Demo "), (ALONE, "Demo")},
                         "two routers, an access point nothing attaches, the case and a space; a BSSID without a name is in none")

    def test_the_router_is_the_declared_one_never_a_reading(self):
        records = {record["node_id"]: record for record in home(point(HALL, parent=SWITCH), point(ALONE, parent=None, tracker_router_id=ROUTER),
                                                               point(UP, parent=None, observed_wifi_parent_id=ROUTER, tracker_router_id=HALL))}
        self.assertEqual([head_of(records, key) for key in (BOX, ROUTER, HALL, ALONE, UP)], [BOX, ROUTER, ROUTER, ROUTER, UP])
        records[SWITCH]["parent_id"], records[HALL]["parent_id"] = HALL, SWITCH
        self.assertEqual(head_of(records, HALL), HALL, "records that turn in a circle end the search")

    def test_an_access_point_may_say_that_the_name_is_another_network_there(self):
        records = home(point(HALL, radio(5, "Demo")), point(UP, radio(5, "Demo"), networks=[{"ssid": "Demo", "purpose": "guest"}]), networks=[{"ssid": "Demo", "purpose": "main"}])
        self.assertEqual(told(records), {(ROUTER, "Demo"): ("set", "main", [HALL]), (UP, "Demo"): ("set", "guest", [UP])})
        networks = wifi_networks(records)
        self.assertEqual([network.own for network in networks], [False, True])
        self.assertEqual({key: {name: item.router_id for name, item in settled_for(networks, ROUTER, key).items()} for key in (HALL, UP)},
                         {HALL: {"Demo": ROUTER}, UP: {"Demo": UP}})

    def test_a_network_nobody_broadcasts_any_more_is_still_told(self):
        self.assertEqual(told(home(point(HALL), networks=[{"ssid": "Former", "purpose": "main"}])), {(ROUTER, "Former"): ("set", "main", [])})


class StateTests(unittest.TestCase):
    """What the radios say, the older way, is told as it stands: nothing is chosen in the place of the administrator."""

    def test_each_state(self):
        for radios, networks, expected in (
                ((("Demo",), ("Demo",)), None, ("unset", None)),
                (((("Demo", "main"),), (("Demo", "main"),)), None, ("agreed", "main")),
                (((("Demo", "main"),), ("Demo",)), None, ("partial", "main")),
                (((("Demo", "main"),), (("Demo", "iot"),)), None, ("conflict", None)),
                (((("Demo", "main"),), (("Demo", "iot"),)), [{"ssid": "Demo", "purpose": "secondary"}], ("differs", "secondary")),
                (((("Demo", "main"),), ("Demo",)), [{"ssid": "Demo", "purpose": "main"}], ("set", "main")),
                ((("Demo",), ("Demo",)), [{"ssid": "Demo"}], ("set", None))):
            records = home(point(HALL, radio(5, *radios[0])), point(UP, radio(5, *radios[1])), networks=networks)
            self.assertEqual(told(records)[ROUTER, "Demo"][:2], expected, (radios, networks))

    def test_two_bands_of_one_access_point_that_disagree_are_a_conflict_too(self):
        records = home(point(HALL, radio(2.4, ("Demo", "iot")), radio(5, ("Demo", "main"))))
        [network] = [item.payload() for item in wifi_networks(records)]
        self.assertEqual((network["state"], network["access_points"][0]["said"]), ("conflict", ["iot", "main"]))
        records = home(point(HALL, radio(2.4, "Demo"), radio(5, ("Demo", "main"))))
        [network] = [item.payload() for item in wifi_networks(records)]
        self.assertEqual((network["state"], network["access_points"][0]["silent"]), ("partial", True))

    def test_the_order_of_the_names_and_of_the_access_points_decides_nothing(self):
        chance = random.Random(191)
        for _ in range(300):
            says = [chance.choice((None, "main", "iot", "guest")) for _ in range(3)]
            points = [point(key, radio(5, ("Demo", said))) for key, said in zip((HALL, UP, CELLAR), says, strict=True)]
            first = wifi_networks(home(*points))[0]
            chance.shuffle(points)
            second = wifi_networks(home(*points))[0]
            self.assertEqual((first.state, first.use(), first.payload()["token"]), (second.state, second.use(), second.payload()["token"]), says)

    def test_the_token_follows_what_is_said_and_nothing_else(self):
        def token(*points, **more):
            return wifi_networks(home(*points, **more))[0].payload()["token"]
        first = token(point(HALL, radio(5, "Demo")))
        self.assertEqual(first, token(point(HALL, radio(2.4, "Demo"), name="Other")), "a band or a name says nothing of the use")
        others = {token(point(HALL, radio(5, ("Demo", "main")))), token(point(HALL, radio(5, "Demo")), point(UP, radio(5, "Demo"))),
                  token(point(HALL, radio(5, "Demo")), networks=[{"ssid": "Demo", "goal": "mobility"}]), first}
        self.assertEqual(len(others), 4)


class DocumentTests(unittest.TestCase):
    def test_what_a_record_may_hold(self):
        longest = "é" * MAX_LABEL
        kept = [{"ssid": "A"}, {"ssid": "a", "purpose": "custom", "label": longest, "goal": "stability"}, *({"ssid": f"p{item}", "purpose": item} for item in PURPOSES),
                *({"ssid": f"g{item}", "goal": item} for item in GOALS)]
        self.assertEqual(validated_profiles(kept), kept)
        self.assertEqual(validated_profiles([{"ssid": "A", "purpose": "custom", "label": "  Cameras "}]), [{"ssid": "A", "purpose": "custom", "label": "Cameras"}])
        for wrong in (None, {}, "Demo", [None], [{}], [{"ssid": ""}], [{"ssid": "x" * 33}], [{"ssid": "a\nb"}], [{"ssid": 5}], [{"ssid": "A", "purpose": "work"}],
                      [{"ssid": "A", "purpose": None}], [{"ssid": "A", "goal": "speed"}], [{"ssid": "A", "label": "x"}], [{"ssid": "A", "purpose": "main", "label": "x"}],
                      [{"ssid": "A", "purpose": "custom", "label": " "}], [{"ssid": "A", "purpose": "custom", "label": "x" * 41}], [{"ssid": "A", "purpose": "custom", "label": "a\x07"}],
                      [{"ssid": "A", "purpose": "custom", "label": 4}], [{"ssid": "A", "bssid": "02:00:5e:00:aa:01"}], [{"ssid": "A"}, {"ssid": "A", "purpose": "main"}],
                      [{"ssid": str(item)} for item in range(MAX_PROFILES + 1)]):
            with self.assertRaises(vol.Invalid, msg=wrong):
                validated_profiles(wrong)

    def test_only_an_access_point_a_router_or_a_gateway_holds_networks(self):
        for kind in ("gateway", "router", "access_point"):
            parse_nodes([NODE({"node_id": BOX, "name": "Box", "node_type": kind, "wifi_networks": [{"ssid": "Demo"}]})])
        with self.assertRaises(ValueError):
            parse_nodes([NODE({"node_id": BOX, "name": "Box", "node_type": "switch", "wifi_networks": [{"ssid": "Demo"}]})])

    def test_both_forms_come_back_from_a_document_as_they_were_and_a_second_import_changes_nothing(self):
        records = [NODE(record) for record in home(
            point(HALL, radio(5, ("Demo", "main"), ("Objects", "iot")), networks=[{"ssid": "Guests", "purpose": "guest"}]), point(UP, radio(5, ("Demo", "iot"), "Guests")),
            networks=[{"ssid": "Objects", "purpose": "custom", "label": "Cameras: “2”", "goal": "stability"}])]
        before = told(records)
        document = export_yaml(configuration({"nodes": records}))
        self.assertIn("goal: stability", document)
        for current in (configuration({"nodes": records}), prepare_import(configuration({}), parse_import_yaml(document), "replace")[0]):
            for mode in ("merge", "replace"):
                graph, _, _, diff = prepare_import(current, parse_import_yaml(document), mode)
                self.assertEqual([diff[change] for change in ("added", "updated", "removed")], [0, 0, 0], mode)
                self.assertEqual(told(graph["nodes"]), before, "the two access points that disagree still do")
                self.assertEqual(export_yaml(graph), document)


class EarlierPageTests(unittest.TestCase):
    """A page of 2026.12.4.11 reads a use on the radios of each access point, and writes it there."""

    def setUp(self):
        self.stored = validated_radios([radio(2.4, ("Demo", "iot"), "Lab"), radio(5, ("Demo", "main"), "Work")])
        self.records = home(point(HALL, *self.stored), networks=[{"ssid": "Work", "purpose": "main", "goal": "mobility"}, {"ssid": "Lab", "purpose": "secondary"}])
        self.networks = wifi_networks(self.records)

    def test_it_is_shown_the_use_in_force_in_the_words_it_has(self):
        shown = published_radios(self.networks, {HALL: self.stored})[HALL]
        self.assertEqual([[(item["ssid"], item.get("purpose")) for item in one["networks"]] for one in shown], [[("Demo", "iot"), ("Lab", None)], [("Demo", "main"), ("Work", "main")]])
        self.assertEqual(self.stored[1]["networks"][1], {"ssid": "Work"}, "what is stored is not changed")

    def write(self, *radios):
        shown, radios = published_radios(self.networks, {HALL: self.stored})[HALL], validated_radios(list(radios))
        uses = edited_uses(radios, shown)
        return declared_by(radios, uses, self.stored, settled_for(self.networks, ROUTER, HALL)), uses

    def test_a_window_saved_as_it_was_opened_changes_nothing(self):
        shown = published_radios(self.networks, {HALL: self.stored})[HALL]
        self.assertEqual(self.write(*shown), (self.stored, {}), "the window of this version gives back each cell")
        # The former window has one use per name, the last one it read, for every band.
        former = [radio(2.4, ("Demo", "main"), "Lab"), radio(5, ("Demo", "main"), ("Work", "main"))]
        self.assertEqual(self.write(*former), (self.stored, {}), "two bands that disagree are not settled by a window that only closed on them")

    def test_a_use_changed_there_is_told_apart_for_a_settled_network(self):
        radios, uses = self.write(radio(2.4, ("Demo", "guest"), "Lab"), radio(5, ("Demo", "guest"), ("Work", "iot"), "New"))
        self.assertEqual(uses, {"Demo": "guest", "Work": "iot"})
        self.assertEqual(radios, validated_radios([radio(2.4, ("Demo", "guest"), "Lab"), radio(5, ("Demo", "guest"), "Work", "New")]))
        self.assertEqual(self.write(radio(5, "Work", ("New", "main"))), (validated_radios([radio(5, "Work", ("New", "main"))]), {"Work": None, "New": "main"}),
                         "a use taken out, and a new name with one")

    def test_a_name_ticked_on_another_band_says_nothing_new(self):
        radios, uses = self.write(radio(2.4, "Work", "Lab"), radio(5, ("Work", "main"), "Lab"))
        self.assertEqual((uses, radios), ({}, validated_radios([radio(2.4, "Work", "Lab"), radio(5, "Work", "Lab")])))


if __name__ == "__main__":
    unittest.main()
