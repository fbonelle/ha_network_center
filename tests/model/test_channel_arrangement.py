"""One arrangement per band: every network of the home is placed at once, so that no advice contradicts another."""

import random
import unittest

from custom_components.ha_network_center.model.channel_arrangement import free_rooms
from custom_components.ha_network_center.model.channel_plan import possible_spans
from custom_components.ha_network_center.model.channel_usage import Usage
from custom_components.ha_network_center.model.wifi_advice_former import told_before, told_without_modes
from custom_components.ha_network_center.model.wifi_modes import MODES

from .test_wifi_advice import COMPATIBLE, FAST, access_point, gateway, names, read, told


def usage(band=2.4, networks=None, own=None, **busy):
    """The usage of a band: channels as ``c1=38``, all of it by others unless ``own`` says the part of the home."""
    return {(band, int(key[1:])): Usage(value, (own or {}).get(int(key[1:]), 0), (networks or {}).get(int(key[1:]), 0), value) for key, value in busy.items()}


def every_24(networks=None, own=None, **busy):
    return usage(networks=networks, own=own, **{**{f"c{channel}": 10 for channel in range(1, 14)}, **busy})


def places(item):
    """What an arrangement asks: each network, where it stands, and where it should."""
    def said(place):
        return None if place is None else (place["channel"], place["width"])
    return [(names(place["radios"]), said(place["from"]), said(place.get("to"))) for place in item["places"]]


class SlowBandTests(unittest.TestCase):
    """2.4 GHz for every device: three channels that do not touch each other, at 20 MHz."""

    def test_every_network_at_20_mhz_when_a_wide_one_meets_another(self):
        [item] = told(read(gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 1, 40, "Demo")), access_point("cellar", (2.4, 6, 20, "Cellar"))), "plan")
        self.assertEqual((item["why"], item["level"], item["width"], item["band_ghz"]), ("wide", "act", 20, 2.4))
        self.assertEqual(places(item), [(["router", "hall"], (1, 40), (1, 20)), (["cellar"], (6, 20), None)], "the one that does not change is told too")
        self.assertEqual(names(item["radios"]), ["router", "hall"], "the drawing marks what changes")

    def test_a_wide_network_that_meets_nobody_is_told_for_information(self):
        for rows, place in (([gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 1, 20, "Demo"))], (["router", "hall"], (1, 40), (1, 20))),
                            # The other side may be the one it takes.
                            ([gateway((2.4, 6, 40, "Demo")), access_point("hall", (2.4, 1, 20, "One"))], (["router"], (6, 40), (6, 20)))):
            [item] = read(*rows)["advice"]
            self.assertEqual((item["why"], item["level"], places(item)[0]), ("wide", "info", place))
            self.assertEqual(read(*rows, modes=FAST)["advice"], [], "for the most speed, it keeps its width")

    def test_a_network_of_others_in_its_reach_makes_it_a_thing_to_do(self):
        def level(networks):
            return told(read(gateway((2.4, 1, 40, "Demo")), usage=every_24(networks)), "plan")[0]["level"]
        self.assertEqual((level({6: 4}), level({1: 2}), level({9: 3})), ("act", "info", "info"), "one on its own channel, or out of reach, is not in the way")

    def test_a_wide_network_between_two_others_meets_one_of_them_for_certain(self):
        [item] = told(read(gateway((2.4, 6, 40, "Demo")), access_point("hall", (2.4, 1, 20, "One")), access_point("garden", (2.4, 11, 20, "Two"))), "plan")
        self.assertEqual(places(item)[0], (["router"], (6, 40), (6, 20)))

    def test_a_channel_astride_two_clear_ones_goes_to_the_free_one(self):
        rows = [gateway((2.4, 3, 20, "Demo")), access_point("one", (2.4, 1, 20, "One")), access_point("two", (2.4, 6, 20, "Two"))]
        [item] = told(read(*rows), "plan")
        self.assertEqual((item["why"], item["level"], places(item)[0]), ("overlap", "act", (["router"], (3, 20), (11, 20))))
        self.assertEqual(read(gateway((2.4, 13, 20, "Demo")), access_point("hall", (2.4, 1, 20, "One")))["advice"], [], "it touches nobody where it stands")

    def test_the_lightest_networks_leave_a_shared_channel(self):
        rows = [gateway((2.4, 6, 20, "Demo", {"utilization": 40, "stations": 8})), access_point("hall", (2.4, 6, 20, "Demo", {"utilization": 30})),
                access_point("garden", (2.4, 6, 20, "Garden", {"utilization": 35})), access_point("cellar", (2.4, 1, 20, "Cellar"))]
        [item] = told(read(*rows), "plan")
        self.assertEqual((item["why"], item["level"], item["utilization"]), ("crowded", "info", [30, 40]))
        self.assertEqual([place for place in places(item) if place[2]], [(["garden"], (6, 20), (11, 20))])
        rows[0] = gateway((2.4, 6, 20, "Demo", {"utilization": 60, "stations": 8}))
        self.assertEqual(told(read(*rows), "plan")[0]["level"], "act", "the channel is busy more than half of the time")

    def test_three_networks_on_the_three_channels_are_fine(self):
        answer = read(gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two")))
        self.assertEqual((answer["advice"], answer["bands"]), ([], [{"band_ghz": 2.4, "mode": "compatibility"}]))

    def test_a_fourth_network_shares_a_channel_and_nothing_is_asked(self):
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two", {"utilization": 12})), access_point("three", (2.4, 11, 20, "Three"))]
        answer = read(*rows)
        self.assertEqual((answer["advice"], answer["bands"][0]["shared"]), ([], {
            "radios": [{"node_id": "two"}, {"node_id": "three"}], "groups": [{"networks": [[{"node_id": "two"}], [{"node_id": "three"}]], "channels": [11, 11]}],
            "utilization": [12, 12]}), "it is said beside the band")

    def test_the_traffic_of_the_home_never_sends_it_elsewhere(self):
        row = gateway((2.4, 1, 20, "Demo"))
        self.assertEqual(told(read(row, usage=every_24(c1=80, own={1: 75})), "plan"), [])
        [item] = told(read(row, usage=every_24(c1=80, own={1: 5})), "plan")
        self.assertEqual((item["why"], places(item)), ("load", [(["router"], (1, 20), (6, 20))]))
        self.assertEqual(told(read(row, usage=every_24(c1=35)), "plan"), [], "a little quieter is not worth a change")

    def test_the_quietest_channel_and_the_fewest_neighbours_decide(self):
        rows = [gateway((2.4, 3, 20, "Demo")), access_point("hall", (2.4, 1, 20, "One"))]
        self.assertEqual(places(told(read(*rows), "plan")[0])[0][2], (6, 20), "without an analysis, the nearest free one")
        [item] = told(read(*rows, usage=every_24({11: 2}, c6=80, c11=20)), "plan")
        self.assertEqual((places(item)[0][2], item["places"][0]["neighbours"]), ((11, 20), 2))
        [item] = told(read(*rows, usage=every_24({6: 7, 11: 1})), "plan")
        self.assertEqual(places(item)[0][2], (11, 20), "as quiet, with fewer neighbours")

    def test_the_whole_band_is_one_piece_of_advice_that_leaves_nobody_together(self):
        # The case that gave two opposite answers for one access point: channel 1 kept by one, left by the other.
        rows = [gateway((2.4, 6, 20, "Box", {"utilization": 31})), access_point("hall", (2.4, 1, 40, "Demo", {"utilization": 65})),
                access_point("cellar", (2.4, 6, 20, "Cellar", {"utilization": 55}))]
        answer = read(*rows, usage=every_24({6: 2}, {1: 51, 6: 22}, c1=65, c6=41, c11=30), home=[("Thread", 15), ("Zigbee", 25)])
        [item] = told(answer, "plan")
        self.assertEqual(places(item), [(["router"], (6, 20), None), (["hall"], (1, 40), (1, 20)), (["cellar"], (6, 20), (11, 20))])
        self.assertEqual(item["home"], [{"name": "Thread", "channel": 15, "covered": True, "state": "freed"}, {"name": "Zigbee", "channel": 25, "state": "clear"}])
        self.assertEqual([kind for kind in (one["kind"] for one in answer["advice"]) if kind != "plan"], [], "no other advice sends one of them elsewhere")


def meant(row, **uses):
    """An access point with what its networks are for, settled on it."""
    return {**row, "wifi_networks": [{"ssid": name, **use} for name, use in uses.items()]}


def main_one(row, name):
    """An access point whose radios say, the older way, that this network is the main one."""
    return {**row, "wifi_radios": [{**radio, "networks": [{**item, "purpose": "main"} if item["ssid"] == name else item for item in radio["networks"]]} for radio in row["wifi_radios"]]}


class UseTests(unittest.TestCase):
    """What a network is for, and the goal it was given, in the arrangement of a band."""

    def main(self, *rows, band=2.4, **more):
        """The equipment of the network taken for the main one, as an arrangement with something to change gives it."""
        [item] = told(read(*rows, **more), "plan")
        return [place["radios"][0]["node_id"] for place in item["places"] if place.get("main")]

    def test_the_main_network_is_the_declared_one_then_the_one_that_may_be(self):
        def home(one, two):
            return [meant(gateway((2.4, 1, 20, "One")), One=one, Two=two), access_point("hall", (2.4, 1, 20, "Two"))]
        kinds = ({"purpose": "main"}, {}, {"purpose": "secondary"}, {"purpose": "iot"})
        for rank, better in enumerate(kinds):
            for worse in kinds[rank + 1:]:
                self.assertEqual(self.main(*home(better, worse)), ["router"], (better, worse))
                self.assertEqual(self.main(*home(worse, better)), ["hall"], (worse, better))
        self.assertEqual(self.main(*home({"purpose": "secondary"}, {"purpose": "custom", "label": "Lab"})), ["router"], "the first of the tree between two that are equal")

    def test_neither_the_clients_of_the_moment_nor_a_name_make_it_another_one(self):
        for one, two in (("A", "B"), ("B", "A")):
            for clients in ((0, 9), (9, 0), (4, 4), (4, 5)):
                rows = [gateway((2.4, 1, 20, one, {"stations": clients[0]})), access_point("hall", (2.4, 1, 20, two, {"stations": clients[1]}))]
                self.assertEqual(self.main(*rows), ["router"], (one, clients))
        rows = [gateway((2.4, 1, 20, "One", {"stations": 30})), access_point("hall", (2.4, 1, 20, "Two")), access_point("up", (2.4, 1, 20, "Two"))]
        self.assertEqual(self.main(*rows), ["hall"], "the network with the most access points")

    def test_a_main_network_nobody_declared_is_said_to_be_a_guess_where_it_weighs(self):
        def unsaid(modes, *rows):
            return {row["band_ghz"]: [item["node_id"] for item in row["main_unsaid"]] for row in read(*rows, modes=modes)["bands"] if "main_unsaid" in row}
        rows = [gateway((2.4, 1, 20, "One"), (5, 36, 80, "One"), (6, 1, 80, "One")), access_point("hall", (2.4, 6, 20, "Two"), (5, 52, 80, "Two"), (6, 17, 80, "Two"))]
        self.assertEqual(unsaid(FAST, *rows), {2.4: ["router"], 5: ["router"], 6: ["router"]})
        self.assertEqual(unsaid(COMPATIBLE, *rows), {5: ["router"]}, "the other bands treat every network alike then")
        self.assertEqual(unsaid(FAST, main_one(rows[0], "One"), rows[1]), {})
        self.assertEqual(unsaid(FAST, rows[0], {**rows[1], "wifi_radios": [*rows[1]["wifi_radios"], {"networks": [{"ssid": "Elsewhere", "purpose": "main"}]}]}), {},
                         "the main one is known, although no listener hears it")
        self.assertEqual(unsaid(FAST, rows[0]), {}, "one network alone")

    def test_a_network_that_has_to_stay_up_or_take_every_device_gives_up_what_does_not_serve_it(self):
        quiet = {channel: Usage(2, 0, 0, 3) for channel in range(36, 65, 4)}
        rooms = {(5, channel): heard for channel, heard in quiet.items()}
        for goal, width in ((None, 160), ("throughput", 160), ("mobility", 160), ("stability", None), ("compatibility", None)):
            use = {"purpose": "main", **({"goal": goal} if goal else {})}
            answer = read(meant(gateway((5, 36, 80, "Demo", {"standard": "wifi7"})), Demo=use), usage=rooms)
            self.assertEqual([place["to"]["width"] for item in told(answer, "plan") for place in item["places"]], [width] if width else [], goal)
        # A second network is offered what the main one is when it is meant for speed.
        for goal, width in ((None, None), ("throughput", 160)):
            row = meant(gateway((5, 36, 80, "Demo", {"standard": "wifi7"}), (6, 1, 80, "Main")), Main={"purpose": "main"}, Demo={"purpose": "secondary", **({"goal": goal} if goal else {})})
            other = access_point("hall", (5, 149, 80, "Main", {"standard": "wifi5"}))
            found = [place["to"]["width"] for item in told(read(row, other, usage=rooms), "plan") if item["band_ghz"] == 5 for place in item["places"] if "to" in place]
            self.assertEqual(found, [width] if width else [], goal)

    def test_a_goal_alone_moves_nobody(self):
        for goal in ("stability", "compatibility", "mobility", "throughput"):
            for radio in ((5, 100, 80, "Demo"), (5, 149, 80, "Demo"), (2.4, 6, 40, "Demo"), (5, 36, 160, "Demo")):
                answer = read(meant(gateway(radio), Demo={"purpose": "main", "goal": goal}), modes=FAST)
                self.assertEqual(told(answer, "plan"), [], (goal, radio))

    def test_one_that_has_to_move_goes_where_its_goal_allows(self):
        # Two networks in one busy place of 5 GHz; only channels a radar can stop are as wide and free.
        busy = {(5, channel): Usage(60, 5, 3, 70) for channel in (36, 40, 44, 48)} | {(5, channel): Usage(1, 0, 0, 2) for channel in range(52, 65, 4)}
        for goal, moves in ((None, True), ("stability", False), ("compatibility", False)):
            use = {"purpose": "main", **({"goal": goal} if goal else {})}
            answer = read(meant(gateway((5, 36, 80, "Demo", {"utilization": 70})), Demo=use), usage=busy)
            self.assertEqual(any("to" in place and place["to"]["channel"] >= 52 for item in told(answer, "plan") for place in item["places"]), moves, goal)


def brings(item):
    """What the change of each network brings and what it goes on sharing, by its first access point: the other networks named the same way."""
    first = [place["radios"][0]["node_id"] for place in item["places"]]

    def said(place):
        gains, left = place.get("gains", {}), place.get("left", {})
        return {**({"apart": [first[one["place"]] + (" too" if one.get("both") else "") for one in gains["apart"]]} if "apart" in gains else {}),
                **({"frees": [one["name"] for one in gains["home"]]} if "home" in gains else {}),
                **{key: gains[key] for key in ("quieter", "seen") if key in gains},
                **{key: [first[other] for other in left[key]] for key in ("same", "block", "astride") if key in left},
                **({"under": [one["name"] for one in left["home"]]} if "home" in left else {})}
    return dict(zip(first, map(said, item["places"]), strict=True))


class ReasonTests(unittest.TestCase):
    """What the change of each network brings by itself, what stays shared, and which networks it touches."""

    HOME = (("Zigbee ZHA", 20), ("Thread", 20, True), ("Zigbee2MQTT", 25))

    def slow_band(self, first, third, modes):
        """Three access points of one network for connected devices on 1, 6 and 11, and another network on 11."""
        objects = {"purpose": "iot"}
        rows = [meant(gateway((2.4, 1, first, "Objects")), Objects=objects), access_point("hall", (2.4, 6, 20, "Objects")),
                access_point("attic", (2.4, 11, third, "Objects")), access_point("garage", (2.4, 11, 20, "Garage"))]
        return read(*rows, home=self.HOME, modes=modes)

    def test_each_width_of_channels_1_and_11_is_told_for_what_it_covers(self):
        for modes in (COMPATIBLE, FAST):
            answer = self.slow_band(20, 20, modes)
            self.assertEqual((told(answer, "plan"), [item["name"] for item in answer["fine"]["clear"]]), ([], ["Thread", "Zigbee ZHA", "Zigbee2MQTT"]))
            self.assertEqual(answer["bands"][0]["shared"]["groups"], [{"networks": [[{"node_id": "attic"}], [{"node_id": "garage"}]], "channels": [11, 11]}])
            wide_1, wide_11, both = (told(self.slow_band(*widths, modes), "plan")[0] for widths in ((40, 20), (20, 40), (40, 40)))
            covered = [[one["name"] for one in item["home"] if one.get("covered")] for item in (wide_1, wide_11, both)]
            self.assertEqual(covered, [[], ["Thread", "Zigbee ZHA"], ["Thread", "Zigbee ZHA"]], "channel 11 alone covers them, and only at 40 MHz")
            self.assertEqual(brings(wide_1), {"router": {"apart": ["hall"]}, "hall": {}, "attic": {"same": ["garage"]}, "garage": {"same": ["attic"]}})
            self.assertEqual(brings(wide_11), {"router": {}, "hall": {}, "attic": {"apart": ["hall"], "frees": ["Thread", "Zigbee ZHA"], "same": ["garage"]}, "garage": {"same": ["attic"]}})
            self.assertEqual(brings(both), {"router": {"apart": ["hall", "attic"]}, "hall": {}, "garage": {"same": ["attic"]},
                                            "attic": {"apart": ["router", "hall"], "frees": ["Thread", "Zigbee ZHA"], "same": ["garage"]}})
            for item in (wide_1, wide_11, both):
                self.assertEqual([(place["to"]["channel"], place["to"]["width"]) for place in item["places"] if "to" in place],
                                 [(place["from"]["channel"], 20) for place in item["places"] if "to" in place], "each keeps its channel")
                self.assertEqual({one["name"]: (one["channel"], one["state"], one.get("to")) for one in item["home"]},
                                 {"Thread": (20, "freed" if item is not wide_1 else "clear", None), "Zigbee ZHA": (20, "freed" if item is not wide_1 else "clear", None),
                                  "Zigbee2MQTT": (25, "clear", None)})

    def test_one_sharing_is_not_traded_for_another(self):
        # Four networks on three channels: the one on 11 would only share channel 1 instead, whatever the name it finds there.
        for name in ("Objects", "Garage", "Other"):
            rows = [gateway((2.4, 1, 20, "Objects")), access_point("hall", (2.4, 6, 20, "Objects")), access_point("attic", (2.4, 11, 20, name)), access_point("garage", (2.4, 11, 20, "Guests"))]
            self.assertEqual(told(read(*rows), "plan"), [], name)

    def test_a_block_of_5_ghz_is_the_same_whichever_channel_names_it(self):
        def pair(load):
            return read(gateway((5, 48, 160, "Demo", {"utilization": load})), access_point("hall", (5, 36, 80, "Hall", {"utilization": load})), modes=FAST)
        answer = pair(3)
        self.assertEqual((told(answer, "plan"), answer["bands"][0]["shared"]["groups"]), ([], [{"networks": [[{"node_id": "router"}], [{"node_id": "hall"}]], "channels": [36, 64]}]),
                         "channel 48 at 160 MHz holds channel 36 at 80 MHz; a low load asks for nothing")
        [item] = told(pair(45), "plan")
        self.assertEqual([place["from"] for place in item["places"]], [{"channel": 48, "width": 160, "block": [36, 64]}, {"channel": 36, "width": 80, "block": [36, 48]}])
        self.assertEqual((places(item)[0][2], brings(item)), ((100, 160), {"router": {"apart": ["hall"]}, "hall": {}}))
        self.assertEqual(item["places"][0]["to"]["block"], [100, 128])
        taken = [gateway((5, 100, 160, "Demo", {"utilization": 8})), access_point("hall", (5, 100, 160, "Hall", {"utilization": 8})), access_point("attic", (5, 36, 160, "Attic"))]
        answer = read(*taken, modes=FAST)
        self.assertEqual(told(answer, "plan"), [], "a narrower width is not proposed for itself")
        self.assertEqual(answer["bands"][0]["shared"], {"radios": [{"node_id": "router"}, {"node_id": "hall"}], "utilization": [8, 8],
                                                        "groups": [{"networks": [[{"node_id": "router"}], [{"node_id": "hall"}]], "channels": [100, 128]}]})
        # Two channels of one block are one place: they go on sharing it under two numbers.
        answer = read(gateway((5, 100, 160, "Demo", {"utilization": 8})), access_point("hall", (5, 116, 160, "Hall", {"utilization": 8})), taken[2], modes=FAST)
        self.assertEqual([group["channels"] for group in answer["bands"][0]["shared"]["groups"]], [[100, 128]])

    def test_a_change_that_needs_another_one_says_so(self):
        rows = [gateway((5, 100, 160, "Box", {"utilization": 27})), access_point("hall", (5, 116, 160, "Demo", {"utilization": 27})), main_one(access_point("cellar", (5, 36, 160, "Cellar")), "Cellar")]
        [item] = told(read(*rows, modes=COMPATIBLE), "plan")
        self.assertEqual([place[2] for place in places(item)], [(100, 80), (116, 80), (36, 80)])
        self.assertEqual(brings(item), {"router": {"apart": ["hall too"]}, "hall": {"apart": ["router too"]}, "cellar": {"seen": True}}, "one of the two alone leaves them together")

    def test_what_the_analyses_measured_is_told_apart_from_the_channels(self):
        row = gateway((2.4, 1, 20, "Demo"))
        [item] = told(read(row, usage=every_24(c1=80, own={1: 5})), "plan")
        self.assertEqual(brings(item), {"router": {"quieter": [75, 10]}})
        [item] = told(read(gateway((2.4, 3, 20, "Demo")), access_point("hall", (2.4, 1, 20, "One")), usage=every_24()), "plan")
        self.assertEqual(brings(item), {"router": {"apart": ["hall"]}, "hall": {}}, "as busy as before: nothing measured is claimed")
        [item] = told(read(gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 6, 20, "One")), usage=every_24(c5=70)), "plan")
        self.assertEqual(brings(item)["router"], {"apart": ["hall"], "quieter": [70, 10]}, "its second half stood on a busy channel")

    def test_a_radio_changes_channel_with_every_network_it_broadcasts(self):
        row = meant(gateway((2.4, 1, 40, "Demo")), Demo={"purpose": "main"}, Objects={"purpose": "iot"}, Lab={"purpose": "custom", "label": "Workshop"})
        row["wifi_radios"][0]["networks"] += [{"ssid": "Objects"}, {"ssid": "Lab"}, {"ssid": "Unsaid"}, {"bssid": "02:00:5e:aa:00:01"}]
        [item] = told(read(row, access_point("hall", (2.4, 6, 20, "Objects"))), "plan")
        self.assertEqual(item["places"][0]["networks"], [{"ssid": "Demo", "purpose": "main"}, {"ssid": "Lab", "purpose": "custom", "label": "Workshop"},
                                                         {"ssid": "Objects", "purpose": "iot"}, {"ssid": "Unsaid"}])
        self.assertEqual(item["places"][1]["networks"], [{"ssid": "Objects", "purpose": "iot"}])

    def test_a_radio_nobody_hears_is_said_to_be_unknown_and_gets_no_advice(self):
        def declared(row, band, width=None, bssid=None):
            row["wifi_radios"].append({"band_ghz": band, **({"channel_width_mhz": width} if width else {}), "networks": [{"ssid": "Fast", **({"bssid": bssid} if bssid else {})}]})
            return row
        rows = [declared(access_point(key, (2.4, channel, 20, key), **more), 6, 320, f"02:00:5e:bb:00:0{channel}")
                for key, channel, more in (("router", 1, {"parent": None, "kind": "router"}), ("hall", 6, {}), ("attic", 11, {}))]
        for listened, reason in ((frozenset({2.4, 5}), {"reason": "band"}), (frozenset({2.4, 5, 6}), {}), (None, {})):
            answer = read(*rows, listened=listened)
            self.assertEqual((answer["advice"], [band["band_ghz"] for band in answer["bands"]]), ([], [2.4]), "no arrangement of 6 GHz is made up")
            self.assertEqual(answer["unheard"], [{"node_id": key, "band_ghz": 6, "width": 320, **reason} for key in ("router", "hall", "attic")])
        [hidden] = read(declared(gateway((2.4, 1, 20, "Demo")), 5), listened=frozenset({2.4}))["unheard"]
        self.assertEqual(hidden, {"node_id": "router", "band_ghz": 5, "reason": "bssid"}, "without a BSSID it can never be recognised")
        several = declared(gateway((5, 36, 80, "Demo")), 5, 80, "02:00:5e:bb:00:09")
        self.assertEqual(read(several)["unheard"], [{"node_id": "router", "index": 2, "band_ghz": 5, "width": 80}])
        self.assertEqual(read(declared(gateway(), 6, 320, "02:00:5e:bb:00:01"))["unheard"], [], "nothing is heard at all: the page says it once")

    def test_whatever_the_networks_what_is_told_follows_from_the_channels_alone(self):
        dice, seen = random.Random(193), set()
        uses = [{}, {"purpose": "main"}, {"purpose": "secondary"}, {"purpose": "iot"}, {"purpose": "guest"}, {"purpose": "iot", "goal": "throughput"}, {"purpose": "main", "goal": "stability"}]
        for _round in range(400):
            band = dice.choice((2.4, 2.4, 5, 6))
            channels, widths = {2.4: (range(1, 14), (20, 40)), 5: ((36, 40, 48, 52, 64, 100, 116, 128), (20, 40, 80, 160)), 6: ((1, 5, 33, 37, 65), (80, 160, 320))}[band]
            rows = [access_point("router" if place == 0 else f"ap{place}", (band, dice.choice(channels), dice.choice(widths), dice.choice("ABC"), {"utilization": dice.randrange(90)}),
                                 **({"parent": None, "kind": "router"} if place == 0 else {})) for place in range(dice.randrange(2, 6))]
            rows[0] = meant(rows[0], **{name: dice.choice(uses) for name in "ABC"})
            home = [(name, dice.randrange(11, 27), follows) for name, follows in (("Zigbee", False), ("Thread", True))] if band == 2.4 else ()
            answer = read(*rows, home=home, modes=dice.choice((FAST, COMPATIBLE)))
            for item in told(answer, "plan"):
                spans = {moment: [possible_spans(band, stand["channel"], stand["width"]) for place in item["places"] for stand in [place["from"] if moment == "now" else place.get("to", place["from"])]]
                         for moment in ("now", "then")}

                def meet(moment, one, two, every, spans=spans):
                    return every(max(mine[0], theirs[0]) < min(mine[1], theirs[1]) for mine in spans[moment][one] for theirs in spans[moment][two])
                parted, left = set(), set()
                for index, place in enumerate(item["places"]):
                    self.assertLessEqual({"gains"} & place.keys(), {"gains"} if "to" in place else set())
                    for one in place.get("gains", {}).get("apart", ()):
                        other = one["place"]
                        self.assertTrue(meet("now", index, other, all) and not meet("then", index, other, any), item)
                        parted.add(frozenset((index, other)))
                    for kind in ("same", "block", "astride"):
                        for other in place.get("left", {}).get(kind, ()):
                            self.assertTrue(meet("then", index, other, all))
                            self.assertIn(index, item["places"][other]["left"][kind], "said on both sides")
                            left.add(frozenset((index, other)))
                            seen.add(kind)
                count = range(len(item["places"]))
                pairs = [(one, two) for one in count for two in count if one < two]
                self.assertEqual(parted, {frozenset(pair) for pair in pairs if meet("now", *pair, all) and not meet("then", *pair, any)}, "every network parted is told by a change")
                self.assertEqual(left, {frozenset(pair) for pair in pairs if meet("then", *pair, all)})
        self.assertEqual(seen, {"same", "block", "astride"}, "every kind was met")


class ObjectTests(unittest.TestCase):
    """A network for connected devices, whatever it was given beside, with Zigbee and Thread around it."""

    def test_it_gives_up_40_mhz_before_zigbee_and_thread_have_to_move(self):
        home = [("Zigbee ZHA", 20), ("Thread", 20, True), ("Zigbee2MQTT", 25)]

        def asked(**use):
            [item] = told(read(meant(gateway((2.4, 11, 40, "Demo")), Demo=use), home=home, modes=FAST), "plan")
            return places(item)[0][2], [one.get("to") for one in item["home"]]
        stays, leaves = (None, [15, 16, None]), ((11, 20), [None, None, None])
        for purpose in ("main", "secondary", "guest", "custom", "iot"):
            for goal in (None, "mobility", "throughput", "stability", "compatibility"):
                modest = goal in ("stability", "compatibility") or (purpose == "iot" and goal != "throughput")
                self.assertEqual(asked(purpose=purpose, **({"goal": goal} if goal else {})), leaves if modest else stays, (purpose, goal))
        # Broadcast with a network for people by the same radio, it does not decide for it.
        both = meant(gateway((2.4, 11, 40, "Demo")), Demo={"purpose": "main"}, Objects={"purpose": "iot"})
        both["wifi_radios"][0]["networks"].append({"ssid": "Objects"})
        [item] = told(read(both, home=home, modes=FAST), "plan")
        self.assertEqual(places(item), [(["router"], (11, 40), None)])

    def test_its_use_alone_moves_nobody(self):
        for radio in ((5, 100, 80, "Demo"), (5, 149, 80, "Demo"), (2.4, 6, 40, "Demo"), (2.4, 1, 40, "Demo"), (5, 36, 160, "Demo"), (6, 1, 320, "Demo")):
            self.assertEqual(told(read(meant(gateway(radio), Demo={"purpose": "iot"}), modes=FAST), "plan"), [], radio)

    def test_it_is_neither_offered_a_wider_channel_nor_sent_where_objects_do_not_see(self):
        quiet = {(5, channel): Usage(2, 0, 0, 3) for channel in range(36, 65, 4)}
        busy = {(5, channel): Usage(60, 5, 3, 70) for channel in (36, 40, 44, 48)} | {(5, channel): Usage(1, 0, 0, 2) for channel in range(52, 65, 4)}
        for goal, widened, sent in ((None, False, False), ("throughput", True, True)):
            use = {"purpose": "iot", **({"goal": goal} if goal else {})}
            wide = read(meant(gateway((5, 36, 80, "Demo", {"standard": "wifi7"})), Demo=use), usage=quiet, modes=FAST)
            self.assertEqual(any(place.get("to", place["from"])["width"] > 80 for item in told(wide, "plan") for place in item["places"]), widened, goal)
            moved = read(meant(gateway((5, 36, 80, "Demo", {"utilization": 70})), Demo=use), usage=busy, modes=FAST)
            self.assertEqual(any("to" in place and place["to"]["channel"] >= 52 for item in told(moved, "plan") for place in item["places"]), sent, goal)


class HomeNetworkTests(unittest.TestCase):
    """Zigbee and Thread stand on 2.4 GHz too: what covers them, and which side should move."""

    def test_a_wide_channel_covers_a_network_20_mhz_would_leave_free(self):
        answer = read(gateway((2.4, 11, 40, "Demo")), home=[("Zigbee ZHA", 20), ("Thread", 20), ("Zigbee2MQTT", 25)])
        [item] = answer["advice"]
        self.assertEqual((item["kind"], item["why"], item["level"]), ("plan", "wide", "act"))
        self.assertEqual([(one["name"], one["state"]) for one in item["home"]], [("Thread", "freed"), ("Zigbee ZHA", "freed"), ("Zigbee2MQTT", "clear")])
        self.assertEqual(answer["fine"]["clear"], [{"name": "Zigbee2MQTT", "channel": 25}])
        self.assertEqual(answer["home"][0], {"name": "Thread", "channel": 20, "low": 2449, "high": 2451})
        self.assertNotEqual(item["token"], read(gateway((2.4, 11, 40, "Demo")), home=[("Thread", 20)])["advice"][0]["token"])

    def test_the_side_of_a_wide_channel_is_not_guessed(self):
        answer = read(gateway((2.4, 6, 40, "Demo")), home=[("Thread", 20)], modes=FAST)
        self.assertEqual((answer["advice"], answer["fine"]["clear"]), ([], []), "the Wi-Fi may stand there: neither covered nor clear for certain")

    def test_the_wifi_moves_when_a_channel_is_free(self):
        [item] = read(gateway((2.4, 1, 20, "Demo", {"utilization": 55})), home=[("Thread", 12)])["advice"]
        self.assertEqual((item["why"], item["level"], places(item)), ("near", "act", [(["router"], (1, 20), (6, 20))]))
        self.assertEqual(item["home"], [{"name": "Thread", "channel": 12, "covered": True, "state": "freed"}])

    def test_the_other_network_moves_when_the_three_channels_are_taken(self):
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two"))]
        [item] = read(*rows, home=[("Thread", 12)], modes=FAST)["advice"]
        self.assertEqual((item["why"], item["level"], [place[2] for place in places(item)]), ("near", "info", [None, None, None]))
        self.assertEqual(item["home"], [{"name": "Thread", "channel": 12, "covered": True, "to": 25}])
        [item] = read(*rows, home=[("Thread", 12), ("Zigbee2MQTT", 25)], modes=FAST)["advice"]
        self.assertEqual(item["home"][0]["to"], 20, "another network of the home already stands on 25")

    def test_it_never_moves_where_every_device_has_to_stay_connected(self):
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two"))]
        answer = read(*rows, home=[("Thread", 12), ("Zigbee", 25)])
        self.assertEqual((answer["advice"], answer["bands"][0]["under"]), ([], [{"name": "Thread", "channel": 12}]), "what stays under the Wi-Fi is said beside the band")
        [item] = read(*rows[:2], access_point("two", (2.4, 6, 20, "Two")), home=[("Thread", 12), ("Zigbee", 23)])["advice"]
        self.assertFalse(any("to" in one for one in item["home"]), item["home"])

    def test_each_network_moves_alone_and_never_where_another_one_stands(self):
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two"))]
        [item] = read(*rows, home=[("A", 12), ("B", 12), ("C", 17)], modes=FAST)["advice"]
        self.assertEqual(sorted(one["to"] for one in item["home"]), [15, 20, 25], "three radios, three channels: sharing one today binds nobody")
        # The case of the issue: every channel out of the Wi-Fi is held. Nobody is sent onto another network.
        held = [("ZHA", 12), ("Thread", 12, True), ("Zigbee2MQTT", 25), ("OtherA", 15), ("OtherB", 20)]
        busy = [gateway((2.4, 1, 20, "Demo", {"utilization": 75, "stations": 1})), access_point("one", (2.4, 6, 20, "One", {"utilization": 75, "stations": 1})),
                access_point("two", (2.4, 11, 20, "Two", {"utilization": 75, "stations": 1}))]
        for modes, said in ((FAST, {"none": True}), (None, {})):
            answer = read(*busy, home=held, modes=modes)
            self.assertFalse([one for advice in answer["advice"] for one in advice.get("home", ()) if "to" in one], answer["advice"])
            self.assertEqual(answer["bands"][0]["under"], [{"name": name, "channel": 12, **said} for name in ("Thread", "ZHA")])

    def test_one_free_channel_serves_one_network_and_the_other_says_that_none_is_left(self):
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two"))]
        answer = read(*rows, home=[("Zigbee ZHA", 12), ("Thread", 12, True), ("A", 15), ("B", 20)], modes=FAST)
        [item] = answer["advice"]
        told_home = {one["name"]: {key: one[key] for key in ("to", "state", "none") if key in one} for one in item["home"]}
        self.assertEqual(told_home, {"A": {"state": "clear"}, "B": {"state": "clear"}, "Thread": {"to": 25}, "Zigbee ZHA": {"state": "under", "none": True}})
        self.assertEqual(answer["bands"][0]["under"], [{"name": "Zigbee ZHA", "channel": 12, "none": True}])

    def test_the_networks_of_one_radio_move_together_and_only_they(self):
        rows = [gateway((2.4, 1, 20, "Demo", {"utilization": 75})), access_point("one", (2.4, 6, 20, "One", {"utilization": 75})),
                access_point("two", (2.4, 11, 20, "Two", {"utilization": 75}))]
        shared = [("ZHA", 12, False, True), ("Thread", 12, True, True)]
        [item] = told(read(*rows, home=[*shared, ("Zigbee2MQTT", 13)], modes=FAST), "plan")
        self.assertEqual({one["name"]: (one["to"], one.get("shared", False)) for one in item["home"]}, {"ZHA": (25, True), "Thread": (25, True), "Zigbee2MQTT": (20, False)})
        # The radio goes where both may go: Thread does not allow 25 here.
        narrow = [("ZHA", 12, False, True), ("Thread", 12, True, True, frozenset(range(11, 25)))]
        [item] = told(read(*rows, home=narrow, modes=FAST), "plan")
        self.assertEqual([one["to"] for one in item["home"]], [20, 20])
        # One radio runs both: when one of the two does not answer, neither is asked to move.
        self.assertEqual(told(read(*rows, home=[("ZHA", 12, False, True, None, True), ("Thread", 12, True, True)], modes=FAST), "plan"), [])
        answer = read(*rows, home=[*shared, ("A", 15), ("B", 20), ("C", 25)], modes=FAST)
        self.assertEqual(answer["bands"][0]["under"], [{"name": name, "channel": 12, "none": True} for name in ("Thread", "ZHA")])

    def test_channel_26_is_a_thing_to_check_for_a_thread_network_that_allows_it_never_a_destination(self):
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two"))]
        held, whole, without = [("A", 15), ("B", 20), ("C", 25)], frozenset(range(11, 27)), frozenset(range(11, 26))

        def under(*networks):
            answer = read(*rows, home=[*networks, *held], modes=FAST)
            self.assertFalse([one for advice in answer["advice"] for one in advice.get("home", ()) if "to" in one])
            return {one["name"]: one.get("check") for one in answer["bands"][0]["under"]}
        self.assertEqual(under(("Thread", 12, True, False, whole), ("ZHA", 12)), {"Thread": 26, "ZHA": None}, "Thread is judged apart from Zigbee")
        for network in (("Thread", 12, True), ("Thread", 12, True, False, without), ("Thread", 12, True, True, whole), ("ZHA", 12, False, False, whole)):
            self.assertEqual(list(under(network).values()), [None], network)
        self.assertEqual(under(("Thread", 12, True, False, whole), ("D", 26))["Thread"], None, "somebody stands there")
        # While another channel is left, it is the one told, and 26 is not named.
        [item] = read(*rows, home=[("Thread", 12, True, False, whole)], modes=FAST)["advice"]
        self.assertEqual(item["home"], [{"name": "Thread", "channel": 12, "covered": True, "to": 25}])

    def test_a_network_is_sent_only_where_it_says_it_may_go(self):
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two"))]
        [item] = read(*rows, home=[("Thread", 12, True, False, frozenset((12, 15)))], modes=FAST)["advice"]
        self.assertEqual(item["home"][0]["to"], 15)
        self.assertEqual(read(*rows, home=[("Thread", 12, True, False, frozenset((12, 17)))], modes=FAST)["bands"][0]["under"], [{"name": "Thread", "channel": 12, "none": True}])

    def test_a_narrower_wifi_that_frees_them_moves_none_of_them(self):
        three = [("Zigbee ZHA", 20), ("Thread", 20, True), ("Zigbee2MQTT", 25)]
        [item] = read(gateway((2.4, 11, 40, "Demo")), home=three)["advice"]
        self.assertEqual((item["why"], [one["state"] for one in item["home"]]), ("wide", ["freed", "freed", "clear"]))
        # For the most speed 40 MHz stays as long as each of them has somewhere to go.
        [item] = read(gateway((2.4, 11, 40, "Demo")), home=three, modes=FAST)["advice"]
        self.assertEqual((places(item), [one.get("to") for one in item["home"]]), ([(["router"], (11, 40), None)], [15, 16, None]))
        # Once one of them has not, half of a channel costs less than a network left under the Wi-Fi.
        held = [(f"Other {channel}", channel) for channel in range(11, 17)]
        [item] = read(gateway((2.4, 11, 40, "Demo")), home=[*three, *held], modes=FAST)["advice"]
        self.assertEqual((item["why"], places(item)), ("near", [(["router"], (11, 40), (11, 20))]))
        self.assertEqual({one["name"]: one["state"] for one in item["home"]}, {"Zigbee ZHA": "freed", "Thread": "freed", "Zigbee2MQTT": "clear", **dict.fromkeys((name for name, _ in held), "clear")})

    def test_a_bridge_that_does_not_answer_never_arranges_the_wifi_another_way_and_is_asked_nothing(self):
        dice = random.Random(194)
        for _round in range(300):
            rows = [access_point("router" if place == 0 else f"ap{place}", (2.4, dice.choice((1, 3, 6, 11)), dice.choice((20, 40)), dice.choice("ABC"), {"utilization": dice.randrange(90)}),
                                 **({"parent": None, "kind": "router"} if place == 0 else {})) for place in range(dice.randrange(1, 5))]
            home = [(f"H{place}", dice.randrange(11, 27), dice.random() < .5) for place in range(dice.randrange(1, 4))]
            modes, away = dice.choice((FAST, COMPATIBLE)), dice.randrange(len(home))
            there = read(*rows, home=home, modes=modes)
            gone = read(*rows, home=[(*item, False, None, place == away) for place, item in enumerate(home)], modes=modes)
            before, after = ({place["radios"][0]["node_id"]: place["to"] for item in told(answer, "plan") for place in item["places"] if "to" in place} for answer in (there, gone))
            self.assertEqual(after, before, "the Wi-Fi stands where it would with a bridge that answers")
            asked = {one["name"]: one.get("to") for answer in (there, gone) for item in told(answer, "plan") for one in item["home"] if answer is gone}
            self.assertIsNone(asked.get(f"H{away}"), "its channel is the last one known: nobody is asked to change it")
            for one in (one for item in told(gone, "plan") for one in item["home"]):
                self.assertEqual(one.get("silent", False), one["name"] == f"H{away}")
            [plan, known] = [[item["token"] for item in told(answer, "plan")] for answer in (gone, there)]
            self.assertTrue(plan == known or not plan, "what was set aside stays aside")
        # The only thing to do was its own change: nothing is left to say but that the Wi-Fi covers it.
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two"))]
        answer = read(*rows, home=[("Thread", 12, True, False, None, True)], modes=FAST)
        self.assertEqual((answer["advice"], answer["bands"][0]["under"]), ([], [{"name": "Thread", "channel": 12}]))

    def test_what_cannot_be_freed_or_is_not_known_is_told_as_it_is(self):
        rows = [gateway((2.4, 3, 20, "Demo", {"stations": 9})), access_point("one", (2.4, 8, 20, "One", {"stations": 9})), access_point("two", (2.4, 13, 20, "Two")),
                access_point("three", (2.4, 13, 40, "Two"))]
        [item] = told(read(*rows, access_point("four", (2.4, 5, 20, "Four")), home=[("A", 12), ("B", 26)], modes=FAST), "plan")
        self.assertTrue(all("to" in one or one.get("state") in ("clear", "freed", "under") for one in item["home"]), item["home"])
        [item] = told(read(gateway((2.4, 6, 40, "Demo")), access_point("one", (2.4, 3, 20, "One")), home=[("A", 22)], modes=FAST), "plan")
        self.assertEqual(item["home"], [{"name": "A", "channel": 22}], "the second half of the wide channel may stand there")

    def test_without_a_radio_heard_nothing_is_said_of_them(self):
        answer = read(gateway(), home=[("Thread", 20)])
        self.assertEqual((answer["advice"], answer["fine"]["clear"]), ([], []))


class FastBandTests(unittest.TestCase):
    """5 and 6 GHz: a place for each network while there is one."""

    def test_a_network_goes_where_nobody_of_the_home_is(self):
        [item] = told(read(gateway((5, 36, 80, "Demo", {"stations": 5})), access_point("box", (5, 44, 80, "Box", {"stations": 1}))), "plan")
        self.assertEqual((item["why"], item["level"], "width" in item), ("shared", "info", False))
        self.assertEqual(places(item), [(["router"], (36, 80), None), (["box"], (44, 80), (52, 80))])
        self.assertTrue(item["places"][1]["radar"], "an access point listens for radars there")
        self.assertNotIn("home", item)

    def test_a_mesh_moves_whole_or_not_at_all(self):
        [item] = told(read(gateway((5, 36, 80, "Demo")), access_point("hall", (5, 36, 80, "Demo")), access_point("box", (5, 36, 80, "Box"))), "plan")
        self.assertEqual([(place[0], place[2]) for place in places(item)], [(["router", "hall"], None), (["box"], (52, 80))])
        self.assertEqual(told(read(gateway((5, 36, 80, "Demo")), access_point("hall", (5, 36, 80, "Demo"))), "plan"), [], "a mesh shares its channel on purpose")

    def test_the_same_name_under_another_router_is_another_network(self):
        other = access_point("other", (5, 36, 80, "Demo"), parent=None, kind="router")
        self.assertEqual(len(told(read(gateway((5, 36, 80, "Demo")), other), "plan")), 1)

    def test_80_mhz_for_each_when_160_leaves_no_place(self):
        rows = [gateway((5, 100, 160, "Box", {"utilization": 27})), main_one(access_point("hall", (5, 48, 80, "Demo"), (5, 100, 160, "Demo-Fast", {"utilization": 27})), "Demo"),
                access_point("cellar", (5, 48, 80, "Cellar"))]
        [item] = told(read(*rows, modes=COMPATIBLE), "plan")
        self.assertEqual((item["why"], item["level"], item["width"], item["utilization"], item["apart"]), ("narrow", "info", 80, [27, 27], True))
        self.assertEqual(places(item)[0], (["router"], (100, 160), (100, 80)), "a radio that gives up its width keeps its channel")
        self.assertEqual(item["places"][1]["radios"], [{"node_id": "hall", "index": 1}])
        spans = [span for place in item["places"] for stand in (place.get("to") or place["from"],) for span in possible_spans(5, stand["channel"], stand["width"])]
        self.assertTrue(all(one[1] <= two[0] or two[1] <= one[0] for index, one in enumerate(spans) for two in spans[index + 1:]), f"two networks still meet: {spans}")
        rows[0] = gateway((5, 100, 160, "Box", {"utilization": 85}))
        self.assertEqual(told(read(*rows, modes=COMPATIBLE), "plan")[0]["level"], "act")

    def test_networks_nothing_can_part_are_told_beside_their_band(self):
        rows = [gateway((5, 36, 80, "N0"))] + [access_point(f"p{index}", (5, channel, 80, f"N{index}")) for index, channel in enumerate((36, 52, 100, 116), 1)]
        for modes in (COMPATIBLE, FAST):
            answer = read(*rows, modes=modes)
            self.assertEqual((answer["advice"], names(answer["bands"][0]["shared"]["radios"])), ([], ["router", "p1"]), "it is about the two that meet")

    def test_a_channel_only_others_make_busy_is_left(self):
        row = gateway((5, 36, 80, "Demo", {"utilization": 75}))
        [item] = told(read(row, usage=usage(5, **{f"c{channel}": 75 if channel < 52 else 4 for channel in (*range(36, 65, 4), *range(100, 129, 4))})), "plan")
        self.assertEqual((item["why"], item["level"], places(item)), ("load", "act", [(["router"], (36, 80), (52, 80))]))

    def test_a_channel_nobody_listened_to_is_no_quiet_one(self):
        rows = [gateway((6, 33, 80, "Demo", {"stations": 9})), access_point("hall", (6, 33, 80, "One"))]
        quiet = {f"c{channel}": 5 for channel in (17, 21, 25, 29, 33, 37, 41, 45)}
        self.assertEqual(places(told(read(*rows, usage=usage(6, **quiet), modes=COMPATIBLE), "plan")[0])[1][2], (17, 80), "found quiet, before those nobody listened to")
        self.assertEqual(places(told(read(*rows, usage=usage(6, **{**quiet, "c21": 80}), modes=COMPATIBLE), "plan")[0])[1][2], (1, 80), "found busy, after them")

    def test_6_ghz_has_room_up_to_channel_93(self):
        [item] = told(read(gateway((6, 5, 160, "Demo")), access_point("box", (6, 5, 160, "Box"))), "plan")
        self.assertEqual([place[2] for place in places(item) if place[2]], [(33, 160)])
        self.assertFalse(any("radar" in place for place in item["places"]))

    def test_a_320_mhz_channel_of_unknown_place_shares_only_what_is_certain(self):
        self.assertEqual(read(gateway((6, 37, 320, "Demo")), access_point("box", (6, 1, 80, "Box")))["advice"], [])
        self.assertEqual(len(told(read(gateway((6, 37, 320, "Demo")), access_point("box", (6, 37, 80, "Box"))), "plan")), 1)


class ModeTests(unittest.TestCase):
    """What a band is for decides: every device on the market, or the most speed."""

    # A main network at 40 MHz on two access points, and two others on the channel its second half reaches.
    ROWS = (gateway((2.4, 6, 20, "Box", {"utilization": 31, "stations": 2})), access_point("hall", (2.4, 1, 40, "Demo", {"utilization": 35, "stations": 4})),
            access_point("attic", (2.4, 1, 40, "Demo", {"stations": 3})), access_point("cellar", (2.4, 6, 20, "Cellar", {"utilization": 55, "stations": 1})))
    HOME = (("Thread", 15), ("Zigbee", 25))

    def slow(self, usage=None, modes=FAST, rows=ROWS, home=HOME):
        [item] = told(read(*rows, usage=usage, home=home, modes=modes), "plan")
        return item

    def test_40_mhz_stays_when_only_the_channel_of_the_others_has_to_change(self):
        item = self.slow(every_24(own={1: 5, 6: 5}))
        self.assertEqual((item["mode"], item["why"], item["level"], "width" in item), ("performance", "keep", "act", False))
        self.assertEqual(places(item), [(["router"], (6, 20), (11, 20)), (["hall", "attic"], (1, 40), None), (["cellar"], (6, 20), (11, 20))])
        self.assertEqual([place.get("main") for place in item["places"]], [None, True, None])
        self.assertEqual(item["home"], [{"name": "Thread", "channel": 15, "covered": True, "to": 20}, {"name": "Zigbee", "channel": 25, "state": "clear"}])
        for modes in (COMPATIBLE, None):
            item = self.slow(modes=modes)
            self.assertEqual((item["mode"], item["why"], item["level"], item["width"]), ("compatibility", "wide", "act", 20))
            self.assertEqual(places(item), [(["router"], (6, 20), None), (["hall", "attic"], (1, 40), (1, 20)), (["cellar"], (6, 20), (11, 20))])
            self.assertEqual([one["state"] for one in item["home"]], ["freed", "clear"], "the Wi-Fi leaves them the place: they do not move")

    def test_40_mhz_gives_way_to_busy_neighbours_or_to_networks_that_fill_the_other_channel(self):
        def width(usage):
            [place] = [place for place in places(self.slow(usage)) if place[0] == ["hall", "attic"]]
            return (place[2] or place[1])[1]
        self.assertEqual(width(every_24(own={6: 5}, c4=45)), 20, "others take the second half 45 % of the time, at both ends of the band")
        self.assertEqual(width(every_24(own={6: 5}, c2=45)), 40, "at one end only")
        self.assertEqual(width(every_24(own={1: 30, 6: 55}, c1=35, c6=60)), 20, "the two others would fill the channel left to them")

    def test_a_load_nobody_measured_is_not_taken_for_a_busy_one(self):
        rows = [gateway((2.4, 6, 20, "Box")), main_one(access_point("hall", (2.4, 1, 40, "Demo")), "Demo"), access_point("cellar", (2.4, 6, 20, "Cellar"))]
        self.assertEqual(self.slow(rows=rows)["why"], "keep", "the two others may share the channel left to them")

    def test_40_mhz_is_not_given_up_for_nothing(self):
        # The two others fill channel 1 whatever the width of the main one, the neighbours taking channel 6: 20 MHz would part nobody.
        rows = [access_point("one", (2.4, 1, 20, "One", {"utilization": 30}), parent=None, kind="gateway"), access_point("two", (2.4, 1, 20, "Two", {"utilization": 35})),
                main_one(access_point("main", (2.4, 9, 40, "Demo")), "Demo")]
        answer = read(*rows, usage=every_24(own={1: 80}, c1=90, c6=60), modes=FAST)
        self.assertEqual((answer["advice"], names(answer["bands"][0]["shared"]["radios"])), ([], ["one", "two"]))

    def test_a_half_given_up_for_zigbee_alone_is_told_so(self):
        [item] = told(read(gateway((2.4, 1, 20, "Demo", {"stations": 9})), access_point("box", (2.4, 11, 40, "Box")), home=[("Thread", 18)], modes=FAST), "plan")
        self.assertEqual((item["why"], places(item)[1][2], item["home"]), ("near", (11, 20), [{"name": "Thread", "channel": 18, "covered": True, "state": "freed"}]))

    def test_two_access_points_of_one_network_in_each_other_s_way_are_two_networks(self):
        for modes in (COMPATIBLE, FAST):
            [item] = told(read(gateway((2.4, 1, 20, "Mesh")), access_point("hall", (2.4, 3, 20, "Mesh")), modes=modes), "plan")
            self.assertEqual((item["why"], item["level"]), ("overlap", "act"))
        together = read(gateway((2.4, 1, 20, "Mesh")), access_point("hall", (2.4, 1, 20, "Mesh")))
        self.assertEqual((together["advice"], together["bands"]), ([], [{"band_ghz": 2.4, "mode": "compatibility"}]), "on one channel they share it on purpose")

    def test_two_networks_astride_each_other_that_can_only_share_a_channel_are_told(self):
        rows = [gateway((2.4, 1, 20, "Demo", {"stations": 9})), access_point("six", (2.4, 6, 20, "Six", {"stations": 9})), access_point("eleven", (2.4, 11, 20, "Eleven", {"stations": 9})),
                access_point("nine", (2.4, 9, 20, "Nine", {"stations": 1}))]
        [item] = told(read(*rows), "plan")
        self.assertEqual((item["why"], item["level"], [place for place in places(item) if place[2]][0][0]), ("overlap", "act", ["nine"]))

    def test_a_main_network_without_a_place_off_the_radars_is_told(self):
        busy = usage(5, **{f"c{channel}": 95 for channel in range(36, 49, 4)}, **{f"c{channel}": 2 for channel in (*range(52, 65, 4), *range(100, 129, 4))})
        answer = read(gateway((5, 100, 80, "Demo")), usage={**busy, **{key: Usage(100, 0, 9, 100) for key in busy if key[1] < 52}}, modes=COMPATIBLE)
        self.assertEqual((answer["advice"], answer["bands"]), ([], [{"band_ghz": 5, "mode": "compatibility", "radar": True}]))
        # Channel 149 is no radar channel, and is not one every device sees either.
        answer = read(gateway((5, 149, 80, "Demo")), usage={**busy, **{key: Usage(100, 0, 9, 100) for key in busy if key[1] < 52}}, modes=COMPATIBLE)
        self.assertEqual((answer["advice"], answer["bands"]), ([], [{"band_ghz": 5, "mode": "compatibility", "less_seen": 149}]))

    def test_a_main_network_on_a_channel_some_devices_do_not_see_is_asked_to_leave_it(self):
        answer = read(main_one(gateway((5, 149, 80, "Demo")), "Demo"), access_point("box", (5, 165, 20, "Box")), modes=COMPATIBLE)
        [item] = told(answer, "plan")
        self.assertEqual((item["why"], item["level"], item["less_seen"], "off_radar" in item, places(item)),
                         ("seen", "info", 149, False, [(["router"], (149, 80), (36, 80)), (["box"], (165, 20), None)]), "the main one only")
        self.assertEqual(answer["bands"], [{"band_ghz": 5, "mode": "compatibility"}])
        # Another reason comes first, and the channel is told with it.
        [item] = told(read(gateway((5, 149, 160, "Demo")), modes=COMPATIBLE), "plan")
        self.assertEqual((item["why"], item["less_seen"], places(item)), ("narrow", 149, [(["router"], (149, 160), (36, 80))]))
        self.assertEqual(read(gateway((5, 149, 80, "Demo")), modes=FAST)["advice"], [], "nor for speed")

    def test_a_channel_nobody_listened_to_is_not_said_to_be_busy(self):
        """A card may not listen everywhere: a network that stands there has no reason to leave, and one that moves goes elsewhere."""
        quiet = usage(5, **{f"c{channel}": 2 for channel in (*range(36, 65, 4), *range(100, 129, 4))})
        self.assertEqual(read(gateway((5, 149, 80, "Demo")), usage=quiet, modes=FAST)["advice"], [])
        self.assertEqual(read(gateway((2.4, 13, 20, "Demo")), usage=usage(2.4, c1=2, c6=2, c11=2), modes=FAST)["advice"], [])

    def test_a_network_at_the_other_end_keeps_its_place_when_the_present_one_is_not_quiet(self):
        [item] = told(read(gateway((2.4, 1, 40, "Demo")), access_point("one", (2.4, 4, 20, "One")), usage=every_24(c2=60), modes=FAST), "plan")
        self.assertEqual(places(item)[0], (["router"], (1, 40), (11, 40)))

    def test_the_networks_of_others_in_its_reach_are_counted(self):
        def reach(*rows, networks=None, usage=None, modes=FAST):
            return read(*rows, usage=every_24(networks) if usage is None else usage, modes=modes)["bands"][0].get("reach")
        wide = gateway((2.4, 1, 40, "Demo"))
        self.assertEqual((reach(wide), reach(wide, networks={1: 9, 3: 2, 6: 4, 9: 7})), (0, 6), "its own channel and those out of reach left out")
        self.assertEqual(reach(gateway((2.4, 6, 40, "Demo")), networks={2: 3, 12: 1}), 1, "the side it stands on is not known: the lesser")
        self.assertIsNone(reach(wide, usage={}))
        self.assertIsNone(reach(wide, modes=COMPATIBLE))

    def test_5_ghz_is_brought_to_80_mhz_and_its_main_network_away_from_the_radars(self):
        rows = [gateway((5, 100, 160, "Demo", {"stations": 9})), access_point("box", (5, 36, 160, "Box"))]
        [item] = told(read(*rows, modes=COMPATIBLE), "plan")
        self.assertEqual((item["why"], item["level"], places(item)), ("narrow", "info", [(["router"], (100, 160), (36, 80)), (["box"], (36, 160), (52, 80))]))
        self.assertEqual(("off_radar" in item, "no_radar" in item), (True, False), "it is not said to stand well while it is asked to move")
        self.assertEqual(read(*rows, modes=FAST)["advice"], [])
        # A main network alone on a channel a radar can stop is asked to leave it; another one is not.
        [item] = told(read(gateway((5, 100, 80, "Demo")), modes=COMPATIBLE), "plan")
        self.assertEqual((item["why"], item["level"], places(item), "radar" in item["places"][0]), ("radar", "info", [(["router"], (100, 80), (36, 80))], False))
        self.assertEqual(read(gateway((5, 36, 80, "Demo", {"stations": 9})), access_point("box", (5, 100, 80, "Box")), modes=COMPATIBLE)["advice"], [])

    def test_the_main_network_is_the_one_declared_so_else_the_largest(self):
        def main(**purposes):
            rows = [gateway((5, 36, 160, "Demo", {"stations": 9})), access_point("box", (5, 100, 160, "Box"))]
            for row in rows:
                if purpose := purposes.get(row["name"]):
                    row["wifi_radios"][0]["networks"][0]["purpose"] = purpose
            return next(names(place["radios"]) for place in told(read(*rows, modes=COMPATIBLE), "plan")[0]["places"] if place.get("main"))
        self.assertEqual((main(), main(box="main"), main(router="iot"), main(router="guest", box="iot")), (["router"], ["box"], ["box"], ["router"]))

    def test_sharing_a_place_costs_less_than_half_of_the_width_until_it_is_busy(self):
        rows = [gateway((5, 100, 160, "Box", {"utilization": 27})), access_point("hall", (5, 100, 160, "Demo", {"utilization": 18})), access_point("attic", (5, 36, 160, "Attic"))]
        answer = read(*rows, modes=FAST)
        self.assertEqual((answer["advice"], answer["bands"][0]["shared"]["utilization"]), ([], [18, 27]))
        alone = {f"c{channel}": 2 for channel in (*range(36, 65, 4), *range(100, 129, 4))}
        [item] = told(read(*rows[:2], usage=usage(5, own={100: 60}, **{**alone, "c100": 62}), modes=FAST), "plan")
        self.assertEqual((item["why"], [place[2] for place in places(item)]), ("shared", [None, (36, 160)]), "the place left is as wide")

    def test_a_wider_channel_is_offered_to_the_main_network_where_nobody_is(self):
        quiet = {f"c{channel}": 3 for channel in (*range(36, 65, 4), *range(100, 129, 4))}

        def offered(*rows, heard=None, modes=FAST):
            plans = told(read(*rows, usage=usage(5, **(quiet if heard is None else heard)), modes=modes), "plan")
            return [place[2] for place in places(plans[0])] if plans else None
        recent = {"standard": "wifi6", "stations": 9}
        [item] = told(read(gateway((5, 48, 80, "Demo", recent)), usage=usage(5, **quiet), modes=FAST), "plan")
        self.assertEqual((item["why"], item["level"], item["wider"], places(item)[0][2], item["places"][0]["radar"]), ("room", "info", 160, (48, 160), True))
        self.assertIsNone(offered(gateway((5, 48, 80, "Demo", recent)), modes=COMPATIBLE))
        self.assertIsNone(offered(gateway((5, 48, 80, "Demo", {"standard": "wifi5"}))), "its generation does not have it")
        self.assertIsNone(offered(gateway((5, 48, 80, "Demo", recent)), access_point("hall", (5, 48, 80, "Demo"))), "one of its access points does not say so")
        self.assertIsNone(offered(gateway((5, 48, 80, "Demo", recent)), heard={**quiet, "c60": 40}), "others are there")
        self.assertIsNone(offered(gateway((5, 48, 80, "Demo", recent)), heard={**quiet, "c60": 18}), "it is not nearly silent")
        self.assertIsNone(offered(gateway((5, 48, 80, "Demo", recent)), heard={key: value for key, value in quiet.items() if key != "c60"}), "nobody listened there")
        self.assertIsNone(offered(gateway((5, 48, 80, "Demo", recent)), heard={}))
        self.assertIsNone(offered(gateway((5, 132, 80, "Demo", recent)), heard={**quiet, **{f"c{channel}": 0 for channel in range(132, 145, 4)}}), "no block of 160 MHz stands there")
        # A second network is not offered more than every device knows, which any network is.
        self.assertEqual(offered(gateway((5, 48, 160, "Demo", recent)), access_point("box", (5, 100, 20, "Box", {"standard": "wifi7"}))), [None, (100, 80)])

    def test_6_ghz_is_offered_320_mhz_to_wifi_7_only(self):
        rooms = {(6, channel): Usage(1, 0, 0, 1) for channel in range(1, 94, 4)}
        for standard, wide in (("wifi7", 320), ("wifi6e", 160)):
            answer = read(gateway((6, 5, 80, "Demo", {"standard": standard})), usage=rooms, modes=FAST)
            self.assertEqual(places(told(answer, "plan")[0])[0][2], (5, wide))
        self.assertEqual(read(gateway((6, 5, 160, "Demo", {"standard": "wifi7"})), usage=rooms, modes=COMPATIBLE)["bands"], [{"band_ghz": 6, "mode": "compatibility"}])

    def test_a_network_broadcast_on_6_ghz_alone_is_told_where_every_device_matters(self):
        rows = [gateway((6, 5, 160, "Demo-6"), (6, 69, 160, "Demo"), (5, 36, 80, "Demo"))]
        [item] = told(read(*rows, modes=COMPATIBLE), "unseen")
        self.assertEqual((item["level"], item["band_ghz"], item["networks"], item["radios"]), ("info", 6, ["Demo-6"], [{"node_id": "router", "index": 1}]))
        self.assertEqual(told(read(*rows, modes=FAST), "unseen"), [])
        self.assertEqual(told(read(gateway((6, 5, 160, "Demo")), access_point("hall", (2.4, 1, 20, "Demo")), modes=COMPATIBLE), "unseen"), [], "another access point of the router gives it")
        other = access_point("other", (2.4, 1, 20, "Demo"), parent=None, kind="router")
        self.assertEqual(len(told(read(gateway((6, 5, 160, "Demo")), other, modes=COMPATIBLE), "unseen")), 1, "the same name under another router is another network")


class RoomTests(unittest.TestCase):
    """Where 5 and 6 GHz have room left, by whole blocks of 80 MHz."""

    def quiet(self, *channels, networks=None):
        return usage(5, networks, **{f"c{channel}": 2 for channel in channels})

    def test_neighbouring_quiet_blocks_make_one_room(self):
        self.assertEqual(free_rooms(self.quiet(*range(100, 129, 4)), {}), [{"band_ghz": 5, "first": 100, "last": 128}])
        self.assertEqual(free_rooms(self.quiet(*range(36, 49, 4), *range(100, 113, 4)), {}), [{"band_ghz": 5, "first": 36, "last": 48}])
        self.assertEqual(free_rooms(self.quiet(100, 104, 108), {}), [], "a block not wholly listened to is no room")
        self.assertEqual(free_rooms(self.quiet(*range(36, 49, 4), networks={40: 1}), {}), [])

    def test_a_channel_that_exists_on_paper_only_is_no_room(self):
        # Channels 132 to 144 are not offered everywhere at 80 MHz: channel 144 goes beyond the band allowed in Europe.
        self.assertEqual(free_rooms(self.quiet(*range(120, 145, 4)), {}), [])

    def test_what_the_home_takes_or_will_take_is_no_room(self):
        everywhere = self.quiet(*range(36, 65, 4), *range(100, 129, 4))
        answer = read(gateway((5, 100, 160, "Demo")), usage=everywhere)
        self.assertEqual(answer["rooms"], [{"band_ghz": 5, "first": 36, "last": 64}], "the wide channel of the home covers 100 to 128")
        rows = [gateway((5, 100, 160, "Demo")), access_point("box", (5, 100, 160, "Box"))]
        self.assertEqual(read(*rows, usage=everywhere, modes=COMPATIBLE)["rooms"], [{"band_ghz": 5, "first": 52, "last": 64}], "the main network goes to 36, the other keeps half of its place")
        # Hardly used, the two may go on sharing: the other half of the band is still room.
        self.assertEqual(read(*rows, usage=everywhere, modes=FAST)["rooms"], [{"band_ghz": 5, "first": 36, "last": 64}])


class FormerPageTests(unittest.TestCase):
    """What a page opened before the update is given in the place of an arrangement: a card it knows, for its main reason."""

    def card(self, *rows, **given):
        answer = read(*rows, **given)
        [plan] = told(answer, "plan")
        [card] = [item for item in told_before(told_without_modes(answer))["advice"] if item["token"] == plan["token"]]
        return plan["why"], card["kind"], names(card["radios"]), names(card.get("others", ())), [(names(move["radios"]), move["channel"], move["width"]) for move in card.get("to", ())], card

    def test_a_wide_channel(self):
        why, kind, radios, _others, moves, card = self.card(gateway((2.4, 1, 40, "Demo")), access_point("box", (2.4, 5, 20, "Box")), home=[("Thread", 15)])
        self.assertEqual((why, kind, radios, card["band_ghz"]), ("wide", "wide", ["router"], 2.4))
        self.assertIn((["router"], 1, 20), moves)

    def test_40_mhz_kept_by_moving_the_others(self):
        for channel, given in ((6, "between"), (1, "crowded")):
            why, kind, radios, others, moves, _card = self.card(gateway((2.4, 1, 40, "Demo", {"stations": 9})), access_point("box", (2.4, channel, 20, "Box")), modes=FAST)
            self.assertEqual((why, kind, radios, others, moves), ("keep", given, ["box"], ["router"], [(["box"], 11, 20)]))

    def test_a_channel_astride_another_one_and_a_channel_two_networks_share(self):
        why, kind, radios, others, moves, _card = self.card(gateway((2.4, 3, 20, "Demo")), access_point("box", (2.4, 1, 20, "Box")))
        self.assertEqual((why, kind, sorted([*radios, *others]), len(moves)), ("overlap", "between", ["box", "router"], 1))
        why, kind, radios, others, moves, card = self.card(gateway((2.4, 6, 20, "Demo", {"stations": 9})), access_point("box", (2.4, 6, 20, "Box", {"stations": 1})))
        self.assertEqual((why, kind, radios, others, card["channel"]), ("crowded", "crowded", ["box"], ["router"], 6))
        self.assertEqual(moves[0][0], ["box"])

    def test_one_place_of_5_ghz_that_can_be_parted_or_not(self):
        why, kind, radios, _others, moves, _card = self.card(gateway((5, 36, 80, "Demo")), access_point("box", (5, 44, 80, "Box")))
        self.assertEqual((why, kind, sorted(radios), len(moves)), ("shared", "shared", ["box", "router"], 1))

    def test_a_zigbee_network_the_wifi_leaves_or_that_moves(self):
        why, kind, radios, _others, moves, card = self.card(gateway((2.4, 6, 20, "Demo")), home=[("Zigbee", 18)])
        self.assertEqual((why, kind, radios, card["channel"], card["home"]), ("near", "near", ["router"], 6, [{"name": "Zigbee", "channel": 18}]))
        self.assertTrue(moves or card["home_channel"])

    def test_a_channel_the_neighbours_keep_busy(self):
        why, kind, radios, _others, moves, card = self.card(gateway((2.4, 1, 20, "Demo")), usage=every_24(c1=80, own={1: 5}))
        self.assertEqual((why, kind, radios, card["channel"], card["utilization"], len(moves)), ("load", "loaded", ["router"], 1, [80, 80], 1))


class RandomTests(unittest.TestCase):
    """Whatever the networks heard, an arrangement never makes a band worse, and one band gives one piece of advice at most."""

    def test_an_arrangement_holds_what_its_band_is_for(self):
        chance = random.Random(26122026)
        for case in range(240):
            rows = [gateway()]
            for index in range(chance.randint(1, 7)):
                radios = [(2.4, chance.randint(1, 13), chance.choice((20, 20, 40)), f"S{index}", {"utilization": chance.randint(0, 100), "stations": chance.randint(0, 12)}),
                          (5, chance.choice((36, 44, 52, 100, 116, 149)), chance.choice((20, 40, 80, 160)), f"F{index}", {"utilization": chance.randint(0, 100), "standard": chance.choice(("wifi5", "wifi6"))}),
                          (6, chance.choice((1, 33, 37, 69)), chance.choice((80, 160, 320)), f"X{index}", {"standard": "wifi7"})]
                rows.append(access_point(f"p{index}", *radios))
            heard = {**every_24({channel: chance.randint(0, 4) for channel in range(1, 14)}, **{f"c{channel}": chance.randint(0, 90) for channel in range(1, 14)}),
                     **usage(5, **{f"c{channel}": chance.randint(0, 60) for channel in (*range(36, 65, 4), *range(100, 129, 4))})} if case % 2 else {}
            modes = {band: chance.choice(MODES) for band in COMPATIBLE}
            answer = read(*rows, usage=heard, home=[("Thread", chance.randint(11, 26)), ("Zigbee", chance.randint(11, 26))], modes=modes)
            plans, former = told(answer, "plan"), told_without_modes(answer)
            cards = told_before(former)["advice"]
            self.assertEqual([item["token"] for item in cards], [item["token"] for item in former["advice"]], f"case {case}: a page of 2026.12.3.17 is given a card for each")
            self.assertNotIn("plan", {item["kind"] for item in cards})
            self.assertLessEqual({item["why"] for item in former["advice"] if item["kind"] == "plan"}, {"wide", "overlap", "crowded", "near", "load", "shared"})
            self.assertEqual(len({item["band_ghz"] for item in plans}), len(plans), f"case {case}: two arrangements of one band")
            self.assertEqual({f"{band['band_ghz']:g}": band["mode"] for band in answer["bands"]}, modes)
            for item in plans:
                band, compatible = item["band_ghz"], item["mode"] == "compatibility"
                before, after = ([(stand["channel"], stand["width"], possible_spans(band, stand["channel"], stand["width"])) for place in item["places"] for stand in (choose(place),)]
                                 for choose in (lambda place: place["from"], lambda place: place.get("to") or place["from"]))

                def met(stands, astride):
                    return sum(all(one[0] < two[1] and two[0] < one[1] for one in left[2] for two in right[2]) and (not astride or left[0] != right[0])
                               for index, left in enumerate(stands) for right in stands[index + 1:])
                # In performance networks may share a channel, never stand astride each other more than they do.
                if compatible or band == 2.4:
                    self.assertLessEqual(met(after, not compatible), met(before, not compatible), f"case {case}: {item}")
                if compatible:
                    self.assertTrue(all(width <= {2.4: 20, 5: 80, 6: 320}[band] for _, width, _ in after), f"case {case}: {item}")
                    self.assertTrue(all(now[1] >= then[1] for now, then in zip(before, after, strict=True)), "nothing gets wider")
                    self.assertFalse(any("to" in network for network in item.get("home", ())))
                self.assertTrue(any("to" in place for place in item["places"]) or any("to" in network for network in item["home"]), f"case {case}: {item}")


if __name__ == "__main__":
    unittest.main()
