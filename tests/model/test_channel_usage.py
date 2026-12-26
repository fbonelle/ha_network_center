"""How busy the channels are over the analyses, what that changes in the advice, and when 40 MHz may stay on 2.4 GHz."""

import unittest

from custom_components.ha_network_center.model.channel_plan import HomeNetwork
from custom_components.ha_network_center.model.channel_usage import Usage, combine, quiet_rooms, reached_24
from custom_components.ha_network_center.model.thresholds import DEFAULTS
from custom_components.ha_network_center.model.wifi_advice import wifi_advice

from .test_wifi_advice import access_point, gateway, told


def analysed(band=2.4, networks=None, **busy):
    """The usage of a band: channels as ``c1=38``, and the networks of others by channel."""
    return {(band, int(key[1:])): Usage(value, value // 2, (networks or {}).get(int(key[1:]), 0), value) for key, value in busy.items()}


def every_24(networks=None, **busy):
    return analysed(networks=networks, **{**{f"c{channel}": 10 for channel in range(1, 14)}, **busy})


def read(*rows, usage=None, home=()):
    return wifi_advice(rows, DEFAULTS, home=[HomeNetwork(name, channel) for name, channel in home], usage=usage)


class CombineTests(unittest.TestCase):
    def test_analyses_are_averaged_and_the_busiest_listener_tells_a_channel(self):
        found = combine([[(2.4, 1, 30, 10, 2), (2.4, 1, 50, 5, 1), (5, 36, 4, 4, 0)], [(2.4, 1, 20, 20, 4)]])
        self.assertEqual(found, {(2.4, 1): Usage(35, 12, 4, 50), (5, 36): Usage(4, 4, 0, 4)})
        self.assertEqual(combine([]), {})

    def test_the_longest_quiet_stretch_of_a_band(self):
        usage = {**analysed(5, c36=2, c40=2, c44=2, c48=2, c52=30, c100=1, c104=1, c108=1, c112=1, c116=1), **analysed(6, c1=1, c5=1, c9=1)}
        self.assertEqual(quiet_rooms(usage), [{"band_ghz": 5, "first": 100, "last": 116}], "three channels of 6 GHz are no room for 80 MHz")
        self.assertEqual(quiet_rooms(analysed(5, {104: 1}, c36=2, c40=2, c44=20, c48=2, c100=1, c104=1, c108=1, c112=1)), [])


class WideTests(unittest.TestCase):
    def test_the_standard_says_which_channels_a_wide_network_reaches(self):
        self.assertEqual((list(reached_24(1, 5)), list(reached_24(11, 7))), (list(range(1, 9)), list(range(4, 14))))

    def test_nothing_is_said_without_an_analysis_or_without_a_wide_network(self):
        self.assertNotIn("wide", read(gateway((2.4, 1, 40, "Demo"))))
        self.assertNotIn("channels", read(gateway((2.4, 1, 40, "Demo"))))
        self.assertNotIn("wide", read(gateway((2.4, 1, 40, "Demo")), usage=analysed(5, c36=1)))
        self.assertNotIn("wide", read(gateway((2.4, 1, 20, "Demo")), usage=every_24()))

    def test_it_stays_when_no_other_network_stands_where_it_reaches(self):
        answer = read(gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 11, 20, "One")), usage=every_24({11: 3, 1: 2}), home=[("Zigbee", 15), ("Thread", 25)])
        self.assertEqual(answer["wide"], {"answer": "now", "home": [{"name": "Zigbee", "channel": 15}], "radios": [{"node_id": "router"}], "channel": 1}, "one on its own channel, or out of reach, prevents nothing")

    def test_a_network_of_others_where_it_reaches_prevents_it(self):
        answer = read(gateway((2.4, 1, 40, "Demo")), usage=every_24({6: 4, 3: 1, 9: 3, 1: 2}))
        self.assertEqual({key: answer["wide"][key] for key in ("answer", "channel", "neighbours", "on")}, {"answer": "no", "channel": 1, "neighbours": 5, "on": [3, 6]})
        # The standard then asks 20 MHz of it, whether or not it covers a network of the home: that is the advice.
        [advice] = told(answer, "wide")
        self.assertEqual((advice["level"], advice["radios"], "others" in advice, "either" in advice), ("act", [{"node_id": "router"}], False, False))
        self.assertEqual(told(read(gateway((2.4, 1, 40, "Demo")), usage=every_24({1: 2})), "wide"), [])
        # The other end of the band is told when fewer networks prevent it there.
        answer = read(gateway((2.4, 1, 40, "Demo")), usage=every_24({3: 5, 12: 1}))
        self.assertEqual((answer["wide"]["channel"], answer["wide"]["neighbours"], answer["wide"]["on"]), (11, 1, [12]))

    def test_a_channel_nobody_listened_to_is_no_free_one(self):
        def answer(missing, networks=None):
            usage = {key: value for key, value in every_24(networks).items() if key[1] not in missing}
            return read(gateway((2.4, 1, 40, "Demo")), usage=usage).get("wide")
        self.assertIsNone(answer({5}), "channel 5 is reached from both ends")
        self.assertEqual((answer({2})["answer"], answer({2})["channel"]), ("moves", 11), "the other end was listened to")
        self.assertIsNone(answer({2}, {9: 1}), "taken at one end, unknown at the other")
        self.assertEqual(answer({2}, {9: 1, 3: 2})["answer"], "no", "taken at both ends")
        self.assertEqual(answer({12, 13})["answer"], "now", "channels a country leaves out")

    def test_the_networks_of_the_home_can_move_out_of_its_way(self):
        answer = read(gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 6, 20, "One")), access_point("attic", (2.4, 11, 20, "Two")),
                      usage=every_24({11: 2}), home=[("Zigbee", 15), ("Thread", 20)])
        self.assertEqual(answer["wide"], {"answer": "moves", "radios": [{"node_id": "router"}], "channel": 1, "left": 11, "shared": 2, "neighbours": 2,
                                          "to": [{"radios": [{"node_id": "hall"}], "channel": 11, "width": 20}], "home": [{"name": "Zigbee", "channel": 15}]})
        moved = read(gateway((2.4, 6, 40, "Demo")), usage=every_24())["wide"]
        self.assertEqual((moved["answer"], moved["channel"], moved["to"], moved["shared"]), ("moves", 1, [{"radios": [{"node_id": "router"}], "channel": 1, "width": 40}], 0))

    def test_the_main_wide_network_is_the_one_asked_about(self):
        rows = [gateway((2.4, 1, 40, "Demo", {"stations": 9})), access_point("cellar", (2.4, 11, 40, "Cellar", {"stations": 1}))]
        self.assertEqual(read(*rows, usage=every_24())["wide"]["radios"], [{"node_id": "router"}])

    def test_every_network_at_20_mhz_is_the_other_way(self):
        answer = read(gateway((2.4, 1, 40, "Demo", {"stations": 5})), access_point("hall", (2.4, 1, 20, "One", {"stations": 1})), usage=every_24(c1=70, c6=5, c11=8))
        self.assertEqual([(item["radios"][0]["node_id"], item["channel"], item["moved"], item["narrower"]) for item in answer["narrow"]],
                         [("router", 1, False, True), ("hall", 6, True, False)])


class AdviceTests(unittest.TestCase):
    def test_the_neighbours_count_in_the_channel_to_take(self):
        rows = [gateway((2.4, 3, 20, "Demo")), access_point("hall", (2.4, 1, 20, "One"))]
        [between] = told(read(*rows), "between")
        self.assertEqual(between["to"][0]["channel"], 6, "without an analysis, the nearest empty one")
        [between] = told(read(*rows, usage=every_24(c6=80, c11=20)), "between")
        self.assertEqual((between["to"][0]["channel"], between["to"][0]["utilization"], between["to"][0]["neighbours"]), (11, 20, 0))

    def test_a_channel_as_empty_is_better_when_it_is_much_quieter(self):
        rows = [gateway((2.4, 1, 20, "Demo", {"stations": 1})), access_point("hall", (2.4, 1, 20, "One", {"stations": 5})), access_point("attic", (2.4, 6, 20, "Two")),
                access_point("cellar", (2.4, 11, 20, "Three"))]
        self.assertEqual(told(read(*rows), "crowded"), [])
        [crowded] = told(read(*rows, usage=every_24(c1=75, c6=60, c11=12)), "crowded")
        self.assertEqual((crowded["to"][0]["channel"], crowded["to"][0]["utilization"]), (11, 12))

    def test_a_busy_channel_leads_to_the_quietest_measured_one(self):
        row = gateway((2.4, 1, 20, "Demo", {"utilization": 85, "stations": 4}))
        self.assertEqual(told(read(row), "loaded")[0]["channels"], [6, 11])
        [loaded] = told(read(row, usage=every_24(c1=85, c6=50, c11=12)), "loaded")
        self.assertEqual((loaded["quiet"], "channels" in loaded), ({"channel": 11, "utilization": 12}, False))

    def test_the_quietest_free_block_is_taken_on_5_ghz(self):
        rows = [gateway((5, 100, 80, "Demo", {"utilization": 80, "stations": 3})), access_point("hall", (5, 100, 80, "One", {"utilization": 80, "stations": 1}))]
        [shared] = told(read(*rows), "shared")
        self.assertEqual((shared["to"][0]["channel"], "neighbours" in shared["to"][0]), (36, False))
        usage = analysed(5, {36: 2, 44: 1}, **{f"c{channel}": 40 for channel in range(36, 50, 4)}, **{f"c{channel}": 3 for channel in range(52, 65, 4)}, c116=50)
        [shared] = told(read(*rows, usage=usage), "shared")
        self.assertEqual({key: shared["to"][0][key] for key in ("channel", "utilization", "neighbours")}, {"channel": 52, "utilization": 3, "neighbours": 0})

    def test_the_channels_come_with_the_advice(self):
        answer = read(usage=analysed(5, {40: 2}, c36=3, c40=9))
        self.assertEqual(answer["channels"], [{"band_ghz": 5, "channel": 36, "busy": 3, "own": 1, "networks": 0, "peak": 3},
                                              {"band_ghz": 5, "channel": 40, "busy": 9, "own": 4, "networks": 2, "peak": 9}])
        self.assertEqual(answer["rooms"], [])


if __name__ == "__main__":
    unittest.main()
