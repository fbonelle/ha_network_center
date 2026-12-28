"""Clients and radios: what Home Assistant hears, and when."""

from __future__ import annotations

import json
import unittest

from hnc_agent.wifi.contract import client_attributes, radio_attributes, radio_measures
from hnc_agent.wifi.frames import ClientFrame, RadioBeacon
from hnc_agent.wifi.tracker import LOAD_EVERY, LOAD_STEP, MET_LIMIT, MET_WITHIN, NEVER, RADIO_SILENT, SIGNAL_STEP, Action, Change, Kind, Tracker
from synthetic import AP_5, AP_24, CLIENT, CLIENT_2, OTHER_AP, SSID, heard_once

DECLARED = frozenset({AP_5, AP_24})


def tracker() -> Tracker:
    found = Tracker(away_after=300, forget_after=7 * 86_400)
    found.set_declared(DECLARED)
    return heard_once(found, CLIENT, CLIENT_2, at=0)


def frame(bssid: str = AP_5, frequency: int = 5240, rssi: int | None = -50, client: str = CLIENT,
          standard: str | None = None, bands: tuple[str, ...] = ()) -> ClientFrame:
    return ClientFrame(client, bssid, frequency, rssi, standard, bands)


def beacon(bssid: str = AP_5, ssid: str | None = SSID, frequency: int = 5240, *, security: str | None = "wpa2",
           roaming: tuple[str, ...] = (), load: tuple[int, int] | None = None, rssi: int | None = None) -> RadioBeacon:
    stations, utilization = load if load is not None else (None, None)
    return RadioBeacon(bssid, frequency, ssid, 48, 80, "wifi6", security, roaming, stations, utilization, rssi)


class Clients(unittest.TestCase):
    def test_first_frame_announces_the_client_at_home(self) -> None:
        t = tracker()
        self.assertEqual(t.client_frame(frame(), 1000), [Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE)])
        self.assertTrue(t.clients[CLIENT].home)

    def test_an_address_heard_once_is_nobody(self) -> None:
        """A frame received damaged names an address close to a client's: three such addresses waited to be sorted."""
        t = Tracker(away_after=300, forget_after=7 * 86_400)
        t.set_declared(DECLARED)
        damaged = CLIENT[:-2] + "be"
        self.assertEqual([t.client_frame(frame(rssi=-83, client=damaged), 1000), t.client_frame(frame(), 1000)], [[], []])
        self.assertEqual((t.clients, t.tick(1000 + 8 * 86_400)), ({}, []), "nothing was told, nothing is to take back")
        self.assertEqual(t.client_frame(frame(), 1001), [Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE)])
        # Heard again too late, it is a first hearing again; just in time, it is a client.
        self.assertEqual(t.client_frame(frame(client=damaged), 1000 + MET_WITHIN), [])
        self.assertEqual(t.client_frame(frame(client=damaged), 1000 + 2 * MET_WITHIN - 1), [Change(Kind.CLIENT, damaged, Action.ANNOUNCE)])
        self.assertEqual(t.refused, 0, "nobody was refused")

    def test_the_addresses_heard_once_are_bounded(self) -> None:
        t = Tracker(away_after=300, forget_after=7 * 86_400)
        t.set_declared(DECLARED)
        for n in range(MET_LIMIT + 1):
            t.client_frame(frame(client=f"02:00:5e:20:{n >> 8:02x}:{n & 255:02x}"), 1000 + n)
        self.assertEqual(len(t._met), MET_LIMIT)
        self.assertEqual(t.client_frame(frame(client="02:00:5e:20:00:00"), 1300), [], "the one heard the longest ago left first")
        self.assertEqual(len(t.client_frame(frame(client="02:00:5e:20:01:00"), 1300)), 1)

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

    def test_a_forgotten_client_is_met_again_as_one_never_heard(self) -> None:
        t = tracker()
        t.client_frame(frame(standard="wifi6", bands=("5",)), 1000)
        t._link("02:00:5e:10:00:0a", CLIENT)
        t._link("02:00:5e:10:00:0b", CLIENT_2)
        t.forget(CLIENT)
        t.forget(OTHER_AP)
        self.assertEqual((t.clients, t._links), ({}, {"02:00:5e:10:00:0b": CLIENT_2}), "another client is untouched")
        self.assertEqual(t.client_frame(frame(), 1004), [])
        self.assertEqual(t.client_frame(frame(), 1005), [Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE)])
        self.assertIsNone(t.clients[CLIENT].standard, "nothing of what it said before is taken back")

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


class Announcements(unittest.TestCase):
    """The protection, the aids to roaming and the load a radio announces."""

    def test_another_protection_or_aid_is_published(self) -> None:
        t = tracker()
        t.beacon(beacon(), 1000)
        self.assertEqual(t.beacon(beacon(), 1001), [])
        self.assertEqual(t.beacon(beacon(security="wpa2_wpa3"), 1002), [Change(Kind.RADIO, AP_5, Action.STATE)])
        self.assertEqual(t.beacon(beacon(security=None), 1003), [], "a protection that cannot be read keeps the one read before")
        self.assertEqual(t.radios[AP_5].security, "wpa2_wpa3")
        self.assertEqual(t.beacon(beacon(security="wpa2_wpa3", roaming=("k", "v")), 1004), [Change(Kind.RADIO, AP_5, Action.STATE)])
        self.assertEqual(t.radios[AP_5].roaming, ("k", "v"))

    def test_a_load_is_announced_once_then_told_when_it_moves(self) -> None:
        t = tracker()
        first = t.beacon(beacon(load=(6, 40)), 1000)
        self.assertEqual(first, [Change(Kind.RADIO, AP_5, Action.ANNOUNCE), Change(Kind.RADIO, AP_5, Action.MEASURES_ANNOUNCE)])
        self.assertEqual(t.radios[AP_5].load, (6, 40))
        self.assertEqual(t.beacon(beacon(load=(6, 40 + LOAD_STEP - 1)), 1000 + LOAD_EVERY), [], "it has not moved enough")
        self.assertEqual(t.beacon(beacon(load=(7, 40)), 1000 + LOAD_EVERY - 1), [], "not again within the minute")
        self.assertEqual(t.beacon(beacon(load=(7, 40)), 1000 + LOAD_EVERY), [Change(Kind.RADIO, AP_5, Action.MEASURES)])
        self.assertEqual(t.radios[AP_5].load, (7, 40))
        self.assertEqual(t.beacon(beacon(load=(7, 40 + LOAD_STEP)), 1000 + 2 * LOAD_EVERY), [Change(Kind.RADIO, AP_5, Action.MEASURES)])

    def test_a_radio_that_announces_no_load_has_no_measure(self) -> None:
        t = tracker()
        self.assertEqual(t.beacon(beacon(), 1000), [Change(Kind.RADIO, AP_5, Action.ANNOUNCE)])
        self.assertFalse(t.radios[AP_5].load_announced)
        self.assertEqual(t.tick(1000 + 2 * RADIO_SILENT), [])

    def test_a_load_no_longer_heard_reads_unknown_then_comes_back_at_once(self) -> None:
        t = tracker()
        t.beacon(beacon(load=(6, 40)), 1000)
        self.assertEqual(t.tick(1000 + RADIO_SILENT - 1), [])
        # The radio still sends beacons, without its load.
        self.assertEqual(t.beacon(beacon(), 1000 + RADIO_SILENT - 1), [])
        self.assertEqual(t.tick(1000 + RADIO_SILENT), [Change(Kind.RADIO, AP_5, Action.MEASURES)])
        self.assertIsNone(t.radios[AP_5].load)
        self.assertEqual(t.tick(1000 + RADIO_SILENT + 5), [], "told once")
        self.assertEqual(t.beacon(beacon(load=(6, 40)), 1000 + RADIO_SILENT + 6), [Change(Kind.RADIO, AP_5, Action.MEASURES)])
        self.assertEqual(t.radios[AP_5].load, (6, 40))


class Capabilities(unittest.TestCase):
    """What a client said it can do when it asked to join."""

    def test_what_a_client_says_is_kept_with_the_time_it_was_learnt(self) -> None:
        t = tracker()
        self.assertEqual(t.client_frame(frame(standard="wifi5", bands=("2.4", "5")), 1000), [Change(Kind.CLIENT, CLIENT, Action.ANNOUNCE)])
        client = t.clients[CLIENT]
        self.assertEqual((client.standard, client.bands, client.capabilities_at), ("wifi5", ("2.4", "5"), 1000))
        self.assertEqual(t.client_frame(frame(standard="wifi5", bands=("2.4", "5")), 2000), [], "joining again saying the same publishes nothing")
        self.assertEqual(client.capabilities_at, 1000)
        self.assertEqual(t.client_frame(frame(), 2100), [], "a frame that says nothing forgets nothing")
        self.assertEqual((client.standard, client.bands), ("wifi5", ("2.4", "5")))

    def test_a_client_heard_before_its_request_publishes_what_it_then_says(self) -> None:
        t = tracker()
        t.client_frame(frame(), 1000)
        self.assertIsNone(t.clients[CLIENT].capabilities_at)
        self.assertEqual(t.client_frame(frame(standard="wifi4"), 1100), [Change(Kind.CLIENT, CLIENT, Action.ATTRIBUTES)])
        self.assertEqual(t.clients[CLIENT].capabilities_at, 1100)

    def test_the_best_of_what_it_said_on_each_band_is_kept(self) -> None:
        t = tracker()
        t.set_declared(frozenset({AP_5, AP_24}))
        # On 2.4 GHz a client announces no Wi-Fi 5: what it says there is a lower bound.
        t.client_frame(frame(AP_24, 2412, standard="wifi4", bands=("2.4",)), 1000)
        moved = t.client_frame(frame(AP_5, 5240, standard="wifi5", bands=("5",)), 2000)
        self.assertEqual(moved, [Change(Kind.CLIENT, CLIENT, Action.ATTRIBUTES)], "one publication for the move and for what it learnt")
        back = t.client_frame(frame(AP_24, 2412, standard="wifi4", bands=("2.4",)), 3000)
        self.assertEqual(back, [Change(Kind.CLIENT, CLIENT, Action.ATTRIBUTES)], "it moved; nothing new was learnt")
        client = t.clients[CLIENT]
        self.assertEqual((client.standard, client.bands, client.capabilities_at), ("wifi5", ("2.4", "5"), 2000))

    def test_what_it_said_comes_back_after_a_restart(self) -> None:
        t = tracker()
        t.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 900,
                                  "capabilities": {"standard": "wifi6", "bands": ["5", "2.4", "60"], "heard_ts": 800}}, 1000)
        client = t.clients[CLIENT]
        self.assertEqual((client.standard, client.bands, client.capabilities_at), ("wifi6", ("2.4", "5"), 800))
        self.assertEqual(t.client_frame(frame(standard="wifi6", bands=("5",)), 1001), [], "nothing new")
        for damaged in ({"standard": "wifi9", "bands": "5", "heard_ts": 800}, {"standard": "wifi6", "bands": [], "heard_ts": "never"}, "text"):
            t.clients.pop(CLIENT_2, None)
            t.restore_client(CLIENT_2, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 900, "capabilities": damaged}, 1000)
            self.assertIsNone(t.clients[CLIENT_2].capabilities_at, "what cannot be read back is not dated")


class Reception(unittest.TestCase):
    """The signal the listener receives each radio with."""

    def test_the_signal_is_announced_once_then_told_when_it_moves(self) -> None:
        t = tracker()
        first = t.beacon(beacon(rssi=-60), 1000)
        self.assertEqual(first, [Change(Kind.RADIO, AP_5, Action.ANNOUNCE), Change(Kind.RADIO, AP_5, Action.MEASURES_ANNOUNCE)])
        self.assertEqual(t.radios[AP_5].signal, -60)
        # One odd frame does not move the smoothed value by the step.
        self.assertEqual(t.beacon(beacon(rssi=-60 - 2 * SIGNAL_STEP), 1000 + LOAD_EVERY), [])
        for moment in range(1, 30):
            changes = t.beacon(beacon(rssi=-75), 1000 + LOAD_EVERY + moment)
            if changes:
                break
        self.assertEqual(changes, [Change(Kind.RADIO, AP_5, Action.MEASURES)])
        self.assertLessEqual(t.radios[AP_5].signal or 0, -60 - SIGNAL_STEP)
        told = t.radios[AP_5].signal
        self.assertEqual(t.beacon(beacon(rssi=-90), 1000 + LOAD_EVERY + 40), [], "not again within the minute")
        self.assertEqual(t.radios[AP_5].signal, told)

    def test_a_card_that_reports_no_signal_has_no_sensor(self) -> None:
        t = tracker()
        self.assertEqual(t.beacon(beacon(), 1000), [Change(Kind.RADIO, AP_5, Action.ANNOUNCE)])
        self.assertFalse(t.radios[AP_5].signal_announced)

    def test_load_and_signal_share_one_message(self) -> None:
        t = tracker()
        first = t.beacon(beacon(load=(6, 40), rssi=-60), 1000)
        self.assertEqual(first.count(Change(Kind.RADIO, AP_5, Action.MEASURES_ANNOUNCE)), 1, "one discovery for both")
        for moment in range(1, 30):
            changes = t.beacon(beacon(load=(9, 80), rssi=-80), 1000 + LOAD_EVERY + moment)
            self.assertLessEqual(len(changes), 1, "one message carries every measure")
        self.assertEqual((t.radios[AP_5].load, t.radios[AP_5].signal is not None), ((9, 80), True))

    def test_a_radio_no_longer_heard_reads_unknown_and_starts_again_from_its_next_beacon(self) -> None:
        t = tracker()
        t.beacon(beacon(load=(6, 40), rssi=-60), 1000)
        self.assertEqual(t.tick(1000 + RADIO_SILENT - 1), [])
        self.assertEqual(t.tick(1000 + RADIO_SILENT), [Change(Kind.RADIO, AP_5, Action.MEASURES)], "one message for both measures")
        self.assertEqual((t.radios[AP_5].load, t.radios[AP_5].signal), (None, None))
        self.assertEqual(t.tick(1000 + RADIO_SILENT + 5), [])
        self.assertEqual(t.beacon(beacon(load=(6, 40), rssi=-82), 2000), [Change(Kind.RADIO, AP_5, Action.MEASURES)])
        self.assertEqual(t.radios[AP_5].signal, -82, "not smoothed with what it was received with before")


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

    def test_a_time_that_cannot_be_one_restores_nothing_that_would_fail_later(self) -> None:
        # What the broker retains comes back at every start: a value no message can be built
        # from would end the service again at each restart.
        wrong: tuple[object, ...] = (float("nan"), float("inf"), 1e20, 10**400, -5, 0, True, "900", None, 5000)
        for value in wrong:
            with self.subTest(value=value):
                t = tracker()
                t.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": value}, 1000)
                self.assertEqual(t.clients, {}, "a client without a readable time is heard again or not at all")
                t.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 900,
                                          "capabilities": {"standard": "wifi4", "bands": ["2.4"], "heard_ts": value}}, 1000)
                client = t.clients[CLIENT]
                self.assertIsNone(client.capabilities_at, "what it said cannot be dated, so it is not told")
                self.assertIsNone(json.loads(client_attributes(client, None))["capabilities"])
                t.restore_radio(AP_5, {"frequency": 5240, "ssid": SSID, "last_beacon_ts": value}, 1000)
                self.assertEqual(t.radios[AP_5].last_beacon, NEVER, "a radio not heard yet, as far as this session knows")
                # Every message the next session publishes for them is built without failing.
                json.loads(client_attributes(client, t.radios[AP_5]))
                json.loads(radio_attributes(t.radios[AP_5]))
        t = tracker()
        t.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 900,
                                  "capabilities": {"standard": "wifi6", "bands": ["5"], "heard_ts": 400}}, 1000)
        t.restore_radio(AP_5, {"frequency": 5240, "last_beacon_ts": 950.4}, 1000)
        self.assertEqual((t.clients[CLIENT].capabilities_at, t.radios[AP_5].last_beacon), (400.0, 950.4), "a readable time is kept")

    def test_a_value_outside_the_bounds_of_the_contract_restores_nothing(self) -> None:
        # A whole number no conversion can take, a boolean, a text: each is set aside alone.
        huge = 10**400
        t = tracker()
        t.restore_radio(AP_5, {"frequency": 5240, "ssid": "x" * 33, "channel_width": huge, "standard": "wifi9", "last_beacon_ts": 900}, 1000)
        radio = t.radios[AP_5]
        self.assertEqual((radio.ssid, radio.channel_width, radio.standard), (None, None, None))
        for width in (17, True, 80.0, "80"):
            t.radios.clear()
            t.restore_radio(AP_5, {"frequency": 5240, "channel_width": width}, 1000)
            self.assertIsNone(t.radios[AP_5].channel_width, width)
        for frequency in (huge, True, 1234, 5240.0):
            t.radios.clear()
            t.restore_radio(AP_5, {"frequency": frequency}, 1000)
            self.assertEqual(t.radios, {}, frequency)
        t.restore_radio(AP_5, {"frequency": 5240, "last_beacon_ts": 900}, 1000)
        for signal in (-huge, huge, 5, -200, True, "-60", -60.0):
            t.restore_measures(AP_5, {"signal": signal})
            self.assertIsNone(t.radios[AP_5].signal, signal)
        self.assertTrue(t.radios[AP_5].signal_announced, "its sensor was announced, whatever its value")
        for told in ({"stations": 70_000, "utilization": 40}, {"stations": -1, "utilization": 40}, {"stations": 6, "utilization": 101},
                     {"stations": huge, "utilization": huge}, {"stations": 6, "utilization": True}):
            t.restore_measures(AP_5, told)
            self.assertIsNone(t.radios[AP_5].load, told)
        t.restore_measures(AP_5, {"stations": 6, "utilization": 40, "signal": -58})
        self.assertEqual((t.radios[AP_5].load, t.radios[AP_5].signal), ((6, 40), -58), "what the contract allows is taken back")
        json.loads(radio_measures(t.radios[AP_5]))
        for attributes in ({"bssid": "not an address", "frequency": 5240, "last_seen_ts": 900},
                           {"bssid": AP_5, "frequency": huge, "last_seen_ts": 900}, {"bssid": AP_5, "frequency": True, "last_seen_ts": 900},
                           {"bssid": AP_5, "frequency": 1234, "last_seen_ts": 900}):
            t.restore_client(CLIENT, attributes, 1000)
            self.assertEqual(t.clients, {}, attributes)
        for rssi in (huge, 7, True, "-55"):
            t.clients.clear()
            t.restore_client(CLIENT, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 900, "listener_rssi": rssi}, 1000)
            self.assertIsNone(t.clients[CLIENT].rssi, rssi)
            json.loads(client_attributes(t.clients[CLIENT], t.radios[AP_5]))

    def test_unreadable_attributes_are_set_aside(self) -> None:
        t = tracker()
        for attributes in ({}, {"bssid": AP_5, "frequency": "5240", "last_seen_ts": 1}, {"bssid": AP_5, "frequency": 5240, "last_seen_ts": 5000}):
            t.restore_client(CLIENT, attributes, 1000)
        self.assertEqual(t.clients, {})

    def test_radio_comes_back_announced(self) -> None:
        t = tracker()
        t.restore_radio(AP_5, {"frequency": 5240, "ssid": SSID, "channel_width": 80, "standard": "wifi6", "last_beacon_ts": 900,
                               "security": "wpa2", "roaming": []}, 1000)
        t.restore_radio(AP_24, {"frequency": 5910}, 1000)
        t.restore_radio(OTHER_AP, {"frequency": 6135, "channel_width": 320, "standard": "wifi7"}, 1000)
        self.assertTrue(t.radios[AP_5].announced)
        self.assertEqual(t.radios[AP_5].channel, 48)
        self.assertNotIn(AP_24, t.radios, "a frequency outside the three bands is no radio")
        self.assertEqual((t.radios[OTHER_AP].channel, t.radios[OTHER_AP].channel_width), (37, 320), "a 6 GHz radio comes back too")
        self.assertEqual(t.beacon(beacon(), 1000), [])

    def test_a_radio_restored_without_its_aids_tells_them_at_its_first_beacon(self) -> None:
        t = tracker()
        t.restore_radio(AP_5, {"frequency": 5240, "ssid": SSID, "channel_width": 80, "standard": "wifi6", "security": "wpa9",
                               "roaming": ["v", "x", "k"]}, 1000)
        self.assertIsNone(t.radios[AP_5].security, "a protection the contract does not name")
        self.assertEqual(t.radios[AP_5].roaming, ("k", "v"), "the aids the contract names, in its order")
        t.restore_radio(AP_24, {"frequency": 2462}, 1000)
        self.assertIsNone(t.radios[AP_24].roaming)
        self.assertEqual(t.beacon(beacon(AP_24, frequency=2462), 1000)[0], Change(Kind.RADIO, AP_24, Action.STATE))

    def test_the_load_told_before_a_restart_reads_unknown_once_stale(self) -> None:
        t = tracker()
        t.restore_radio(AP_5, {"frequency": 5240, "last_beacon_ts": 900, "security": "wpa2", "roaming": []}, 1000)
        t.restore_measures(AP_5, {"stations": 6, "utilization": 40})
        t.restore_measures(OTHER_AP, {"stations": 6, "utilization": 40})
        self.assertEqual(t.radios[AP_5].load, (6, 40))
        self.assertTrue(t.radios[AP_5].load_announced)
        self.assertEqual(t.tick(900 + RADIO_SILENT - 1), [])
        self.assertEqual(t.tick(900 + RADIO_SILENT), [Change(Kind.RADIO, AP_5, Action.MEASURES)])

    def test_the_signal_told_before_a_restart_is_taken_back_with_its_sensor(self) -> None:
        t = tracker()
        t.restore_radio(AP_5, {"frequency": 5240, "ssid": SSID, "channel_width": 80, "standard": "wifi6", "last_beacon_ts": 900,
                               "security": "wpa2", "roaming": []}, 1000)
        t.restore_measures(AP_5, {"signal": -58})
        radio = t.radios[AP_5]
        self.assertEqual((radio.signal, radio.signal_announced, radio.load_announced), (-58, True, False))
        self.assertEqual(t.tick(900 + RADIO_SILENT), [Change(Kind.RADIO, AP_5, Action.MEASURES)])
        self.assertEqual(t.beacon(beacon(rssi=-58, load=(6, 40)), 2000), [Change(Kind.RADIO, AP_5, Action.MEASURES_ANNOUNCE)],
                         "a load it starts to announce gets its sensors")

    def test_measures_restored_as_unknown_keep_the_sensors_announced(self) -> None:
        t = tracker()
        t.restore_radio(AP_5, {"frequency": 5240, "ssid": SSID, "channel_width": 80, "standard": "wifi6", "last_beacon_ts": 900,
                               "security": "wpa2", "roaming": []}, 1000)
        for told in ({"stations": None, "utilization": None}, {"stations": True, "utilization": 40}, {"stations": "6"}):
            t.restore_measures(AP_5, told)
            self.assertIsNone(t.radios[AP_5].load)
        self.assertTrue(t.radios[AP_5].load_announced)
        self.assertEqual(t.beacon(beacon(load=(6, 40)), 1000), [Change(Kind.RADIO, AP_5, Action.MEASURES)], "no second discovery")


if __name__ == "__main__":
    unittest.main()
