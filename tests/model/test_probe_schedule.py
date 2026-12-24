"""The interrogation cycle of the identification probes and reverse DNS: its interval, its hour and a request by hand."""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

from custom_components.ha_network_center.const import PROBE_INTERVAL_HOURS, PROBE_START_HOUR
from custom_components.ha_network_center.model.probe_schedule import cycle_start, due, interval_hours, next_cycle, start_hour

PARIS = ZoneInfo("Europe/Paris")


def at(*fields):
    return datetime(*fields, tzinfo=PARIS).timestamp()


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.zone = dt_util.get_default_time_zone()
        dt_util.set_default_time_zone(PARIS)

    def tearDown(self):
        dt_util.set_default_time_zone(self.zone)

    def test_the_settings_in_force_fall_back_to_their_defaults(self):
        self.assertEqual((interval_hours({}), start_hour({})), (24, None))
        self.assertEqual((interval_hours({PROBE_INTERVAL_HOURS: 6}), start_hour({PROBE_START_HOUR: 3})), (6, 3))
        self.assertEqual((interval_hours({PROBE_INTERVAL_HOURS: 0}), interval_hours({PROBE_INTERVAL_HOURS: True})), (24, 24))
        self.assertIsNone(start_hour({PROBE_START_HOUR: 24}))

    def test_without_an_hour_each_device_keeps_its_own_interval(self):
        self.assertIsNone(cycle_start(at(2026, 12, 20, 12), 24, None))
        self.assertIsNone(next_cycle(at(2026, 12, 20, 12), 24, None))
        self.assertTrue(due(None, 1000.0, 24, None), "a device never asked is asked")
        self.assertFalse(due(1000.0, 1000.0 + 86399, 24, None))
        self.assertTrue(due(1000.0, 1000.0 + 86400, 24, None))
        self.assertTrue(due(1000.0, 1000.0 + 3600, 1, None), "an interval of one hour")

    def test_a_daily_cycle_opens_at_its_hour(self):
        self.assertEqual(cycle_start(at(2026, 12, 20, 2, 59), 24, 3), at(2026, 12, 19, 3))
        self.assertEqual(cycle_start(at(2026, 12, 20, 3), 24, 3), at(2026, 12, 20, 3))
        self.assertEqual(next_cycle(at(2026, 12, 20, 23), 24, 3), at(2026, 12, 21, 3))
        self.assertFalse(due(at(2026, 12, 20, 3, 5), at(2026, 12, 20, 23), 24, 3))
        self.assertTrue(due(at(2026, 12, 20, 2, 50), at(2026, 12, 20, 3, 1), 24, 3), "asked before the cycle opened")

    def test_a_cycle_of_several_days_falls_on_the_same_days_whatever_the_daylight_saving(self):
        opened = cycle_start(at(2026, 3, 28, 12), 72, 3)
        self.assertEqual(opened, at(2026, 3, 26, 3))
        following = next_cycle(at(2026, 3, 28, 12), 72, 3)
        self.assertEqual(following, at(2026, 3, 29, 3), "still 03:00 after the change to summer time on 29 March")
        self.assertEqual(following - opened, 3 * 86400 - 3600, "three calendar days, one hour shorter")

    def test_a_cycle_of_hours_counts_from_the_hour_each_day(self):
        self.assertEqual(cycle_start(at(2026, 12, 20, 14, 30), 5, 3), at(2026, 12, 20, 13))
        self.assertEqual(next_cycle(at(2026, 12, 20, 23, 30), 5, 3), at(2026, 12, 21, 3),
                         "the count of the day stops at the next day's hour")
        self.assertEqual(cycle_start(at(2026, 12, 20, 1), 5, 3), at(2026, 12, 19, 23))
        # A cycle that crossed midnight still ends at that morning's hour: with seven hours from
        # 03:00, the cycle open at 01:00 started at midnight and the next one opens at 03:00.
        self.assertEqual(cycle_start(at(2026, 12, 20, 1), 7, 3), at(2026, 12, 20, 0))
        self.assertEqual(next_cycle(at(2026, 12, 20, 1), 7, 3), at(2026, 12, 20, 3))
        self.assertFalse(due(at(2026, 12, 20, 0, 30), at(2026, 12, 20, 2, 59), 7, 3))
        self.assertTrue(due(at(2026, 12, 20, 0, 30), at(2026, 12, 20, 3), 7, 3), "due when the next cycle opens, as announced")
        opened = cycle_start(at(2026, 12, 20, 12), 36, 3)
        self.assertEqual(next_cycle(at(2026, 12, 20, 12), 36, 3) - opened, 36 * 3600, "an interval over a day in hours")

    def test_a_request_by_hand_makes_every_device_due_once(self):
        self.assertTrue(due(1000.0, 1100.0, 24, None, forced_at=1050.0))
        self.assertFalse(due(1060.0, 1100.0, 24, None, forced_at=1050.0), "asked since the request")
        self.assertTrue(due("damaged", 1100.0, 24, None), "a time that cannot be read means never asked")
