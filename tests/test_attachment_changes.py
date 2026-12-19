"""Held Wi-Fi attachment changes: a flicker is not a change, the first value is a start, a burst is its source's."""

import unittest

from custom_components.ha_network_center.attachment_changes import (
    BURST_MIN,
    BURST_SECONDS,
    DAILY_CAP,
    RETURN_SECONDS,
    STABLE_SECONDS,
    AttachmentTracker,
    Burst,
    Change,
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
        self.assertEqual(tracker.observe("phone", "band", 2.4, 100 + STABLE_SECONDS), Change("phone", "band", 5, 2.4, 100, None))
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

    @staticmethod
    def on_upstairs(count=BURST_MIN + 1):
        """A tracker whose clients, all reported by one router, sit on the access point upstairs."""
        tracker = AttachmentTracker()
        clients = [f"client {index}" for index in range(count)]
        for client in clients:
            tracker.observe(client, "access_point", "Upstairs", 0, "router")
        return tracker, clients

    @staticmethod
    def poll(tracker, values, now):
        """One refresh: every client's value, then the bursts and the changes told on their own."""
        confirmed = [change for client, value in values.items()
                     if (change := tracker.observe(client, "access_point", value, now, "router")) is not None]
        return tracker.settle(confirmed, now)

    def test_a_burst_of_one_source_is_its_event_and_its_end_is_not_a_change(self):
        tracker, clients = self.on_upstairs()
        self.poll(tracker, dict.fromkeys(clients, "Router"), 100)
        bursts, single = self.poll(tracker, dict.fromkeys(clients, "Router"), 100 + STABLE_SECONDS)
        self.assertEqual((bursts, single), ([Burst("router", "access_point", "Router", tuple(clients))], []))
        # The devices take what their source says now.
        self.assertEqual(tracker.held[(clients[0], "access_point")], "Router")
        # While the router keeps naming itself, and once it names the real access point again, nothing is told.
        for now, value in ((2_000, "Router"), (5_000, "Router"), (6_000, "Upstairs"), (6_000 + STABLE_SECONDS, "Upstairs")):
            self.assertEqual(self.poll(tracker, dict.fromkeys(clients, value), now), ([], []))
        self.assertEqual(tracker.held[(clients[0], "access_point")], "Upstairs")
        self.assertEqual(tracker.returning, {})
        # A real move afterwards is told again.
        self.poll(tracker, {clients[0]: "Router"}, 7_000)
        self.assertEqual(self.poll(tracker, {clients[0]: "Router"}, 7_000 + STABLE_SECONDS),
                         ([], [Change(clients[0], "access_point", "Upstairs", "Router", 7_000, "router")]))

    def test_a_burst_spread_over_several_refreshes_is_still_one_event(self):
        # The router's report reaches the clients one refresh after the other, five seconds apart.
        tracker, clients = self.on_upstairs(6)
        starts = {client: 100 + 5 * index for index, client in enumerate(clients)}
        told: list[object] = []
        for now in range(100, 100 + STABLE_SECONDS + 60, 5):
            bursts, single = self.poll(tracker, {client: "Router" if now >= starts[client] else "Upstairs" for client in clients}, now)
            told += bursts + single
        self.assertEqual(told, [Burst("router", "access_point", "Router", tuple(clients))])
        # A client whose change began well after the others is its own.
        tracker, clients = self.on_upstairs(BURST_MIN)
        starts = {client: 100 + index * (BURST_SECONDS + 5) for index, client in enumerate(clients)}
        told = []
        for now in range(100, 100 + STABLE_SECONDS + 3 * BURST_SECONDS, 5):
            bursts, single = self.poll(tracker, {client: "Router" if now >= starts[client] else "Upstairs" for client in clients}, now)
            told += bursts + single
        self.assertEqual([type(item) for item in told], [Change] * BURST_MIN, "changes that began minutes apart are each a device's")

    def test_only_many_changes_of_one_source_to_one_value_are_a_burst(self):
        def change(client, after="Router", since=0.0, source="router", field="access_point"):
            return Change(client, field, "Upstairs", after, since, source)
        tracker = AttachmentTracker()
        few = [change(f"c{index}") for index in range(BURST_MIN - 1)]
        self.assertEqual(tracker.settle(few, 600), ([], few))
        mixed = [change("a"), change("b", after="Attic"), change("c", source="other"), change("d", field="band")]
        self.assertEqual(tracker.settle(mixed, 600)[0], [])
        unknown = [change(f"c{index}", source=None) for index in range(BURST_MIN)]
        self.assertEqual(tracker.settle(unknown, 600), ([], unknown), "changes whose source is not known are not grouped")
        self.assertEqual(len(tracker.settle([change(f"c{index}", since=float(index)) for index in range(BURST_MIN)], 600)[0]), 1)

    def test_a_return_long_after_a_burst_or_to_another_value_is_a_change(self):
        tracker, clients = self.on_upstairs()
        self.poll(tracker, dict.fromkeys(clients, "Router"), 100)
        self.poll(tracker, dict.fromkeys(clients, "Router"), 100 + STABLE_SECONDS)
        # One client moves on to a third access point: a change of its own, from what its source last said.
        self.poll(tracker, {clients[0]: "Attic"}, 2_000)
        self.assertEqual(self.poll(tracker, {clients[0]: "Attic"}, 2_000 + STABLE_SECONDS)[1],
                         [Change(clients[0], "access_point", "Router", "Attic", 2_000, "router")])
        # Another comes back to its old access point more than a day later: by then it is a move.
        late = 100 + STABLE_SECONDS + RETURN_SECONDS + 10
        self.poll(tracker, {clients[1]: "Upstairs"}, late)
        self.assertEqual(self.poll(tracker, {clients[1]: "Upstairs"}, late + STABLE_SECONDS)[1],
                         [Change(clients[1], "access_point", "Router", "Upstairs", late, "router")])

    def test_held_values_survive_a_restart_and_damage_is_set_aside(self):
        tracker = AttachmentTracker()
        tracker.observe("phone", "access_point", "Upstairs", 0)
        tracker.observe("phone", "band", 5, 0)
        stored = tracker.export()
        self.assertEqual(stored, {"held": {"phone": {"access_point": "Upstairs", "band": 5}}, "returning": {}})
        restarted = AttachmentTracker()
        self.assertEqual(restarted.restore({"held": {**stored["held"], "gone": {"band": 5}, "bad": "x"}}, {"phone": "phone"}), 1)
        self.assertEqual(restarted.restore({"held": {"phone": {"colour": "blue", "band": True}}}, {"phone": "phone"}), 2)
        self.assertEqual((restarted.restore(None, {}), restarted.restore([], {}), restarted.restore({"held": []}, {})), (0, 1, 1))
        # A replaced value needs the value that replaced it, a text or a finite number and a time.
        self.assertEqual(AttachmentTracker().restore({"returning": {"phone": {"band": [5, 10.0]}}}, {"phone": "phone"}), 1)
        self.assertEqual(restarted.restore({"returning": {"phone": {"band": [5], "access_point": ["Attic", "soon"]}}}, {"phone": "phone"}), 2)
        self.assertEqual(restarted.returning, {})
        # Back on its old access point after the restart: not a change, not a new starting point.
        self.assertIsNone(restarted.observe("phone", "access_point", "Upstairs", 10))
        restarted.observe("phone", "access_point", "Attic", 20)
        self.assertEqual(restarted.observe("phone", "access_point", "Attic", 20 + STABLE_SECONDS),
                         Change("phone", "access_point", "Upstairs", "Attic", 20, None))

    def test_a_restart_while_a_burst_lasts_tells_nothing_again(self):
        tracker, clients = self.on_upstairs()
        self.poll(tracker, dict.fromkeys(clients, "Router"), 100)
        self.poll(tracker, dict.fromkeys(clients, "Router"), 100 + STABLE_SECONDS)
        restarted = AttachmentTracker()
        self.assertEqual(restarted.restore(tracker.export(), {client: client for client in clients}), 0)
        # The router still names itself after the restart, then names the real access point again.
        for now, value in ((1_000, "Router"), (1_000 + STABLE_SECONDS, "Router"), (3_000, "Upstairs"), (3_000 + STABLE_SECONDS, "Upstairs")):
            self.assertEqual(self.poll(restarted, dict.fromkeys(clients, value), now), ([], []))
        self.assertEqual(restarted.held[(clients[0], "access_point")], "Upstairs")


if __name__ == "__main__":
    unittest.main()
