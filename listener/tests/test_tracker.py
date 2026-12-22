"""Clients and radios: what Home Assistant hears, and when."""

from __future__ import annotations

import unittest

from hnc_listener.frames import ClientFrame, RadioBeacon
from hnc_listener.tracker import Action, Change, Kind, Tracker
from synthetic import AP_5, AP_24, CLIENT, CLIENT_2, OTHER_AP, SSID

DECLARED = frozenset({AP_5, AP_24})


def tracker() -> Tracker:
    found = Tracker(away_after=300, forget_after=7 * 86_400)
    found.set_declared(DECLARED)
    return found


def frame(bssid: str = AP_5, frequency: int = 5240, rssi: int | None = -50, client: str = CLIENT) -> ClientFrame:
    return ClientFrame(client, bssid, frequency, rssi)


def beacon(bssid: str = AP_5, ssid: str | None = SSID, frequency: int = 5240) -> RadioBeacon:
    return RadioBeacon(bssid, frequency, ssid, 48, 80, "wifi6")


class Clients(unittest.TestCase):
    def test_first_frame_announces_the_client_at_home(self) -> None:
        t = tracker()
        self.assertEqual(t.client_frame(frame(), 1000), [Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE)])
        self.assertTrue(t.clients[CLIENT].home)

    def test_undeclared_bssid_is_ignored(self) -> None:
        t = tracker()
        self.assertEqual(t.client_frame(frame(OTHER_AP), 1000), [])
        self.assertEqual(t.clients, {})

    def test_a_client_that_stays_publishes_nothing(self) -> None:
        t = tracker()
        t.client_frame(frame(), 1000)
        for moment in (1299, 1300, 1900, 90_000):
            self.assertEqual(t.client_frame(frame(rssi=-61), moment), [], "no publication on a schedule")
            self.assertEqual(t.tick(moment), [])
        self.assertEqual(t.clients[CLIENT].rssi, -61)
        self.assertEqual(t.clients[CLIENT].last_seen, 90_000)

    def test_another_radio_is_told_at_once(self) -> None:
        t = tracker()
        t.client_frame(frame(), 1000)
        self.assertEqual(t.client_frame(frame(AP_24, 2412), 1005), [Change(Kind.CLIENT, CLIENT, Action.ATTRIBUTES)])

    def test_away_then_back(self) -> None:
        t = tracker()
        t.client_frame(frame(), 1000)
        self.assertEqual(t.tick(1299), [])
        moved = [Change(Kind.CLIENT, CLIENT, Action.STATE), Change(Kind.CLIENT, CLIENT, Action.ATTRIBUTES)]
        self.assertEqual(t.tick(1300), moved, "the state, then the attributes with the time it was last heard")
        self.assertFalse(t.clients[CLIENT].home)
        self.assertEqual(t.tick(1400), [])
        self.assertEqual(t.client_frame(frame(), 1500), moved, "back: the state, then the time of this frame")
        self.assertTrue(t.clients[CLIENT].home)
        self.assertEqual(t.client_frame(frame(), 1501), [])

    def test_leaving_publishes_the_time_it_was_last_heard(self) -> None:
        t = tracker()
        t.client_frame(frame(), 1000)
        t.client_frame(frame(), 1250)
        self.assertEqual(t.tick(1549), [])
        self.assertEqual(len(t.tick(1550)), 2)
        self.assertEqual(t.clients[CLIENT].last_seen, 1250)

    def test_forgotten_after_its_delay(self) -> None:
        t = tracker()
        t.client_frame(frame(), 1000)
        t.tick(1300)
        self.assertEqual(t.tick(1000 + 7 * 86_400), [Change(Kind.CLIENT, CLIENT, Action.REMOVE)])
        self.assertNotIn(CLIENT, t.clients)

    def test_network_name_learnt_later_reaches_the_clients(self) -> None:
        t = tracker()
        t.client_frame(frame(), 1000)
        t.client_frame(frame(client=CLIENT_2), 1000)
        changes = t.beacon(beacon(), 1010)
        self.assertEqual(changes[0], Change(Kind.RADIO, AP_5, Action.ANNOUNCE))
        self.assertCountEqual(
            changes[1:], [Change(Kind.CLIENT, CLIENT, Action.ATTRIBUTES), Change(Kind.CLIENT, CLIENT_2, Action.ATTRIBUTES)]
        )


class Radios(unittest.TestCase):
    def test_announced_once_then_changes_only(self) -> None:
        t = tracker()
        self.assertEqual(t.beacon(beacon(), 1000), [Change(Kind.RADIO, AP_5, Action.ANNOUNCE)])
        self.assertEqual(t.beacon(beacon(), 1001), [])
        self.assertEqual(t.radios[AP_5].last_beacon, 1001)
        changed = RadioBeacon(AP_5, 5240, SSID, 48, 160, "wifi6")
        self.assertEqual(t.beacon(changed, 1002), [Change(Kind.RADIO, AP_5, Action.STATE)])

    def test_hidden_name_keeps_the_name_heard(self) -> None:
        t = tracker()
        t.beacon(beacon(), 1000)
        self.assertEqual(t.beacon(beacon(ssid=None), 1001), [])
        self.assertEqual(t.radios[AP_5].ssid, SSID)

    def test_radio_no_longer_declared_is_removed(self) -> None:
        t = tracker()
        t.beacon(beacon(), 1000)
        self.assertEqual(t.set_declared(frozenset({AP_24})), [Change(Kind.RADIO, AP_5, Action.REMOVE)])
        self.assertEqual(t.beacon(beacon(), 1001), [])


class Restore(unittest.TestCase):
    def test_client_comes_back_with_its_state(self) -> None:
        t = tracker()
        t.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 900, "listener_rssi": -70}, 1000)
        t.restore_client(CLIENT_2, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 100}, 1000)
        self.assertTrue(t.clients[CLIENT].home)
        self.assertEqual(t.clients[CLIENT].rssi, -70)
        self.assertFalse(t.clients[CLIENT_2].home)
        self.assertEqual(t.tick(1200)[0], Change(Kind.CLIENT, CLIENT, Action.STATE))

    def test_client_left_present_stays_present_as_from_the_restart(self) -> None:
        t = tracker()
        # It never moved: its attributes date from the day it joined.
        t.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 100}, 900_000, home=True)
        self.assertTrue(t.clients[CLIENT].home)
        self.assertEqual(t.tick(900_299), [], "it has the away delay to be heard again, and is not forgotten")
        self.assertEqual(t.tick(900_300)[0], Change(Kind.CLIENT, CLIENT, Action.STATE))
        self.assertFalse(t.clients[CLIENT].home)

    def test_client_left_away_keeps_the_time_it_was_last_heard(self) -> None:
        t = tracker()
        t.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 950}, 1000, home=False)
        self.assertFalse(t.clients[CLIENT].home, "a recent time does not bring back a client the listener left away")
        self.assertEqual(t.clients[CLIENT].last_seen, 950)
        self.assertEqual(t.tick(950 + 7 * 86_400), [Change(Kind.CLIENT, CLIENT, Action.REMOVE)])

    def test_unreadable_attributes_are_set_aside(self) -> None:
        t = tracker()
        for attributes in ({}, {"bssid": AP_5, "frequency": "5240", "last_seen_ts": 1}, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 5000}):
            t.restore_client(CLIENT, attributes, 1000)
        self.assertEqual(t.clients, {})

    def test_radio_comes_back_announced(self) -> None:
        t = tracker()
        t.restore_radio(AP_5, {"frequency": 5240, "ssid": SSID, "channel_width": 80, "standard": "wifi6", "last_beacon_ts": 900})
        t.restore_radio(AP_24, {"frequency": 5910})
        t.restore_radio(OTHER_AP, {"frequency": 6135, "channel_width": 320, "standard": "wifi7"})
        self.assertTrue(t.radios[AP_5].announced)
        self.assertEqual(t.radios[AP_5].channel, 48)
        self.assertNotIn(AP_24, t.radios, "a frequency outside the three bands is no radio")
        self.assertEqual((t.radios[OTHER_AP].channel, t.radios[OTHER_AP].channel_width), (37, 320), "a 6 GHz radio comes back too")
        self.assertEqual(t.beacon(beacon(), 1000), [])


if __name__ == "__main__":
    unittest.main()
