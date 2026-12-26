"""One arrangement per band: every network of the home is placed at once, so that no advice contradicts another."""

import random
import unittest

from custom_components.ha_network_center.model.channel_arrangement import free_rooms
from custom_components.ha_network_center.model.channel_plan import possible_spans
from custom_components.ha_network_center.model.channel_usage import Usage
from custom_components.ha_network_center.model.wifi_advice_former import told_before

from .test_wifi_advice import access_point, gateway, names, read, told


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
    """2.4 GHz: three channels that do not touch each other, at 20 MHz."""

    def test_every_network_at_20_mhz_when_a_wide_one_meets_another(self):
        [item] = told(read(gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 1, 40, "Demo")), access_point("cellar", (2.4, 6, 20, "Cellar"))), "plan")
        self.assertEqual((item["why"], item["level"], item["width"], item["band_ghz"]), ("wide", "act", 20, 2.4))
        self.assertEqual(places(item), [(["router", "hall"], (1, 40), (1, 20)), (["cellar"], (6, 20), None)], "the one that does not change is told too")
        self.assertEqual(names(item["radios"]), ["router", "hall"], "the drawing marks what changes")

    def test_a_wide_network_that_meets_nobody_keeps_its_width(self):
        self.assertEqual(read(gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 1, 20, "Demo")))["advice"], [])
        self.assertEqual(read(gateway((2.4, 6, 40, "Demo")), access_point("hall", (2.4, 1, 20, "One")))["advice"], [], "the other side may be the one it takes")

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
        answer = read(*rows)
        [item] = told(answer, "plan")
        self.assertEqual((item["why"], item["level"], item["utilization"]), ("crowded", "info", [30, 40]))
        self.assertEqual([place for place in places(item) if place[2]], [(["garden"], (6, 20), (11, 20))])
        self.assertFalse(answer["fine"]["spread"])
        rows[0] = gateway((2.4, 6, 20, "Demo", {"utilization": 60, "stations": 8}))
        self.assertEqual(told(read(*rows), "plan")[0]["level"], "act", "the channel is busy more than half of the time")

    def test_three_networks_on_the_three_channels_are_fine(self):
        answer = read(gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two")))
        self.assertEqual((answer["advice"], answer["fine"]["spread"]), ([], True))
        self.assertFalse(read(gateway((2.4, 1, 20, "Demo")))["fine"]["spread"], "one network alone is spread over nothing")

    def test_a_fourth_network_shares_a_channel_and_nothing_is_asked(self):
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two")), access_point("three", (2.4, 11, 20, "Three"))]
        answer = read(*rows)
        self.assertEqual((answer["advice"], answer["fine"]["spread"]), ([], True))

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
        self.assertEqual(item["home"], [{"name": "Thread", "channel": 15, "state": "freed"}, {"name": "Zigbee", "channel": 25, "state": "clear"}])
        self.assertEqual([kind for kind in (one["kind"] for one in answer["advice"]) if kind != "plan"], [], "no other advice sends one of them elsewhere")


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
        answer = read(gateway((2.4, 6, 40, "Demo")), home=[("Thread", 20)])
        self.assertEqual((answer["advice"], answer["fine"]["clear"]), ([], []), "the Wi-Fi may stand there: neither covered nor clear for certain")

    def test_the_wifi_moves_when_a_channel_is_free(self):
        [item] = read(gateway((2.4, 1, 20, "Demo", {"utilization": 55})), home=[("Thread", 12)])["advice"]
        self.assertEqual((item["why"], item["level"], places(item)), ("near", "act", [(["router"], (1, 20), (6, 20))]))
        self.assertEqual(item["home"], [{"name": "Thread", "channel": 12, "state": "freed"}])

    def test_the_other_network_moves_when_the_three_channels_are_taken(self):
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two"))]
        [item] = read(*rows, home=[("Thread", 12)])["advice"]
        self.assertEqual((item["why"], item["level"], [place[2] for place in places(item)]), ("near", "info", [None, None, None]))
        self.assertEqual(item["home"], [{"name": "Thread", "channel": 12, "to": 25}])
        [item] = read(*rows, home=[("Thread", 12), ("Zigbee2MQTT", 25)])["advice"]
        self.assertEqual(item["home"][0]["to"], 20, "another network of the home already stands on 25")

    def test_two_networks_moved_do_not_meet_and_those_together_stay_together(self):
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two"))]
        [item] = read(*rows, home=[("A", 12), ("B", 12), ("C", 17)])["advice"]
        moves = {one["name"]: one["to"] for one in item["home"]}
        self.assertEqual(moves["A"], moves["B"])
        self.assertNotEqual(moves["A"], moves["C"])

    def test_what_cannot_be_freed_or_is_not_known_is_told_as_it_is(self):
        rows = [gateway((2.4, 3, 20, "Demo", {"stations": 9})), access_point("one", (2.4, 8, 20, "One", {"stations": 9})), access_point("two", (2.4, 13, 20, "Two")),
                access_point("three", (2.4, 13, 40, "Two"))]
        [item] = told(read(*rows, access_point("four", (2.4, 5, 20, "Four")), home=[("A", 12), ("B", 26)]), "plan")
        self.assertTrue(all("to" in one or one.get("state") in ("clear", "freed", "under") for one in item["home"]), item["home"])
        [item] = told(read(gateway((2.4, 6, 40, "Demo")), access_point("one", (2.4, 13, 20, "One")), access_point("two", (2.4, 13, 20, "Two")), home=[("A", 22)]), "plan")
        self.assertEqual(item["home"], [{"name": "A", "channel": 22}], "the second half of the wide channel may stand there")

    def test_without_a_radio_heard_nothing_is_said_of_them(self):
        answer = read(gateway(), home=[("Thread", 20)])
        self.assertEqual((answer["advice"], answer["fine"]["clear"]), ([], []))


class FastBandTests(unittest.TestCase):
    """5 and 6 GHz: a place for each network, narrower only when none is left as wide."""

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
        rows = [gateway((5, 100, 160, "Box", {"utilization": 27})), access_point("hall", (5, 48, 80, "Demo"), (5, 100, 160, "Demo-Fast", {"utilization": 27})),
                access_point("cellar", (5, 48, 80, "Cellar"))]
        [item] = told(read(*rows), "plan")
        self.assertEqual((item["why"], item["level"], item["width"], item["utilization"], item["apart"]), ("shared", "info", 80, [27, 27], True))
        self.assertEqual(places(item)[0], (["router"], (100, 160), (100, 80)), "a radio that gives up its width keeps its channel")
        self.assertEqual(item["places"][1]["radios"], [{"node_id": "hall", "index": 1}])
        spans = [span for place in item["places"] for stand in (place.get("to") or place["from"],) for span in possible_spans(5, stand["channel"], stand["width"])]
        self.assertTrue(all(one[1] <= two[0] or two[1] <= one[0] for index, one in enumerate(spans) for two in spans[index + 1:]), f"two networks still meet: {spans}")
        rows[0] = gateway((5, 100, 160, "Box", {"utilization": 85}))
        self.assertEqual(told(read(*rows), "plan")[0]["level"], "act")

    def test_networks_nothing_can_part_are_told_without_a_change(self):
        rows = [gateway((5, 36, 80, "N0"))] + [access_point(f"p{index}", (5, channel, 80, f"N{index}")) for index, channel in enumerate((36, 52, 100, 116), 1)]
        [item] = told(read(*rows), "plan")
        self.assertEqual((item["why"], item["level"], [place[2] for place in places(item)], "apart" in item), ("shared", "info", [None] * 5, False))
        self.assertEqual(names(item["radios"]), ["router", "p1"], "it is about the two that meet")

    def test_a_channel_only_others_make_busy_is_left(self):
        row = gateway((5, 36, 80, "Demo", {"utilization": 75}))
        [item] = told(read(row, usage=usage(5, **{f"c{channel}": 75 if channel < 52 else 4 for channel in (*range(36, 65, 4), *range(100, 129, 4))})), "plan")
        self.assertEqual((item["why"], item["level"], places(item)), ("load", "act", [(["router"], (36, 80), (52, 80))]))

    def test_a_channel_nobody_listened_to_is_no_quiet_one(self):
        rows = [gateway((5, 100, 80, "Demo", {"stations": 9})), access_point("hall", (5, 100, 80, "One"))]
        quiet = {f"c{channel}": 5 for channel in (36, 40, 44, 48, 100, 104, 108, 112)}
        self.assertEqual(places(told(read(*rows, usage=usage(5, **quiet)), "plan")[0])[1][2], (36, 80), "found quiet, before those nobody listened to")
        self.assertEqual(places(told(read(*rows, usage=usage(5, **{**quiet, "c44": 80})), "plan")[0])[1][2], (52, 80), "found busy, after them")

    def test_6_ghz_has_room_up_to_channel_93(self):
        [item] = told(read(gateway((6, 5, 160, "Demo")), access_point("box", (6, 5, 160, "Box"))), "plan")
        self.assertEqual([place[2] for place in places(item) if place[2]], [(33, 160)])
        self.assertFalse(any("radar" in place for place in item["places"]))

    def test_a_320_mhz_channel_of_unknown_place_shares_only_what_is_certain(self):
        self.assertEqual(read(gateway((6, 37, 320, "Demo")), access_point("box", (6, 1, 80, "Box")))["advice"], [])
        self.assertEqual(len(told(read(gateway((6, 37, 320, "Demo")), access_point("box", (6, 37, 80, "Box"))), "plan")), 1)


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
        answer = read(gateway((5, 100, 160, "Demo")), access_point("box", (5, 100, 160, "Box")), usage=everywhere)
        self.assertEqual(answer["rooms"], [], "the arrangement puts one of the two on the other half of the band")


class FormerPageTests(unittest.TestCase):
    """What a page opened before the update is given in the place of an arrangement: a card it knows, for its main reason."""

    def card(self, *rows, **given):
        answer = read(*rows, **given)
        [plan] = told(answer, "plan")
        [card] = [item for item in told_before(answer)["advice"] if item["token"] == plan["token"]]
        return plan["why"], card["kind"], names(card["radios"]), names(card.get("others", ())), [(names(move["radios"]), move["channel"], move["width"]) for move in card.get("to", ())], card

    def test_a_wide_channel(self):
        why, kind, radios, _others, moves, card = self.card(gateway((2.4, 1, 40, "Demo")), access_point("box", (2.4, 5, 20, "Box")), home=[("Thread", 15)])
        self.assertEqual((why, kind, radios, card["band_ghz"]), ("wide", "wide", ["router"], 2.4))
        self.assertIn((["router"], 1, 20), moves)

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

    def test_an_arrangement_never_brings_networks_together(self):
        chance = random.Random(26122026)
        for case in range(150):
            rows = [gateway()]
            for index in range(chance.randint(1, 7)):
                radios = [(2.4, chance.randint(1, 13), chance.choice((20, 20, 40)), f"S{index}", {"utilization": chance.randint(0, 100), "stations": chance.randint(0, 12)}),
                          (5, chance.choice((36, 44, 52, 100, 116, 149)), chance.choice((20, 80, 160)), f"F{index}", {"utilization": chance.randint(0, 100)})]
                rows.append(access_point(f"p{index}", *radios))
            heard = every_24({channel: chance.randint(0, 4) for channel in range(1, 14)}, **{f"c{channel}": chance.randint(0, 90) for channel in range(1, 14)}) if case % 2 else {}
            answer = read(*rows, usage=heard, home=[("Thread", chance.randint(11, 26)), ("Zigbee", chance.randint(11, 26))])
            plans = told(answer, "plan")
            former = {item["token"]: item for item in told_before(answer)["advice"]}
            self.assertEqual(list(former), [item["token"] for item in answer["advice"]], f"case {case}: a page of the version before is given a card for each")
            self.assertNotIn("plan", {item["kind"] for item in former.values()})
            self.assertEqual(len({item["band_ghz"] for item in plans}), len(plans), f"case {case}: two arrangements of one band")
            for item in plans:
                before, after = ([[possible_spans(item["band_ghz"], stand["channel"], stand["width"]) for place in item["places"] for stand in (choose(place),)]
                                 for choose in (lambda place: place["from"], lambda place: place.get("to") or place["from"])])

                def met(stands):
                    return sum(all(one[0] < two[1] and two[0] < one[1] for one in left for two in right) for index, left in enumerate(stands) for right in stands[index + 1:])
                self.assertLessEqual(met(after), met(before), f"case {case}: {item}")
                self.assertTrue(any("to" in place for place in item["places"]) or item["why"] == "shared" or any("to" in network for network in item["home"]), f"case {case}: {item}")


if __name__ == "__main__":
    unittest.main()
