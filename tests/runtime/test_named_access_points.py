"""Who is believed when a router names one access point for a client and a Wi-Fi listener hears another."""

from __future__ import annotations

from random import Random
from unittest import TestCase

from custom_components.ha_network_center.runtime.named_access_points import (
    AWAY_MARGIN_SECONDS,
    BREAK_SECONDS,
    DOUBT_SECONDS,
    PROOF_MARGIN_SECONDS,
    REPORTED_SECONDS,
    Doubt,
    HeardAt,
    Named,
    NamedAccessPoints,
    together,
)

ROUTER, HALL, CELLAR, ATTIC = "router", "hall", "cellar", "attic"
BSSIDS = {ROUTER: "02:00:00:00:00:01", HALL: "02:00:00:00:00:02", CELLAR: "02:00:00:00:00:03", ATTIC: "02:00:00:00:00:04"}
AWAY = 900.0
STEP = 5.0
# Past it, a listener has necessarily heard again a client it still says is there.
HOLD = AWAY + AWAY_MARGIN_SECONDS


class House:
    """What a router says and what a listener hears of some clients, read every five seconds."""

    def __init__(self, start=10_000.0):
        self.weighed = NamedAccessPoints()
        self.now = start
        self.said: dict[str, str] = {}
        self.heard: dict[str, tuple[str, float | None]] = {}
        self.left: dict[str, tuple[str, float]] = {}
        self.known: dict[str, tuple[str, float]] = {}
        # The tracker the router names a client with, when it is not the one of its first address.
        self.trackers: dict[str, str] = {}
        self.listening: float | None = start - 5_000
        # The clients another listener hears than the first one, and since when it listens.
        self.other: set[str] = set()
        self.other_listening: float | None = start - 5_000
        self.enough = 3
        # Each access point has one BSSID here, on which the router and the listener have agreed.
        self.weighed.agreed = {BSSIDS[place]: place for place in BSSIDS}

    def read(self):
        """One refresh: the router was read this very moment."""
        self.weighed.resume(self.now)
        named = {client: Named(place, ROUTER, self.now, self.known.get(client), self.trackers.get(client, client)) for client, place in self.said.items()}
        listeners = {name: since for name, since in (("first", self.listening), ("other", self.other_listening)) if since is not None}
        heard = {client: HeardAt(place, BSSIDS[place], frame, listeners[by], by) for client, (place, frame) in self.heard.items()
                 if (by := "other" if client in self.other else "first") in listeners}
        return self.weighed.settle(named, heard, self.left, self.now, listening=listeners.keys(),
                                   enough=self.enough, window=120.0, away=AWAY)

    def after(self, seconds):
        """The answer of the refresh that comes after so long, every one between being read."""
        end = self.now + seconds
        while self.now + STEP < end:
            self.now += STEP
            self.read()
        self.now = end
        return self.read()

    def everything_under_the_router(self, clients=5, frame=30.0):
        """The integration starts and names the router for every client; each was heard since at its real place."""
        self.read()
        self.said = dict.fromkeys(map(str, range(clients)), ROUTER)
        self.heard = {client: (HALL if int(client) % 2 else CELLAR, None) for client in self.said}
        self.read()
        self.heard = {client: (place, self.now + frame) for client, (place, _) in self.heard.items()}


class ManyClientsTests(TestCase):
    def test_the_listener_wins_within_two_minutes_when_a_router_names_one_place_for_everybody(self):
        house = House()
        house.everything_under_the_router()
        self.assertEqual(house.after(30 + DOUBT_SECONDS - STEP).doubts, (), "a contradiction has to hold")
        placed = house.after(2 * STEP)
        self.assertEqual((placed.heard, placed.doubts), (frozenset(house.said), (Doubt(ROUTER, ROUTER, 5),)))
        # A router that has just started corrects itself within minutes: nobody is asked to look before it lasts.
        self.assertEqual([doubt.lasting for doubt in house.after(REPORTED_SECONDS - 2 * STEP).doubts], [False])
        self.assertEqual([doubt.lasting for doubt in house.after(3 * STEP).doubts], [True])
        # The real place of a client moves: it follows what the listener hears.
        house.heard["0"] = (HALL, house.now)
        self.assertIn("0", house.after(STEP).heard)

    def test_a_client_no_listener_hears_stays_where_it_was_last_known(self):
        house = House()
        house.known = {"silent": (CELLAR, 9_000.0), "there": (ROUTER, 9_000.0)}
        house.everything_under_the_router()
        house.said.update(silent=ROUTER, there=ROUTER, new=ROUTER)
        placed = house.after(120)
        self.assertEqual(placed.kept, {"silent": (CELLAR, 9_000.0)}, "nothing says better of the one known there, nor of a new one")
        self.assertEqual(placed.doubts[0].clients, 6)
        # The listener hears it no more, and says when it last did: later than what was known.
        house.left = {"silent": (HALL, 9_500.0)}
        self.assertEqual(house.after(STEP).kept, {"silent": (HALL, 9_500.0)})
        house.left = {"silent": (ROUTER, 9_600.0)}
        self.assertEqual(house.after(STEP).kept, {}, "heard last where its router says")
        # One the router has named there for long, before the fault, is where it says.
        house.weighed.claims["silent"].since -= 10_000
        house.left = {}
        self.assertNotIn("silent", house.after(STEP).kept)
        # A client the listener placed keeps that place once it falls silent.
        house.heard.pop("0")
        self.assertEqual(house.after(STEP).kept["0"][0], CELLAR)

    def test_two_clients_are_not_many(self):
        house = House()
        house.everything_under_the_router(clients=2)
        self.assertEqual(house.after(600).doubts, ())

    def test_contradictions_that_began_far_apart_are_not_one_fault(self):
        house = House()
        house.read()
        for client in "abc":
            house.said[client] = ROUTER
            house.heard[client] = (HALL, house.now + 20)
            self.assertEqual(house.after(200).doubts, ())
        self.assertTrue(together([0, 60, 119], 3, 120.0))
        self.assertFalse(together([0, 60, 121], 3, 120.0))
        self.assertFalse(together([], 3, 120.0))

    def test_what_the_listener_heard_before_the_router_spoke_proves_nothing(self):
        # A mesh starts again: every client joins the router first, and the listener still tells where they were.
        house = House()
        house.read()
        house.heard = {client: (HALL, house.now - 60) for client in "abcde"}
        house.said = dict.fromkeys("abcde", ROUTER)
        placed = house.after(600)
        self.assertEqual((placed.heard, placed.doubts), (frozenset(), ()))
        # A frame within the margin of two clocks proves nothing either.
        house = House()
        house.said = dict.fromkeys("abc", ROUTER)
        house.heard = {client: (HALL, house.now + PROOF_MARGIN_SECONDS) for client in "abc"}
        self.assertEqual(house.after(300).doubts, ())
        house.heard = {client: (HALL, house.now) for client in "abc"}
        self.assertEqual(len(house.after(DOUBT_SECONDS + 2 * STEP).doubts), 1)

    def test_a_listener_that_starts_dates_its_memory_from_its_start(self):
        house = House()
        house.said = dict.fromkeys("abc", ROUTER)
        house.after(600)
        # It comes back with the clients it left, dated from its start: no frame was heard yet.
        house.listening = house.now
        house.heard = {client: (HALL, house.now) for client in "abc"}
        self.assertEqual(house.after(300).doubts, ())

    def test_a_router_that_has_not_spoken_since_the_frame_may_still_follow(self):
        weighed = NamedAccessPoints()
        weighed.agreed = {BSSIDS[HALL]: HALL}
        def read(now, said_at):
            weighed.resume(now)
            return weighed.settle({client: Named(ROUTER, ROUTER, said_at, None, client) for client in "abc"},
                                  {client: HeardAt(HALL, BSSIDS[HALL], 1_050.0, 0.0, "first") for client in "abc"} if now > 1_050 else {}, {}, now,
                                  listening={"first"}, enough=3, window=120.0, away=AWAY)
        for now in range(1_000, 1_400, 5):
            self.assertEqual(read(float(now), 1_000.0).doubts, (), "a router read every five minutes")
        for now in range(1_400, 1_500, 5):
            last = read(float(now), float(now))
        self.assertEqual(len(last.doubts), 1, "it said it again after the frame")

    def test_the_doubt_ends_once_the_integration_names_the_access_points_again(self):
        house = House()
        house.everything_under_the_router()
        self.assertEqual(len(house.after(150).doubts), 1)
        said, house.said = house.said, {}
        house.after(30)
        self.assertEqual(house.weighed.doubted.keys(), {(ROUTER, ROUTER)}, "an integration that starts has not corrected itself")
        # Still wrong: known at once, without waiting for another proof.
        house.said = said
        self.assertEqual(len(house.read().heard), 5)
        house.said = {client: place for client, (place, _) in house.heard.items()}
        placed = house.after(STEP)
        self.assertEqual((placed.heard, placed.kept, placed.doubts), (frozenset(), {}, ()))

    def test_one_late_client_does_not_hold_the_doubt(self):
        house = House()
        house.everything_under_the_router()
        house.after(150)
        house.said = {client: place for client, (place, _) in house.heard.items()}
        house.said["0"] = ROUTER
        self.assertEqual(house.after(STEP).doubts, ())

    def test_a_listener_that_restarts_corrects_no_router(self):
        house = House()
        house.everything_under_the_router()
        self.assertEqual(len(house.after(150).doubts), 1)
        # The agent is updated: for a minute nothing is heard, and each client stays where it was last heard.
        house.listening = None
        placed = house.after(60)
        self.assertEqual((placed.heard, set(placed.kept)), (frozenset(), set(house.said)))
        # It comes back with its memory, dated from its start.
        house.listening = house.now
        house.heard = {client: (place, house.now) for client, (place, _) in house.heard.items()}
        self.assertEqual(house.after(STEP).heard, frozenset(house.said))
        # The router corrected itself meanwhile.
        house.listening = None
        house.after(60)
        house.said = {client: place for client, (place, _) in house.heard.items()}
        house.listening = house.now
        placed = house.after(STEP)
        self.assertEqual((placed.heard, placed.kept, placed.doubts), (frozenset(), {}, ()))

    def test_a_listener_that_restarts_corrects_no_router_whatever_another_one_hears(self):
        """The one that hears the clients is updated while another one goes on hearing something else, or some of them."""
        for others, heard in ((set(), set()), ({"0"}, {"0"}), ({"0", "1", "2"}, {"0", "1", "2"})):
            with self.subTest(heard_by_the_other=others):
                house = House()
                house.other = others
                house.everything_under_the_router()
                self.assertEqual(len(house.after(150).doubts), 1)
                house.listening = None
                placed = house.after(AWAY)
                self.assertEqual((placed.heard, set(placed.kept)), (frozenset(heard), house.said.keys() - heard))
                self.assertEqual(placed.doubts, (Doubt(ROUTER, ROUTER, 5, True),))
                # Gone for longer than it may miss a client, it says nothing any more: what the other one hears decides.
                placed = house.after(2 * STEP)
                self.assertEqual(len(placed.doubts), int(len(heard) >= 2))
                self.assertEqual(placed.heard, frozenset(heard), "a single one by then, since it was heard for that long")
                self.assertLessEqual(len(house.weighed._deaf_since), 1)
        # One that restarts while the router corrects itself for the clients of both does not hold it.
        house = House()
        house.other = {"0", "1"}
        house.everything_under_the_router()
        house.after(150)
        house.other_listening = None
        house.said = {client: place for client, (place, _) in house.heard.items()}
        placed = house.after(STEP)
        self.assertEqual((placed.heard, placed.kept), (frozenset(), {}), "the router names each client where it is: nobody is moved")
        house.other_listening = house.now
        self.assertEqual(house.after(STEP).doubts, ())
        self.assertEqual((house.weighed._witnesses, house.weighed._deaf_since), ({}, {}))

    def test_without_a_listener_for_long_the_router_is_believed(self):
        house = House()
        house.everything_under_the_router()
        house.after(150)
        listening, house.listening = house.listening, None
        house.other_listening = None
        self.assertEqual(len(house.after(AWAY).doubts), 1)
        placed = house.after(2 * STEP)
        self.assertEqual((placed.heard, placed.kept, placed.doubts), (frozenset(), {}, ()))
        self.assertEqual(len(house.weighed.claims), 5, "what the router says is still followed")
        house.listening = listening
        self.assertEqual(len(house.after(150).doubts), 1)
        # Without a doubt, a listener that does not listen says nothing at once.
        house = House()
        house.everything_under_the_router()
        house.listening = None
        self.assertEqual(house.after(300).doubts, ())

    def test_a_pause_of_the_supervision_starts_over(self):
        house = House()
        house.everything_under_the_router()
        house.after(150)
        house.now += BREAK_SECONDS + 1
        self.assertEqual(house.read().doubts, ())
        house.now -= 3_600
        self.assertEqual(house.read().heard, frozenset(), "nor does a clock set back leave a time to come")


class AgreementTests(TestCase):
    """A BSSID declared under the wrong equipment: every client heard with it would contradict its router for good."""

    def test_a_bssid_nobody_agreed_on_contradicts_nobody(self):
        house = House()
        house.weighed.agreed = {}
        house.everything_under_the_router()
        placed = house.after(3_000)
        self.assertEqual((placed.heard, placed.kept, placed.doubts), (frozenset(), {}, ()))
        # Declared elsewhere since it was agreed on: what was agreed says nothing any more.
        house.weighed.agreed = {BSSIDS[HALL]: ATTIC, BSSIDS[CELLAR]: ATTIC}
        self.assertEqual(house.after(3_000).heard, frozenset())

    def test_a_bssid_counts_once_both_have_named_the_same_place_for_long_enough(self):
        house = House()
        house.weighed.agreed = {}
        house.said, house.heard = {"phone": HALL}, {"phone": (HALL, None)}
        # A client that comes from there leaves both of them in agreement for a moment, which proves nothing.
        house.after(HOLD - 60)
        house.said["phone"] = CELLAR
        house.after(60)
        house.said["phone"] = HALL
        house.after(HOLD - 2 * STEP)
        self.assertEqual(house.weighed.agreed, {})
        house.after(4 * STEP)
        self.assertEqual(house.weighed.agreed, {BSSIDS[HALL]: HALL})

    def test_what_a_listener_only_remembers_agrees_with_nobody(self):
        """The BSSID of the hall is declared under the router: a phone that leaves the hall for a radio no listener hears."""
        house = House()
        house.weighed.agreed = {}
        house.heard = {"phone": (ROUTER, None)}
        house.said = {"phone": HALL}
        house.after(300)
        # The router says that it moved; the listener keeps it where it was heard last, for its away delay.
        house.said["phone"] = ROUTER
        house.after(AWAY)
        del house.heard["phone"]
        house.after(3_000)
        self.assertEqual(house.weighed.agreed, {}, "no frame was heard while both named the same place")
        # Nor does a listener that starts, which takes its clients back as from its start.
        house.heard = {"phone": (ROUTER, None)}
        for _ in range(4):
            house.listening = house.now
            house.after(HOLD - STEP)
        self.assertEqual(house.weighed.agreed, {})

    def test_what_was_agreed_is_kept_and_read_back_one_by_one(self):
        weighed = NamedAccessPoints()
        weighed.agreed = {BSSIDS[HALL]: HALL, BSSIDS[CELLAR]: CELLAR}
        kept = weighed.export({BSSIDS[HALL]: HALL, BSSIDS[CELLAR]: ATTIC})
        self.assertEqual(kept, {BSSIDS[HALL]: HALL}, "what the topology no longer declares that way is dropped")
        self.assertEqual((weighed.restore(kept), weighed.agreed), (0, {BSSIDS[HALL]: HALL}))
        for damaged, refused in ((None, 0), ([], 1), ("x", 1), ({"no": HALL, 3: HALL, BSSIDS[CELLAR]: 7, BSSIDS[ATTIC]: "", BSSIDS[HALL]: HALL}, 4)):
            with self.subTest(damaged=damaged):
                self.assertEqual(weighed.restore(damaged), refused)
                self.assertEqual(weighed.agreed, {BSSIDS[HALL]: HALL} if refused == 4 else {})

    def test_a_break_forgets_what_was_followed_and_not_what_was_agreed(self):
        house = House()
        house.read()
        house.now += BREAK_SECONDS * 2
        house.read()
        self.assertEqual(len(house.weighed.agreed), 4)


class OneClientTests(TestCase):
    def test_a_client_heard_elsewhere_past_the_away_delay_is_placed_there(self):
        house = House()
        house.said, house.heard = {"phone": HALL}, {"phone": (CELLAR, None)}
        self.assertEqual(house.after(AWAY + AWAY_MARGIN_SECONDS - STEP).heard, frozenset())
        house.after(STEP)
        placed = house.after(STEP)
        self.assertEqual((placed.heard, placed.doubts), (frozenset({"phone"}), ()), "one client says nothing of its router")

    def test_the_delay_starts_again_with_what_either_of_them_says(self):
        for change in ("said", "heard", "listening"):
            with self.subTest(change=change):
                house = House()
                house.said, house.heard = {"phone": HALL}, {"phone": (CELLAR, None)}
                house.after(1_000)
                if change == "said":
                    house.said["phone"] = ROUTER
                elif change == "heard":
                    house.heard["phone"] = (ATTIC, None)
                else:
                    house.listening = house.now
                self.assertEqual(house.after(AWAY).heard, frozenset())
                self.assertEqual(house.after(AWAY_MARGIN_SECONDS + STEP).heard, frozenset({"phone"}))

    def test_the_delay_starts_again_with_another_address_of_the_equipment(self):
        """A phone read through another of its addresses, which the listener only remembers where the first one was."""
        house = House()
        house.said, house.heard = {"phone": ROUTER}, {"phone": (HALL, None)}
        house.read()
        self.assertEqual(house.after(HOLD).heard, {"phone"})
        house.trackers["phone"] = "second address"
        self.assertEqual(house.after(STEP).heard, frozenset(), "what the first one proved says nothing of the second")
        house.after(HOLD - 2 * STEP)
        self.assertEqual(house.read().heard, frozenset())
        self.assertEqual(house.after(2 * STEP).heard, {"phone"})

    def test_a_client_the_router_follows_is_left_to_its_router(self):
        house = House()
        house.said, house.heard = {"phone": HALL}, {"phone": (HALL, None)}
        self.assertEqual(house.after(3_000).heard, frozenset())
        house.said = {"phone": CELLAR}
        self.assertEqual(house.after(60).heard, frozenset(), "the router is the first to see most moves")

    def test_many_lone_contradictions_make_the_router_wrong(self):
        house = House()
        house.said = dict.fromkeys("abc", ROUTER)
        house.heard = dict.fromkeys("abc", (HALL, None))
        self.assertEqual(house.after(AWAY + AWAY_MARGIN_SECONDS + STEP).doubts, ())
        self.assertEqual(house.after(DOUBT_SECONDS + STEP).doubts, (Doubt(ROUTER, ROUTER, 3),), "without a dated frame, past the away delay")


class DeclaredTests(TestCase):
    def test_an_equipment_kept_hearing_elsewhere_than_declared_is_told(self):
        weighed = NamedAccessPoints()
        def read(now, place=CELLAR, since=0.0):
            return weighed.declared_elsewhere({"camera": HeardAt(place, BSSIDS[place], None, since, "first")} if place else {}, now, AWAY)
        self.assertEqual(read(5_000), {})
        self.assertEqual(read(5_000 + AWAY + AWAY_MARGIN_SECONDS - 1), {})
        self.assertEqual(read(5_000 + AWAY + AWAY_MARGIN_SECONDS), {"camera": CELLAR})
        self.assertEqual(read(6_100, since=6_000), {}, "its listener has just started")
        self.assertEqual(read(7_500, HALL), {}, "it moved: the delay starts again")
        self.assertEqual(read(9_000, HALL), {"camera": HALL})
        self.assertEqual(read(9_005, None), {})
        self.assertEqual(read(9_010, HALL), {}, "heard where it is declared meanwhile, or no longer heard")


class RandomTests(TestCase):
    def test_nobody_is_moved_while_router_and_listener_follow_the_same_clients(self):
        """Clients that move at random, seen by both within a minute: the router is never doubted nor overruled."""
        for seed in range(12):
            chooser, house = Random(seed), House()
            real = {str(client): chooser.choice((ROUTER, HALL, CELLAR)) for client in range(20)}
            house.said, house.heard = dict(real), {client: (place, house.now) for client, place in real.items()}
            late: list[tuple[float, str, str]] = []
            for _ in range(1_500):
                house.now += STEP
                if chooser.random() < 0.05:
                    client, place = chooser.choice(sorted(real)), chooser.choice((ROUTER, HALL, CELLAR))
                    if place != real[client]:
                        real[client] = place
                        late += [(house.now + chooser.uniform(0, 45), who, client) for who in ("router", "listener")]
                for item in [item for item in late if item[0] <= house.now]:
                    late.remove(item)
                    _, who, client = item
                    # Each of them sees where the client is by then.
                    if who == "router":
                        house.said[client] = real[client]
                    else:
                        house.heard[client] = (real[client], house.now)
                placed = house.read()
                self.assertEqual((placed.heard, dict(placed.kept), placed.doubts), (frozenset(), {}, ()), f"seed {seed}")

    def test_whatever_happens_only_a_client_its_router_names_is_moved(self):
        for seed in range(20):
            chooser, house = Random(seed), House()
            for _ in range(400):
                house.now += chooser.choice((STEP, STEP, 60, 200))
                for client in map(str, range(8)):
                    if chooser.random() < 0.2:
                        house.said[client] = chooser.choice((ROUTER, HALL))
                    if chooser.random() < 0.05:
                        house.said.pop(client, None)
                    if chooser.random() < 0.2:
                        house.heard[client] = (chooser.choice((ROUTER, HALL, CELLAR)), chooser.choice((None, house.now)))
                    if chooser.random() < 0.05:
                        house.heard.pop(client, None)
                    if chooser.random() < 0.02:
                        house.trackers[client] = chooser.choice((client, "another address"))
                house.listening = chooser.choice((None, house.listening, 9_000.0)) if chooser.random() < 0.05 else house.listening
                house.other_listening = chooser.choice((None, 9_000.0)) if chooser.random() < 0.05 else house.other_listening
                if chooser.random() < 0.1:
                    house.other ^= {str(chooser.randrange(8))}
                placed = house.read()
                self.assertFalse(placed.heard & placed.kept.keys())
                self.assertLessEqual({*placed.heard, *placed.kept}, house.said.keys())
                for client in placed.heard:
                    self.assertNotEqual(house.heard[client][0], house.said[client])
                for client, (place, _) in placed.kept.items():
                    self.assertTrue(client not in house.heard or (house.other_listening if client in house.other else house.listening) is None)
                    self.assertNotEqual(place, house.said[client])
