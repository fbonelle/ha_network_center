"""A duration written in a log line reads without a division."""

import unittest

from custom_components.ha_network_center.model.spans import span


class SpanTests(unittest.TestCase):
    def test_a_duration_reads_in_the_units_a_log_reader_knows(self):
        for seconds, written in ((0, "0s"), (0.25, "250ms"), (0.0004, "1ms"), (1, "1s"), (42, "42s"), (59.6, "1m"), (60, "1m"),
                                 (90, "1m30s"), (300, "5m"), (3600, "1h"), (4312, "1h11m52s"), (86400, "1d"), (90061, "1d1h1m1s"),
                                 (604800, "7d")):
            self.assertEqual(span(seconds), written, seconds)

    def test_what_is_no_duration_says_so_and_never_fails(self):
        for value in (None, float("nan"), float("inf"), "300", True, [1]):
            self.assertEqual(span(value), "none", repr(value))
        self.assertEqual(span(-5), "0s")
        self.assertTrue(span(10**400).endswith("s"), "a whole number no float holds is written like any other")
