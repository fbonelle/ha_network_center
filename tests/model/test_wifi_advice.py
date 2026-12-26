"""What the radios heard and the signals read suggest changing in the Wi-Fi."""

import asyncio
import inspect
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from homeassistant.config_entries import ConfigEntryState

from custom_components.ha_network_center.const import WIFI_ADVICE_ASIDE
from custom_components.ha_network_center.model.channel_plan import HomeNetwork, elsewhere, heard_radios, possible_spans
from custom_components.ha_network_center.model.impact import ImpactMap
from custom_components.ha_network_center.model.thresholds import DEFAULTS
from custom_components.ha_network_center.model.wifi_advice import MAX_ASIDE, wifi_advice
from custom_components.ha_network_center.panel import insight_commands

LIMITS = dict(DEFAULTS)


def access_point(key, *radios, parent="router", kind="access_point"):
    """An access point with radios given as (band, channel, width, name, facts)."""
    declared, heard = [], []
    for place, (band, channel, width, name, *facts) in enumerate(radios):
        bssid = f"02:00:5e:{sum(key.encode()) % 256:02x}:00:{place:02x}"
        declared.append({"band_ghz": band, "networks": [{"ssid": name, "bssid": bssid}]})
        if channel:
            heard.append({"bssid": bssid, "band_ghz": band, "channel": channel, "channel_width_mhz": width, **(facts[0] if facts else {})})
    return {"node_id": key, "name": key, "node_type": kind, "parent_id": parent, "link": "wired", "wifi_radios": declared,
            "heard_radios": heard, "effective_status": "online"}


def gateway(*radios):
    return access_point("router", *radios, parent=None, kind="router")


def client(key, parent, dbm, level="weak", band=5, **fields):
    return {"node_id": key, "name": key, "node_type": "device", "link": "wifi", "observed_wifi_parent_id": parent, "wifi_band_ghz": band,
            "effective_status": "online", "link_quality": {"signal_dbm": dbm, "signal_level": level}, **fields}


def read(*rows, aside=(), findings=(), home=(), **limits):
    return wifi_advice(rows, {**LIMITS, **limits}, aside, findings, [HomeNetwork(name, channel) for name, channel in home])


def told(answer, kind):
    return [item for item in answer["advice"] if item["kind"] == kind]


def names(items):
    return [item["node_id"] for item in items]


class SpanTests(unittest.TestCase):
    def test_a_channel_of_2_4_ghz_at_20_and_at_40_mhz(self):
        self.assertEqual(possible_spans(2.4, 1, 20), ((2402, 2422),))
        self.assertEqual(possible_spans(2.4, 6, 20), ((2427, 2447),))
        self.assertEqual(possible_spans(2.4, 14, 20), ((2474, 2494),))
        self.assertEqual(possible_spans(2.4, 1, 40), ((2402, 2442),), "the second half stands on channel 5")
        self.assertEqual(possible_spans(2.4, 11, 40), ((2432, 2472),), "the second half stands on channel 7")
        self.assertEqual(possible_spans(2.4, 6, 40), ((2427, 2467), (2407, 2447)), "either side is possible")

    def test_a_wide_channel_of_5_ghz_is_a_fixed_block(self):
        self.assertEqual(possible_spans(5, 48, 160), ((5170, 5330),))
        self.assertEqual(possible_spans(5, 100, 160), ((5490, 5650),))
        self.assertEqual(possible_spans(5, 116, 80), ((5570, 5650),))
        self.assertEqual(possible_spans(5, 44, 40), ((5210, 5250),))
        self.assertEqual(possible_spans(5, 157, 80), ((5735, 5815),))

    def test_a_channel_of_6_ghz_and_the_two_places_of_320_mhz(self):
        self.assertEqual(possible_spans(6, 1, 20), ((5945, 5965),))
        self.assertEqual(possible_spans(6, 37, 160), ((6105, 6265),))
        self.assertEqual(possible_spans(6, 5, 320), ((5945, 6265),))
        self.assertEqual(possible_spans(6, 37, 320), ((5945, 6265), (6105, 6425)))

    def test_a_width_or_a_channel_that_does_not_exist_there(self):
        self.assertEqual(possible_spans(5, 132, 160), ((5650, 5670),), "no 160 MHz block stands there")
        self.assertEqual(possible_spans(5, 70, 20), ())


class RadioTests(unittest.TestCase):
    def test_a_radio_is_one_whatever_its_networks_and_needs_a_channel(self):
        row = access_point("hall", (5, 36, 80, "Demo", {"utilization": 20, "stations": 2}), (5, None, None, "Demo-2"))
        row["wifi_radios"][0]["networks"].append({"ssid": "Demo-IoT", "bssid": "02:00:5e:00:01:01"})
        row["heard_radios"].append({"bssid": "02:00:5e:00:01:01", "band_ghz": 5, "channel": 36, "utilization": 25, "stations": 3})
        row["wifi_radios"].append({"networks": [{"ssid": "Demo-3"}]})
        [radio] = heard_radios(ImpactMap.of([gateway(), row], None))
        self.assertEqual((radio.width, radio.utilization, radio.stations, radio.index), (80, 25, 5, 1))
        self.assertEqual(radio.group, ("router", ("Demo", "Demo-IoT")))

    def test_a_bssid_declared_without_a_name_belongs_to_its_equipment(self):
        row = gateway((2.4, 6, 20, "Demo"))
        del row["wifi_radios"][0]["networks"][0]["ssid"]
        self.assertEqual(heard_radios(ImpactMap.of([row], None))[0].group, ("router", ("router",)))

    def test_a_radio_without_an_announced_width_takes_20_mhz(self):
        [radio] = heard_radios(ImpactMap.of([gateway((2.4, 6, None, "Demo"))], None))
        self.assertEqual((radio.width, radio.certain, radio.index), (20, (2427, 2447), None))


class WideTests(unittest.TestCase):
    def test_40_mhz_over_the_radios_of_another_channel(self):
        answer = read(gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 1, 40, "Demo")),
                      access_point("cellar", (2.4, 11, 40, "Demo-Cellar")), access_point("garden", (2.4, 6, 20, "Demo-IoT")))
        [item] = told(answer, "wide")
        self.assertEqual((names(item["radios"]), names(item["others"])), (["router", "hall", "cellar"], ["garden"]))
        self.assertEqual((item["level"], item["band_ghz"]), ("act", 2.4))

    def test_two_wide_radios_that_only_meet_each_other(self):
        [item] = told(read(gateway((2.4, 1, 40, "Demo")), access_point("cellar", (2.4, 11, 40, "Demo-Cellar"))), "wide")
        self.assertEqual((names(item["radios"]), names(item["others"])), (["router", "cellar"], ["cellar"]))

    def test_an_unknown_side_is_told_as_such_when_both_meet_a_radio(self):
        answer = read(gateway((2.4, 6, 40, "Demo")), access_point("hall", (2.4, 1, 20, "One")), access_point("garden", (2.4, 11, 20, "Two")))
        [item] = told(answer, "wide")
        self.assertEqual((item["either"], names(item["others"])), (True, ["hall", "garden"]))
        self.assertEqual(told(read(gateway((2.4, 6, 40, "Demo")), access_point("hall", (2.4, 1, 20, "One"))), "wide"), [],
                         "the other side may be the one it takes")

    def test_nobody_on_another_channel_is_no_advice(self):
        self.assertEqual(read(gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 1, 20, "Demo")))["advice"], [])
        self.assertEqual(read(gateway((2.4, 1, 20, "Demo")), access_point("hall", (2.4, 6, 20, "Demo")))["advice"], [])

    def test_a_channel_between_two_clear_ones(self):
        [item] = told(read(gateway((2.4, 3, 20, "Demo")), access_point("hall", (2.4, 1, 20, "One"))), "between")
        self.assertEqual((names(item["radios"]), names(item["others"])), (["router"], ["hall"]))
        self.assertEqual(item["to"], [{"radios": [{"node_id": "router"}], "channel": 6, "free": True}])
        self.assertEqual(read(gateway((2.4, 13, 20, "Demo")), access_point("hall", (2.4, 1, 20, "One")))["advice"], [])


class SharedTests(unittest.TestCase):
    # A third network that leaves nothing free on 5 GHz: what the two others may do is then theirs to share.
    FULL = access_point("full", (5, 36, 160, "Full"))

    def test_the_lightest_of_two_networks_goes_where_nobody_of_the_home_is(self):
        rows = [gateway((5, 100, 160, "Demo", {"utilization": 22, "stations": 9})), access_point("box", (5, 100, 160, "Demo-Box", {"utilization": 27, "stations": 2}))]
        [item] = told(read(*rows), "shared")
        self.assertEqual((item["level"], item["utilization"], item["networks"]), ("info", [22, 27], 2))
        self.assertEqual(item["to"], [{"radios": [{"node_id": "box"}], "channel": 36, "width": 160, "free": True, "radar": True}])
        self.assertNotIn("split", item)
        # Half as wide when no place as wide is left, and radars are not named where there are none.
        [item] = told(read(*rows, access_point("full", (5, 52, 80, "Full"))), "shared")
        self.assertEqual(item["to"], [{"radios": [{"node_id": "box"}], "channel": 36, "width": 80, "free": True}])

    def test_two_networks_in_one_wide_channel_could_have_half_each_when_nothing_is_free(self):
        [item] = told(read(gateway((5, 100, 160, "Demo")), access_point("box", (5, 100, 160, "Demo-Box")), self.FULL), "shared")
        self.assertEqual(item["split"], {"width": 80, "channels": [100, 116]})
        self.assertNotIn("to", item)

    def test_a_mesh_moves_whole_and_the_single_access_point_goes_first(self):
        rows = [gateway((5, 36, 80, "Demo")), access_point("hall", (5, 36, 80, "Demo")), access_point("box", (5, 36, 80, "Demo-Box"), (5, 52, 80, "Demo-Box"))]
        [item] = told(read(*rows), "shared")
        self.assertEqual(item["to"], [{"radios": [{"node_id": "box", "index": 1}], "channel": 100, "width": 80, "free": True, "radar": True}])

    def test_a_network_that_fits_in_a_half_stays_where_it_is(self):
        [item] = told(read(gateway((5, 36, 160, "Demo")), access_point("box", (5, 52, 80, "Demo-Box")), access_point("full", (5, 100, 160, "Full"))), "shared")
        self.assertEqual(item["to"], [{"radios": [{"node_id": "router"}], "channel": 36, "width": 80, "free": True}])
        self.assertNotIn("utilization", item)

    def test_the_same_20_mhz_channel_has_no_half(self):
        rows = [access_point(f"one-{channel}", (5, channel, 20, f"Net-{channel}")) for channel in (*range(40, 65, 4), *range(100, 141, 4))]
        [item] = told(read(gateway((5, 36, 20, "Demo")), access_point("box", (5, 36, 20, "Demo-Box")), *rows), "shared")
        self.assertFalse(item.keys() & {"split", "to"})

    def test_a_busy_shared_channel_is_to_do_and_not_told_twice(self):
        answer = read(gateway((5, 36, 80, "Demo", {"utilization": 82})), access_point("box", (5, 36, 80, "Demo-Box", {"utilization": 20})))
        self.assertEqual([(item["kind"], item["level"]) for item in answer["advice"]], [("shared", "act")])

    def test_three_networks_are_told_together(self):
        [item] = told(read(gateway((5, 36, 160, "Demo")), access_point("one", (5, 36, 40, "One")), access_point("two", (5, 60, 40, "Two"))), "shared")
        self.assertEqual((item["networks"], names(item["radios"])), (3, ["router", "one", "two"]))
        # The one that meets both leaves alone: the two others do not meet.
        self.assertEqual([(names(move["radios"]), move["channel"], move["width"]) for move in item["to"]], [(["router"], 100, 160)])

    def test_networks_that_meet_one_after_the_other_make_one_advice(self):
        rows = [gateway((5, 36, 40, "A")), access_point("b", (5, 36, 80, "B")), access_point("c", (5, 44, 40, "B"), (5, 52, 80, "C")),
                access_point("d", (5, 60, 40, "D"))]
        self.assertEqual(sorted(item["networks"] for item in told(read(*rows), "shared")), [2, 2])
        rows[1] = access_point("b", (5, 36, 160, "B"))
        self.assertEqual([item["networks"] for item in told(read(*rows), "shared")], [4])

    def test_a_mesh_shares_its_channel_on_purpose(self):
        answer = read(gateway((5, 48, 160, "Demo")), access_point("hall", (5, 48, 160, "Demo")), access_point("attic", (5, 48, 160, "Demo")))
        self.assertEqual((answer["advice"], answer["fine"]["together"]), ([], [["attic", "hall", "router"]]))

    def test_the_same_name_under_another_router_is_another_network(self):
        rows = [gateway((5, 36, 80, "Demo")), access_point("other", (5, 36, 80, "Demo"), parent=None, kind="router")]
        self.assertEqual(told(read(*rows), "shared")[0]["networks"], 2)

    def test_a_320_mhz_channel_of_unknown_place_shares_only_what_is_certain(self):
        rows = [gateway((6, 37, 320, "Demo")), access_point("box", (6, 5, 20, "Demo-Box"))]
        self.assertEqual(read(*rows)["advice"], [])
        rows[1] = access_point("box", (6, 41, 20, "Demo-Box"))
        self.assertEqual(len(told(read(*rows), "shared")), 1)


class ChannelTests(unittest.TestCase):
    """The 2.4 GHz channel to take: named only when what is heard says that it is better."""

    def moves(self, answer, kind):
        return [(names(move["radios"]), move["channel"], move["free"], move.get("utilization")) for item in told(answer, kind) for move in item["to"]]

    def test_two_networks_on_one_channel_while_another_is_free(self):
        answer = read(gateway((2.4, 6, 20, "Demo", {"utilization": 40, "stations": 8})), access_point("hall", (2.4, 6, 20, "Demo", {"utilization": 30})),
                      access_point("garden", (2.4, 6, 20, "Garden", {"utilization": 35})), access_point("cellar", (2.4, 1, 20, "Cellar")))
        [item] = told(answer, "crowded")
        self.assertEqual((names(item["radios"]), names(item["others"]), item["channel"], item["level"], item["utilization"]),
                         (["garden"], ["router", "hall"], 6, "info", [30, 40]))
        self.assertEqual(self.moves(answer, "crowded"), [(["garden"], 11, True, None)])
        self.assertFalse(answer["fine"]["spread"])

    def test_every_network_of_a_crowded_channel_but_one_leaves(self):
        rows = [gateway((2.4, 6, 20, "Demo", {"utilization": 60})), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 6, 20, "Two"))]
        answer = read(*rows)
        self.assertEqual(self.moves(answer, "crowded"), [(["router"], 1, True, None), (["one"], 11, True, None)])
        self.assertEqual(told(answer, "crowded")[0]["level"], "act", "the channel is busy more than half of the time")

    def test_a_channel_taken_by_as_many_has_to_be_much_quieter(self):
        def rows(load):
            return [gateway((2.4, 6, 20, "Demo", {"utilization": 65})), access_point("one", (2.4, 6, 20, "One", {"utilization": 62})),
                    access_point("two", (2.4, 1, 20, "Two", {"utilization": 60})), access_point("three", (2.4, 11, 20, "Three", {"utilization": load}))]
        self.assertEqual(self.moves(read(*rows(30)), "crowded"), [(["router"], 11, False, 30)])
        answer = read(*rows(45))
        self.assertEqual((told(answer, "crowded"), answer["fine"]["spread"]), ([], True))

    def test_three_networks_on_the_three_clear_channels_are_fine(self):
        answer = read(gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two")))
        self.assertEqual((answer["advice"], answer["fine"]["spread"]), ([], True))
        self.assertFalse(read(gateway((2.4, 1, 20, "Demo")))["fine"]["spread"], "one network alone is spread over nothing")

    def test_a_network_already_told_where_to_go_is_not_sent_elsewhere(self):
        answer = read(gateway((2.4, 3, 20, "Demo")), access_point("one", (2.4, 1, 20, "One")), access_point("two", (2.4, 6, 20, "Two")),
                      access_point("three", (2.4, 11, 20, "Three")))
        self.assertEqual(sum(names(move["radios"]) == ["router"] for item in answer["advice"] for move in item.get("to", ())), 1)

    def test_a_wide_channel_astride_two_clear_ones_is_told_which_to_take(self):
        answer = read(gateway((2.4, 3, 40, "Demo")), access_point("one", (2.4, 1, 20, "One")), access_point("two", (2.4, 6, 20, "Two")))
        self.assertEqual(self.moves(answer, "wide"), [(["router"], 11, True, None)])
        self.assertNotIn("to", told(read(gateway((2.4, 1, 40, "Demo")), access_point("two", (2.4, 6, 20, "Two"))), "wide")[0])

    def test_5_ghz_stops_where_access_points_agree_everywhere(self):
        def radio(channel, width):
            return heard_radios(ImpactMap.of([gateway((5, channel, width, "Demo"))], None))
        taken = [item for channel in (36, 52, 100) for item in radio(channel, 80)]
        self.assertEqual(elsewhere(radio(36, 80), taken, False), (116, 80))
        self.assertEqual(elsewhere(radio(36, 160), taken, True), (116, 80))
        self.assertIsNone(elsewhere(radio(36, 160), taken, False))
        self.assertIsNone(elsewhere(radio(36, 80), taken, True), "half of 80 MHz costs more than sharing")
        self.assertEqual(elsewhere(radio(36, 40), [*taken, *radio(116, 80)], False), (132, 40))

    def test_a_channel_the_analysis_did_not_listen_to_is_no_quiet_one(self):
        moving = heard_radios(ImpactMap.of([gateway((5, 100, 80, "Demo"))], None))
        quiet = {(5, channel): 10 for channel in (36, 40, 44, 48)}
        self.assertEqual(elsewhere(moving, [], False, quiet), (36, 80), "found quiet, before one nobody listened to")
        self.assertEqual(elsewhere(moving, [], False, {**quiet, (5, 44): 80}), (52, 80), "found busy, after one nobody listened to")
        self.assertEqual(elsewhere(moving, [], False, {(2.4, 1): 90}), (36, 80), "nothing listened to on that band: the lowest")

    def test_6_ghz_has_room_up_to_channel_93(self):
        answer = read(gateway((6, 5, 160, "Demo")), access_point("box", (6, 5, 160, "Box")))
        self.assertEqual(told(answer, "shared")[0]["to"], [{"radios": [{"node_id": "router"}], "channel": 33, "width": 160, "free": True}])


class HomeTests(unittest.TestCase):
    """Zigbee and Thread stand on 2.4 GHz too: what covers them, and which side should move."""

    def test_a_wide_channel_covers_a_zigbee_network_it_would_leave_free_at_20_mhz(self):
        answer = read(gateway((2.4, 11, 40, "Demo")), home=[("Zigbee ZHA", 20), ("Thread", 20), ("Zigbee2MQTT", 25)])
        [item] = answer["advice"]
        self.assertEqual((item["kind"], item["level"], item["home"]), ("wide", "act", [{"name": "Thread", "channel": 20}, {"name": "Zigbee ZHA", "channel": 20}]))
        self.assertNotIn("others", item)
        self.assertEqual(answer["fine"]["clear"], [{"name": "Zigbee2MQTT", "channel": 25}])
        self.assertEqual(answer["home"][0], {"name": "Thread", "channel": 20, "low": 2449, "high": 2451})
        self.assertNotEqual(item["token"], read(gateway((2.4, 11, 40, "Demo")), home=[("Thread", 20)])["advice"][0]["token"])

    def test_the_side_of_a_wide_channel_is_not_guessed(self):
        self.assertEqual(read(gateway((2.4, 6, 40, "Demo")), home=[("Thread", 20)])["advice"], [])
        self.assertEqual(read(gateway((2.4, 6, 40, "Demo")), home=[("Thread", 20)])["fine"]["clear"], [], "the Wi-Fi may stand there")

    def test_the_wifi_moves_when_it_costs_nothing(self):
        answer = read(gateway((2.4, 1, 20, "Demo", {"utilization": 55})), home=[("Thread", 12)])
        [item] = answer["advice"]
        self.assertEqual((item["kind"], item["level"], item["channel"], item["home"]), ("near", "act", 1, [{"name": "Thread", "channel": 12}]))
        self.assertEqual((item["to"][0]["channel"], "home_channel" in item), (6, False))

    def test_the_other_network_moves_when_the_three_channels_are_taken(self):
        rows = [gateway((2.4, 1, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 11, 20, "Two"))]
        [item] = read(*rows, home=[("Thread", 12)])["advice"]
        self.assertEqual((item["level"], item["home_channel"], "to" in item), ("info", 25, False))
        [item] = read(*rows, home=[("Thread", 12), ("Zigbee2MQTT", 25)])["advice"]
        self.assertEqual(item["home_channel"], 20, "another network of the home already stands on 25")

    def test_a_change_of_the_wifi_already_asked_is_not_asked_twice(self):
        answer = read(gateway((2.4, 6, 20, "Demo")), access_point("one", (2.4, 6, 20, "One")), access_point("two", (2.4, 1, 20, "Two")), home=[("Thread", 17)])
        self.assertEqual([item["kind"] for item in answer["advice"]], ["crowded", "near"])
        self.assertEqual(names(answer["advice"][1]["radios"]), ["one"], "the network that leaves channel 6 no longer covers it")

    def test_without_a_radio_heard_nothing_is_said_of_them(self):
        answer = read(gateway(), home=[("Thread", 20)])
        self.assertEqual((answer["advice"], answer["fine"]["clear"]), ([], []))


class LoadTests(unittest.TestCase):
    def test_a_busy_channel_names_a_quieter_one(self):
        answer = read(gateway((2.4, 1, 20, "Demo", {"utilization": 80})), access_point("hall", (2.4, 6, 20, "One", {"utilization": 60})),
                      access_point("garden", (2.4, 11, 20, "Two", {"utilization": 30})))
        [item] = told(answer, "loaded")
        self.assertEqual((names(item["radios"]), item["channel"], item["quiet"]), (["router"], 1, {"channel": 11, "utilization": 30}))

    def test_no_channel_is_much_quieter(self):
        answer = read(gateway((2.4, 1, 20, "Demo", {"utilization": 80})), access_point("hall", (2.4, 6, 20, "One", {"utilization": 55})))
        [item] = told(answer, "loaded")
        self.assertEqual((item["channels"], "quiet" in item), ([11], False), "nobody of the home is on 11: it is to try")
        answer = read(gateway((2.4, 1, 20, "Demo", {"utilization": 80})), access_point("hall", (2.4, 6, 20, "One", {"utilization": 55})),
                      access_point("garden", (2.4, 11, 20, "Two", {"utilization": 60})))
        self.assertFalse(told(answer, "loaded")[0].keys() & {"quiet", "channels", "to", "faster"}, "a home without 5 GHz is not sent to it")
        answer = read(gateway((2.4, 1, 20, "Demo", {"utilization": 80}), (5, 36, 80, "Demo", {})), access_point("hall", (2.4, 6, 20, "One", {"utilization": 55})),
                      access_point("garden", (2.4, 11, 20, "Two", {"utilization": 60})))
        self.assertTrue(told(answer, "loaded")[0]["faster"])

    def test_a_busy_mesh_is_told_once_with_its_place_on_5_ghz(self):
        [item] = read(gateway((5, 36, 80, "Demo", {"utilization": 75})), access_point("hall", (5, 36, 80, "Demo", {"utilization": 82})))["advice"]
        self.assertEqual((item["kind"], names(item["radios"]), item["utilization"]), ("loaded", ["router", "hall"], [75, 82]))
        self.assertEqual((item["to"][0]["channel"], names(item["to"][0]["radios"])), (52, ["router", "hall"]))

    def test_the_threshold_in_force_decides(self):
        row = gateway((5, 36, 80, "Demo", {"utilization": 60, "stations": 4}))
        self.assertEqual(read(row)["advice"], [])
        self.assertEqual(len(told(read(row, radio_loaded_percent=50), "loaded")), 1)

    def test_a_busy_channel_without_a_client_is_told_for_information(self):
        [item] = read(gateway((2.4, 6, 20, "Demo", {"utilization": 55, "stations": 0})))["advice"]
        self.assertEqual((item["kind"], item["level"], item["utilization"]), ("idle", "info", [55, 55]))
        self.assertEqual(read(gateway((2.4, 6, 20, "Demo", {"utilization": 49, "stations": 0})))["advice"], [])


class WeakTests(unittest.TestCase):
    def test_a_weak_client_of_5_ghz_is_offered_the_2_4_ghz_network_that_has_its_own_name(self):
        rows = [gateway((5, None, None, "Demo"), (2.4, None, None, "Demo-2G")), client("speaker", "router", -91), client("console", "router", -72)]
        [item] = read(*rows)["advice"]
        self.assertEqual((item["kind"], item["level"], item["network"]), ("weak", "act", "Demo-2G"))
        self.assertEqual([(one["node_id"], one["signal_dbm"]) for one in item["clients"]], [("speaker", -91), ("console", -72)])

    def test_one_name_on_both_bands_or_a_guest_network_is_no_choice(self):
        rows = [gateway((5, None, None, "Demo"), (2.4, None, None, "Demo")), client("console", "router", -72)]
        self.assertEqual([(item["level"], "network" in item) for item in read(*rows)["advice"]], [("info", False)])
        rows[0] = gateway((5, None, None, "Demo"), (2.4, None, None, "Demo-Guests"))
        rows[0]["wifi_radios"][1]["networks"][0]["purpose"] = "guest"
        self.assertNotIn("network", read(*rows)["advice"][0])

    def test_an_old_signal_an_absent_client_and_a_fair_one_say_nothing(self):
        stale = client("one", "router", -90)
        stale["link_quality"]["signal_stale"] = True
        answer = read(gateway(), stale, client("two", "router", -90, effective_status="offline"), client("three", "router", -65, "fair"),
                      client("four", "router", -50, "good"))
        self.assertEqual((answer["advice"], answer["fine"]["good"], answer["fine"]["fair"]), ([], 1, 1))


class AnswerTests(unittest.TestCase):
    def test_what_is_to_do_comes_first_and_a_token_holds_while_the_advice_does(self):
        def rows(load):
            return [gateway((2.4, 1, 40, "Demo", {"utilization": load, "stations": 0})), access_point("hall", (2.4, 6, 20, "One")),
                    client("console", "router", -72)]
        first, second = read(*rows(55)), read(*rows(60))
        self.assertEqual([item["level"] for item in first["advice"]], ["act", "info", "info"])
        self.assertEqual([item["token"] for item in first["advice"]], [item["token"] for item in second["advice"]], "a load that moves changes nothing")
        token = first["advice"][0]["token"]
        self.assertEqual([item["aside"] for item in read(*rows(55), aside=[token])["advice"]], [True, False, False])
        moved = rows(55)
        moved[1] = access_point("hall", (2.4, 5, 20, "One"))
        self.assertNotEqual(read(*moved)["advice"][0]["token"], token)

    def test_the_protection_is_fine_only_when_it_is_heard_and_nothing_is_to_review(self):
        row = gateway((5, 36, 80, "Demo", {"security": "wpa3"}))
        self.assertTrue(read(row)["fine"]["protected"])
        self.assertFalse(read(row, findings=[{"kind": "open"}])["fine"]["protected"])
        self.assertFalse(read(gateway((5, 36, 80, "Demo")))["fine"]["protected"])

    def test_the_radios_give_the_room_they_take_in_every_case(self):
        [radio] = read(gateway((2.4, 6, 40, "Demo", {"utilization": 12, "stations": 0})))["radios"]
        self.assertEqual(radio, {"node_id": "router", "band_ghz": 2.4, "channel": 6, "width": 40, "low": 2427, "high": 2447,
                                 "network": 0, "utilization": 12, "stations": 0})

    def test_nothing_heard_and_nothing_read(self):
        self.assertEqual(read(), {"advice": [], "home": [], "radios": [],
                                  "fine": {"good": 0, "fair": 0, "protected": False, "spread": False, "clear": [], "together": []}})


class CommandTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        rows = [gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 6, 20, "One"))]
        self.entry = SimpleNamespace(state=ConfigEntryState.LOADED, options={}, runtime_data=SimpleNamespace(
            home_networks=None, home_networks_lock=asyncio.Lock(), channel_watch=SimpleNamespace(usage=lambda now: {}), get_snapshot=lambda: {"nodes": rows, "thresholds": LIMITS, "wifi_security": []}))

        def update(entry, options):
            entry.options = options
        self.hass = SimpleNamespace(config=SimpleNamespace(components=set()), config_entries=SimpleNamespace(async_entries=lambda domain: [self.entry], async_update_entry=MagicMock(side_effect=update)))

    async def ask(self, command, **message):
        target = MagicMock()
        await inspect.unwrap(getattr(insight_commands, command))(self.hass, target, {"id": 1, **message})
        return target

    async def test_advice_is_set_aside_and_taken_back(self):
        token = (await self.ask("wifi_advice")).send_result.call_args.args[1]["advice"][0]["token"]
        answer = (await self.ask("set_aside_wifi_advice", token=token, aside=True)).send_result.call_args.args[1]
        self.assertEqual((answer["advice"][0]["aside"], self.entry.options), (True, {WIFI_ADVICE_ASIDE: [token]}))
        await self.ask("set_aside_wifi_advice", token=token, aside=True)
        self.assertEqual(self.hass.config_entries.async_update_entry.call_count, 1, "the same answer writes nothing")
        answer = (await self.ask("set_aside_wifi_advice", token=token, aside=False)).send_result.call_args.args[1]
        self.assertEqual((answer["advice"][0]["aside"], self.entry.options), (False, {WIFI_ADVICE_ASIDE: []}))

    async def test_advice_nobody_gives_is_refused_and_the_oldest_leaves(self):
        target = await self.ask("set_aside_wifi_advice", token="0" * 16, aside=True)
        self.assertEqual(target.send_error.call_args.args[:2], (1, "not_found"))
        self.hass.config_entries.async_update_entry.assert_not_called()
        kept = [f"{number:016x}" for number in range(MAX_ASIDE)]
        self.entry.options = {WIFI_ADVICE_ASIDE: ["damaged", *kept]}
        token = (await self.ask("wifi_advice")).send_result.call_args.args[1]["advice"][0]["token"]
        await self.ask("set_aside_wifi_advice", token=token, aside=True)
        self.assertEqual(self.entry.options[WIFI_ADVICE_ASIDE], [*kept[1:], token])

    async def test_no_log_names_an_equipment_or_a_network(self):
        with self.assertLogs(insight_commands._LOGGER, "DEBUG") as logs:
            await self.ask("wifi_advice")
        self.assertFalse(any(word in line for line in logs.output for word in ("router", "hall", "Demo", "One")), logs.output)


if __name__ == "__main__":
    unittest.main()
