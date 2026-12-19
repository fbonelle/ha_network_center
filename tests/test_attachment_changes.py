"""Held Wi-Fi attachment changes: a flicker is not a change, the first value is a start, a burst is its source's."""

import unittest

from custom_components.ha_network_center.attachment_changes import ENDED_SECONDS, AttachmentTracker, Burst, Change
from custom_components.ha_network_center.thresholds import (
    ATTACHMENT_DAILY_LINES, ATTACHMENT_STABLE_MINUTES, BURST_MIN_CLIENTS, BURST_WINDOW_MINUTES, DEFAULTS,
)

STABLE_SECONDS = DEFAULTS[ATTACHMENT_STABLE_MINUTES] * 60
BURST_SECONDS = DEFAULTS[BURST_WINDOW_MINUTES] * 60
BURST_MIN = DEFAULTS[BURST_MIN_CLIENTS]
DAILY_CAP = DEFAULTS[ATTACHMENT_DAILY_LINES]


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
    def on_upstairs(count=BURST_MIN + 1, limits=DEFAULTS):
        """A tracker whose clients, all reported by one router, sit on the access point upstairs."""
        tracker = AttachmentTracker(limits)
        clients = [f"client {index}" for index in range(count)]
        for client in clients:
            tracker.observe(client, "access_point", "Upstairs", 0, "router")
        return tracker, clients

    @staticmethod
    def poll(tracker, values, now, answered=False):
        """One refresh: every client's value, then the bursts that start and the changes told on their own."""
        confirmed = [change for client, value in values.items()
                     if (change := tracker.observe(client, "access_point", value, now, "router", answered)) is not None]
        return tracker.settle(confirmed, now)

    def started(self, count=BURST_MIN + 1):
        """A burst in progress: every client reported on the router itself."""
        tracker, clients = self.on_upstairs(count)
        self.poll(tracker, dict.fromkeys(clients, "Router"), 100)
        bursts, single = self.poll(tracker, dict.fromkeys(clients, "Router"), 100 + STABLE_SECONDS)
        self.assertEqual(single, [])
        self.assertEqual(tracker.progress(100 + STABLE_SECONDS), [])
        return tracker, clients, bursts[0]

    def test_a_burst_of_one_source_is_one_event_with_its_start_and_its_end(self):
        tracker, clients, burst = self.started()
        self.assertIsInstance(burst, Burst)
        self.assertEqual((burst.source, burst.field, burst.after, burst.total, burst.nodes, burst.started),
                         ("router", "access_point", "Router", len(clients), tuple(clients), 100))
        self.assertEqual(burst.remaining, len(clients))
        # The devices take what their source says now.
        self.assertEqual(tracker.held[(clients[0], "access_point")], "Router")
        # While the router keeps naming itself nothing is told and nothing ends, however long it lasts.
        for now in (2_000, 5_000, 30 * 86_400):
            self.assertEqual(self.poll(tracker, dict.fromkeys(clients, "Router"), now), ([], []))
            self.assertEqual(tracker.progress(now), [])
        # The clients come back one after the other, days later: no line, only the count goes down.
        late = 30 * 86_400
        for index, client in enumerate(clients):
            start = late + 1_000 + index * 5_000
            self.assertEqual(self.poll(tracker, {client: "Upstairs"}, start), ([], []))
            self.assertEqual(self.poll(tracker, {client: "Upstairs"}, start + STABLE_SECONDS), ([], []))
            ended = tracker.progress(start + STABLE_SECONDS)
            self.assertEqual(burst.remaining, len(clients) - index - 1)
            self.assertEqual(ended, [], "the end waits until nobody has been reported that way for a while")
        last = late + 1_000 + (len(clients) - 1) * 5_000 + STABLE_SECONDS
        self.assertEqual(tracker.progress(last + STABLE_SECONDS - 1), [])
        self.assertEqual(tracker.progress(last + STABLE_SECONDS), [burst])
        self.assertEqual((burst.ended, burst.count("returned"), burst.count("moved")), (last, len(clients), 0))
        self.assertEqual((tracker.bursts, tracker.ended, tracker.returning), ({}, [burst], {}))
        # Ended, it is told once; a real move afterwards is told again.
        self.assertEqual(tracker.progress(last + 2 * STABLE_SECONDS), [])
        self.poll(tracker, {clients[0]: "Router"}, last + 7_000)
        self.assertEqual(self.poll(tracker, {clients[0]: "Router"}, last + 7_000 + STABLE_SECONDS),
                         ([], [Change(clients[0], "access_point", "Upstairs", "Router", last + 7_000, "router")]))

    def test_a_client_that_leaves_a_burst_for_another_value_is_told_from_the_value_it_held_before(self):
        tracker, clients, burst = self.started()
        self.poll(tracker, {clients[0]: "Attic"}, 2_000)
        self.assertEqual(self.poll(tracker, {clients[0]: "Attic"}, 2_000 + STABLE_SECONDS)[1],
                         [Change(clients[0], "access_point", "Upstairs", "Attic", 2_000, "router")],
                         "the line names the access point before the burst, not the router")
        self.assertEqual(tracker.progress(2_000 + STABLE_SECONDS), [])
        self.assertEqual((burst.remaining, burst.count("moved"), burst.count("returned")), (len(clients) - 1, 1, 0))
        self.assertEqual(burst.remaining_at(1_999), len(clients))
        self.assertEqual(burst.remaining_at(2_000 + STABLE_SECONDS), len(clients) - 1)

    def test_a_client_its_router_no_longer_reports_does_not_hold_the_end(self):
        tracker, clients, burst = self.started()
        stay, *others = clients
        # Every other client comes back; the last one is switched off: the router answers, without a value.
        for client in others:
            self.poll(tracker, {client: "Upstairs"}, 1_000)
        self.poll(tracker, {client: "Upstairs" for client in others}, 1_000 + STABLE_SECONDS)
        self.poll(tracker, {stay: None}, 1_000 + STABLE_SECONDS, answered=True)
        self.assertEqual(tracker.progress(1_000 + STABLE_SECONDS), [])
        self.assertEqual(burst.remaining, 0)
        self.poll(tracker, {stay: None}, 1_000 + 2 * STABLE_SECONDS, answered=True)
        self.assertEqual(tracker.progress(1_000 + 2 * STABLE_SECONDS), [burst])
        # Switched on again on its old access point, long after the end: still no line.
        self.poll(tracker, {stay: "Upstairs"}, 90_000)
        self.assertEqual(self.poll(tracker, {stay: "Upstairs"}, 90_000 + STABLE_SECONDS), ([], []))

    def test_a_source_that_says_nothing_or_restarts_does_not_end_a_burst(self):
        tracker, clients, burst = self.started()
        # An unavailable tracker gives no value and no answer: nothing says the clients left.
        for now in (1_000, 1_000 + 2 * STABLE_SECONDS):
            self.poll(tracker, dict.fromkeys(clients), now)
            self.assertEqual(tracker.progress(now), [])
        self.assertEqual(burst.remaining, len(clients))
        # A router that restarts reports every client away for a moment, then as before.
        self.poll(tracker, dict.fromkeys(clients), 5_000, answered=True)
        self.assertEqual(tracker.progress(5_000), [])
        self.assertEqual((burst.remaining, burst.empty_since), (0, 5_000))
        self.poll(tracker, dict.fromkeys(clients, "Router"), 5_060, answered=True)
        self.assertEqual(tracker.progress(5_060), [])
        self.assertEqual((burst.remaining, burst.empty_since), (len(clients), None))

    def test_a_removed_client_does_not_hold_the_end_and_ended_bursts_expire(self):
        tracker, clients, burst = self.started()
        tracker.forget(set())
        self.assertEqual(tracker.progress(1_000), [])
        self.assertEqual(tracker.progress(1_000 + STABLE_SECONDS), [burst])
        self.assertEqual((burst.total, burst.nodes, burst.ended), (len(clients), (), 1_000))
        self.assertEqual([item["id"] for item in tracker.journal()], [burst.burst_id])
        tracker.progress(1_000 + ENDED_SECONDS)
        self.assertEqual(tracker.journal(), [])

    def test_a_burst_spread_over_several_refreshes_is_still_one_event(self):
        # The router's report reaches the clients one refresh after the other, five seconds apart.
        tracker, clients = self.on_upstairs(6)
        starts = {client: 100 + 5 * index for index, client in enumerate(clients)}
        told: list[object] = []
        for now in range(100, 100 + STABLE_SECONDS + 60, 5):
            bursts, single = self.poll(tracker, {client: "Router" if now >= starts[client] else "Upstairs" for client in clients}, now)
            told += bursts + single
        self.assertEqual([(type(item), item.total, item.nodes) for item in told], [(Burst, 6, tuple(clients))])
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

    def test_the_thresholds_in_force_decide_what_holds_and_what_is_a_burst(self):
        # Two clients are enough, a change holds after one minute, and one line a day is told.
        limits = {**DEFAULTS, BURST_MIN_CLIENTS: 2, ATTACHMENT_STABLE_MINUTES: 1, ATTACHMENT_DAILY_LINES: 1, BURST_WINDOW_MINUTES: 1}
        tracker, clients = self.on_upstairs(2, limits)
        self.poll(tracker, dict.fromkeys(clients, "Router"), 100)
        self.assertEqual(self.poll(tracker, dict.fromkeys(clients, "Router"), 159), ([], []))
        bursts, single = self.poll(tracker, dict.fromkeys(clients, "Router"), 160)
        self.assertEqual((len(bursts), single), (1, []))
        self.assertEqual((tracker.tell("phone", 0), tracker.tell("phone", 1)), (True, False))
        # A threshold changed while a change waits applies at the next reading, and tells nothing by itself.
        tracker, clients = self.on_upstairs(1)
        self.poll(tracker, {clients[0]: "Router"}, 100)
        tracker.limits = limits
        self.assertEqual(self.poll(tracker, {clients[0]: "Router"}, 160)[1],
                         [Change(clients[0], "access_point", "Upstairs", "Router", 100, "router")])

    def test_held_values_survive_a_restart_and_damage_is_set_aside(self):
        tracker = AttachmentTracker()
        tracker.observe("phone", "access_point", "Upstairs", 0)
        tracker.observe("phone", "band", 5, 0)
        stored = tracker.export()
        self.assertEqual(stored, {"held": {"phone": {"access_point": "Upstairs", "band": 5}}, "returning": {}, "bursts": []})
        restarted = AttachmentTracker()
        self.assertEqual(restarted.restore({"held": {**stored["held"], "gone": {"band": 5}, "bad": "x"}}, {"phone": "phone"}), 1)
        self.assertEqual(restarted.restore({"held": {"phone": {"colour": "blue", "band": True}}}, {"phone": "phone"}), 2)
        self.assertEqual((restarted.restore(None, {}), restarted.restore([], {}), restarted.restore({"held": []}, {})), (0, 1, 1))
        # A replaced value needs the value that replaced it, and a text or a finite number.
        self.assertEqual(AttachmentTracker().restore({"returning": {"phone": {"band": [5, "burst"]}}}, {"phone": "phone"}), 1)
        self.assertEqual(restarted.restore({"returning": {"phone": {"band": [5], "access_point": ["Attic", ["soon"]]}}}, {"phone": "phone"}), 2)
        self.assertEqual(restarted.returning, {})
        # Damaged bursts are set aside one by one.
        self.assertEqual(restarted.restore({"bursts": "x"}, {}), 1)
        self.assertEqual(restarted.restore({"bursts": [1, {"id": "a"}, {"id": "b", "source": "r", "field": "colour"}]}, {}), 3)
        self.assertEqual((restarted.bursts, restarted.ended), ({}, []))
        # Back on its old access point after the restart: not a change, not a new starting point.
        self.assertIsNone(restarted.observe("phone", "access_point", "Upstairs", 10))
        restarted.observe("phone", "access_point", "Attic", 20)
        self.assertEqual(restarted.observe("phone", "access_point", "Attic", 20 + STABLE_SECONDS),
                         Change("phone", "access_point", "Upstairs", "Attic", 20, None))

    def test_a_restart_while_a_burst_lasts_keeps_it_in_progress(self):
        tracker, clients, burst = self.started()
        self.poll(tracker, {clients[0]: "Upstairs"}, 500)
        self.poll(tracker, {clients[0]: "Upstairs"}, 500 + STABLE_SECONDS)
        restarted = AttachmentTracker()
        self.assertEqual(restarted.restore(tracker.export(), {client: client for client in clients}), 0)
        again = restarted.bursts[burst.burst_id]
        self.assertEqual((again.total, again.remaining, again.count("returned"), again.started), (len(clients), len(clients) - 1, 1, 100))
        # The router still names itself after the restart, then names the real access point again.
        for now, value in ((3_000, "Router"), (3_000 + STABLE_SECONDS, "Router"), (6_000, "Upstairs"), (6_000 + STABLE_SECONDS, "Upstairs")):
            self.assertEqual(self.poll(restarted, dict.fromkeys(clients[1:], value), now), ([], []))
            self.assertEqual(restarted.progress(now), [])
        self.assertEqual(restarted.progress(6_000 + 2 * STABLE_SECONDS), [again])
        self.assertEqual((again.ended, again.count("returned")), (6_000 + STABLE_SECONDS, len(clients)))
        # A return told before bursts were kept has no burst to count in: it stays silent.
        legacy = AttachmentTracker()
        self.assertEqual(legacy.restore({"held": {"phone": {"access_point": "Router"}},
                                         "returning": {"phone": {"access_point": ["Upstairs", 1_000.0]}}}, {"phone": "phone"}), 0)
        legacy.observe("phone", "access_point", "Upstairs", 10)
        self.assertIsNone(legacy.observe("phone", "access_point", "Upstairs", 10 + STABLE_SECONDS))


if __name__ == "__main__":
    unittest.main()
