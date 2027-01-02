"""How busy the channels are over the analyses, and what comes of it with the advice."""

import unittest

from custom_components.ha_network_center.model.channel_usage import Usage, combine, reached_24
from custom_components.ha_network_center.model.thresholds import DEFAULTS
from custom_components.ha_network_center.model.wifi_advice import wifi_advice



def analysed(band=2.4, networks=None, **busy):
    """The usage of a band: channels as ``c1=38``, and the networks of others by channel."""
    return {(band, int(key[1:])): Usage(value, value // 2, (networks or {}).get(int(key[1:]), 0), value) for key, value in busy.items()}


class CombineTests(unittest.TestCase):
    def test_analyses_are_averaged_and_the_busiest_listener_tells_a_channel(self):
        found = combine([[(2.4, 1, 30, 10, 2), (2.4, 1, 50, 5, 1), (5, 36, 4, 4, 0)], [(2.4, 1, 20, 20, 4)]])
        self.assertEqual(found, {(2.4, 1): Usage(35, 12, 4, 50), (5, 36): Usage(4, 4, 0, 4)})
        self.assertEqual(combine([]), {})


class ReachTests(unittest.TestCase):
    def test_the_standard_says_which_channels_a_wide_network_reaches(self):
        self.assertEqual((list(reached_24(1, 5)), list(reached_24(11, 7))), (list(range(1, 9)), list(range(4, 14))))

    def test_the_channels_come_with_the_advice(self):
        answer = wifi_advice([], [], DEFAULTS, usage=analysed(5, {40: 2}, c36=3, c40=9))
        self.assertEqual(answer["channels"], [{"band_ghz": 5, "channel": 36, "busy": 3, "own": 1, "networks": 0, "peak": 3},
                                              {"band_ghz": 5, "channel": 40, "busy": 9, "own": 4, "networks": 2, "peak": 9}])
        self.assertEqual(answer["rooms"], [])


if __name__ == "__main__":
    unittest.main()
