"""How busy the channels are over the analyses, what that changes in the advice, and when 40 MHz may stay on 2.4 GHz."""

import unittest

from custom_components.ha_network_center.model.channel_plan import HomeNetwork
from custom_components.ha_network_center.model.channel_usage import Usage, combine, reached_24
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


class WideTests(unittest.TestCase):
    def test_the_standard_says_which_channels_a_wide_network_reaches(self):
        self.assertEqual((list(reached_24(1, 5)), list(reached_24(11, 7))), (list(range(1, 9)), list(range(4, 14))))

    def test_nothing_is_said_without_an_analysis_or_without_a_wide_network(self):
        self.assertNotIn("wide", read(gateway((2.4, 1, 40, "Demo"))))
        self.assertNotIn("channels", read(gateway((2.4, 1, 40, "Demo"))))
        self.assertNotIn("wide", read(gateway((2.4, 1, 40, "Demo")), usage=analysed(5, c36=1)))
        self.assertNotIn("wide", read(gateway((2.4, 1, 20, "Demo")), usage=every_24()))

    def test_it_stays_when_no_other_network_stands_where_it_reaches(self):
        answer = read(gateway((2.4, 1, 40, "Demo")), access_point("hall", (2.4, 11, 20, "One")), usage=every_24({11: 3, 1: 2}), home=[("Thread", 25)])
        self.assertEqual(answer["wide"], {"answer": "now", "radios": [{"node_id": "router"}], "channel": 1}, "one on its own channel, or out of reach, prevents nothing")
        self.assertEqual(told(answer, "plan"), [])

    def test_a_zigbee_network_under_it_is_reason_enough_to_go_back_to_20_mhz(self):
        answer = read(gateway((2.4, 1, 40, "Demo")), usage=every_24(), home=[("Zigbee", 15), ("Thread", 25)])
        self.assertNotIn("wide", answer, "it is not said to stay beside the arrangement that narrows it")
        [advice] = told(answer, "plan")
        self.assertEqual((advice["why"], [item["state"] for item in advice["home"]]), ("wide", ["clear", "freed"]))

    def test_a_network_of_others_where_it_reaches_prevents_it(self):
        answer = read(gateway((2.4, 1, 40, "Demo")), usage=every_24({6: 4, 3: 1, 9: 3, 1: 2}))
        self.assertEqual({key: answer["wide"][key] for key in ("answer", "channel", "neighbours", "on")}, {"answer": "no", "channel": 1, "neighbours": 5, "on": [3, 6]})
        # The standard then asks 20 MHz of it, whether or not it covers a network of the home: that is the advice.
        [advice] = told(answer, "plan")
        self.assertEqual((advice["level"], advice["why"], advice["radios"]), ("act", "wide", [{"node_id": "router"}]))
        self.assertEqual(told(read(gateway((2.4, 1, 40, "Demo")), usage=every_24({1: 2})), "plan"), [])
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
        self.assertEqual(read(*rows, usage=every_24({3: 1, 9: 1}))["wide"]["radios"], [{"node_id": "router"}])
        answer = read(*rows, usage=every_24())
        self.assertEqual(("wide" in answer, [place["to"]["width"] for place in told(answer, "plan")[0]["places"]]), (False, [20, 20]), "two wide ones meet between their channels")

    def test_the_channels_come_with_the_advice(self):
        answer = read(usage=analysed(5, {40: 2}, c36=3, c40=9))
        self.assertEqual(answer["channels"], [{"band_ghz": 5, "channel": 36, "busy": 3, "own": 1, "networks": 0, "peak": 3},
                                              {"band_ghz": 5, "channel": 40, "busy": 9, "own": 4, "networks": 2, "peak": 9}])
        self.assertEqual(answer["rooms"], [])


if __name__ == "__main__":
    unittest.main()
