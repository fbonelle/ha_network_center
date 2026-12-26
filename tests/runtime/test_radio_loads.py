"""The load of a radio over the last ten minutes: what the Wi-Fi advice rests on."""

import unittest

from custom_components.ha_network_center.runtime.radio_loads import WINDOW, RadioLoads


class RadioLoadTests(unittest.TestCase):
    def setUp(self):
        self.loads = RadioLoads()

    def hear(self, now, value, bssid="a"):
        self.loads.observe({bssid: {"utilization": value}}, now)

    def test_a_figure_counts_for_as_long_as_it_held(self):
        self.hear(1000, 20)
        self.assertEqual(self.loads.averages(1000), {"a": 20}, "the first reading is what is known")
        for now in range(1005, 1100, 5):
            self.hear(now, 20)
        self.hear(1100, 80)
        self.assertEqual(self.loads.averages(1200), {"a": 50})
        self.assertEqual(self.loads.averages(1400), {"a": 65})

    def test_only_the_last_ten_minutes_count(self):
        self.hear(1000, 100)
        self.hear(1300, 10)
        self.assertEqual(self.loads.averages(1300 + WINDOW), {"a": 10})
        self.hear(1300 + WINDOW, 10)
        self.assertEqual(self.loads.averages(1300 + WINDOW), {"a": 10})
        self.hear(1300 + WINDOW + 60, 70)
        self.assertEqual(self.loads.averages(1300 + WINDOW + 120), {"a": 16}, "the figure read before the window holds in it")

    def test_a_peak_does_not_make_a_busy_channel(self):
        for now in range(0, 600, 5):
            self.hear(now, 95 if now == 300 else 30)
        self.assertEqual(self.loads.averages(600), {"a": 31})

    def test_a_radio_no_longer_heard_is_forgotten_and_a_clock_set_back_starts_again(self):
        self.hear(1000, 90)
        self.hear(1100, 40, "b")
        self.assertEqual(self.loads.averages(1100), {"b": 40})
        self.hear(500, 10, "b")
        self.assertEqual(self.loads.averages(600), {"b": 10})

    def test_what_is_no_load_is_not_read(self):
        for value in (None, "80", True, float("nan"), -1, 101):
            self.hear(1000, value)
            self.assertEqual(self.loads.averages(1000), {}, value)


if __name__ == "__main__":
    unittest.main()
