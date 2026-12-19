"""Held Wi-Fi attachment changes: a flicker is not a change, the first value is a start, a burst is its source's."""

import unittest

from custom_components.ha_network_center.attachment_changes import (
    BURST_MIN,
    BURST_SECONDS,
    DAILY_CAP,
    STABLE_SECONDS,
    AttachmentTracker,
    bursts,
)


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
        self.assertEqual(tracker.observe("phone", "band", 2.4, 100 + STABLE_SECONDS), (5, 2.4, 100))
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
            held = tracker.observe("phone", "band", step, start + STABLE_SECONDS) is not None
            told += held and tracker.tell("phone", start + STABLE_SECONDS)
        self.assertEqual(told, DAILY_CAP)
        # The next day tells again.
        tracker.observe("phone", "band", "next", 86_400)
        self.assertIsNotNone(tracker.observe("phone", "band", "next", 86_400 + STABLE_SECONDS))
        self.assertTrue(tracker.tell("phone", 86_400 + STABLE_SECONDS))

    def test_departed_devices_are_forgotten(self):
        tracker = AttachmentTracker()
        tracker.observe("phone", "band", 5, 0)
        tracker.forget({"laptop"})
        self.assertIsNone(tracker.observe("phone", "band", 2.4, 1))
        self.assertEqual(tracker.held, {("phone", "band"): 2.4})

    def test_a_burst_of_one_source_is_its_event_and_the_devices_keep_their_value(self):
        tracker = AttachmentTracker()
        clients = [f"client {index}" for index in range(BURST_MIN + 1)]
        for client in clients:
            tracker.observe(client, "access_point", "Upstairs", 0)
            tracker.observe(client, "access_point", "Router", 100)
        held = [(client, "access_point", *tracker.observe(client, "access_point", "Router", 100 + STABLE_SECONDS), "router")
                for client in clients]
        group, = bursts(held)
        self.assertEqual(len(group), len(clients))
        for client, field, before, after, _since, _source in group:
            tracker.absorb(client, field, before, after)
        # While the router keeps naming itself, and once it names the real access point again, nothing is a change.
        for now in (2_000, 5_000):
            self.assertIsNone(tracker.observe(clients[0], "access_point", "Router", now))
        for now in (6_000, 6_000 + STABLE_SECONDS):
            self.assertIsNone(tracker.observe(clients[0], "access_point", "Upstairs", now))
        self.assertEqual(tracker.held[(clients[0], "access_point")], "Upstairs")
        # A real move afterwards is told again.
        tracker.observe(clients[0], "access_point", "Router", 7_000)
        self.assertEqual(tracker.observe(clients[0], "access_point", "Router", 7_000 + STABLE_SECONDS), ("Upstairs", "Router", 7_000))

    def test_only_many_simultaneous_changes_of_one_source_to_one_value_are_a_burst(self):
        def change(client, after="Router", since=0, source="router", field="access_point"):
            return (client, field, "Upstairs", after, since, source)
        few = [change(f"c{index}") for index in range(BURST_MIN - 1)]
        self.assertEqual(bursts(few), [])
        spread = [change(f"c{index}", since=index * (BURST_SECONDS + 1)) for index in range(BURST_MIN)]
        self.assertEqual(bursts(spread), [], "changes that began minutes apart are each a device's")
        mixed = [change("a"), change("b", after="Attic"), change("c", source="other"), change("d", field="band")]
        self.assertEqual(bursts(mixed), [])
        unknown = [change(f"c{index}", source=None) for index in range(BURST_MIN)]
        self.assertEqual(bursts(unknown), [], "changes whose source is not known are not grouped")
        self.assertEqual(len(bursts([change(f"c{index}", since=index) for index in range(BURST_MIN)])), 1)

    def test_held_values_survive_a_restart_and_damage_is_set_aside(self):
        tracker = AttachmentTracker()
        tracker.observe("phone", "access_point", "Upstairs", 0)
        tracker.observe("phone", "band", 5, 0)
        stored = tracker.export()
        self.assertEqual(stored, {"phone": {"access_point": "Upstairs", "band": 5}})
        restarted = AttachmentTracker()
        self.assertEqual(restarted.restore({**stored, "gone": {"band": 5}, "bad": "x"}, {"phone": "phone"}), 1)
        self.assertEqual(restarted.restore({"phone": {"colour": "blue", "band": True}}, {"phone": "phone"}), 2)
        self.assertEqual((restarted.restore(None, {}), restarted.restore([], {})), (0, 1))
        # Back on its old access point after the restart: not a change, not a new starting point.
        self.assertIsNone(restarted.observe("phone", "access_point", "Upstairs", 10))
        restarted.observe("phone", "access_point", "Attic", 20)
        self.assertEqual(restarted.observe("phone", "access_point", "Attic", 20 + STABLE_SECONDS), ("Upstairs", "Attic", 20))


if __name__ == "__main__":
    unittest.main()
