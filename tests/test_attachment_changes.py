"""Held Wi-Fi attachment changes: a flicker is not a change, the first value is a start."""

import unittest

from custom_components.ha_network_center.attachment_changes import DAILY_CAP, STABLE_SECONDS, AttachmentTracker


class AttachmentTrackerTests(unittest.TestCase):
    def test_the_first_value_is_a_starting_point(self):
        tracker = AttachmentTracker()
        self.assertIsNone(tracker.observe("phone", "band", 5, 0))
        self.assertIsNone(tracker.observe("phone", "band", 5, 10_000))

    def test_a_change_is_told_once_it_holds(self):
        tracker = AttachmentTracker()
        tracker.observe("phone", "band", 5, 0)
        self.assertIsNone(tracker.observe("phone", "band", 2.4, 100))
        self.assertIsNone(tracker.observe("phone", "band", 2.4, 100 + STABLE_SECONDS - 1))
        self.assertEqual(tracker.observe("phone", "band", 2.4, 100 + STABLE_SECONDS), (5, 2.4))
        self.assertIsNone(tracker.observe("phone", "band", 2.4, 100 + 2 * STABLE_SECONDS))

    def test_a_flicker_back_cancels_the_candidate(self):
        tracker = AttachmentTracker()
        tracker.observe("phone", "band", 5, 0)
        tracker.observe("phone", "band", 2.4, 100)
        tracker.observe("phone", "band", 5, 200)
        self.assertIsNone(tracker.observe("phone", "band", 2.4, 100 + STABLE_SECONDS))

    def test_a_missing_reading_says_nothing(self):
        tracker = AttachmentTracker()
        tracker.observe("phone", "access_point", "Living room", 0)
        self.assertIsNone(tracker.observe("phone", "access_point", None, 1_000))
        self.assertIsNone(tracker.observe("phone", "access_point", "Living room", 2_000))

    def test_a_day_tells_at_most_the_cap(self):
        tracker = AttachmentTracker()
        tracker.observe("phone", "band", 0, 0)
        told = 0
        for step in range(1, 2 * DAILY_CAP + 2):
            start = step * 2 * STABLE_SECONDS
            tracker.observe("phone", "band", step, start)
            told += tracker.observe("phone", "band", step, start + STABLE_SECONDS) is not None
        self.assertEqual(told, DAILY_CAP)
        # The next day tells again.
        tracker.observe("phone", "band", "next", 86_400)
        self.assertIsNotNone(tracker.observe("phone", "band", "next", 86_400 + STABLE_SECONDS))

    def test_departed_devices_are_forgotten(self):
        tracker = AttachmentTracker()
        tracker.observe("phone", "band", 5, 0)
        tracker.forget({"laptop"})
        self.assertIsNone(tracker.observe("phone", "band", 2.4, 1))
        self.assertEqual(tracker.held, {("phone", "band"): 2.4})


if __name__ == "__main__":
    unittest.main()
