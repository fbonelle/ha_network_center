"""A network a radio hosts without a beacon of its own (Multiple BSSID) is heard through the beacon that hosts it."""

from __future__ import annotations

import ctypes
import ctypes.util
import json
import random
import struct
import unittest

from scapy.layers.dot11 import Dot11Elt
from scapy.packet import Packet

from hnc_listener.capture_filter import capture_filter, compile_filter
from hnc_listener.contract import radio_measures
from hnc_listener.frames import RadioBeacon, decode, decode_all
from hnc_listener.tracker import Action, Change, Kind, Tracker
from synthetic import (
    BSS_LOAD,
    CLIENT,
    HE,
    HT_40,
    SSID,
    VHT_80,
    association,
    beacon,
    data,
    load,
    management,
    rsn,
)

# One radio: the BSSID that beacons, and the networks it hosts (indicator 3: its last three bits).
TRANSMITTED = "02:00:5e:00:20:10"
HOSTED_1, HOSTED_2, HOSTED_7 = "02:00:5e:00:20:11", "02:00:5e:00:20:12", "02:00:5e:00:20:17"
ELSEWHERE = "02:00:5e:00:21:11"
OPEN, PRIVACY = 0x0001, 0x0011


def profile(index: int | None, ssid: bytes | None = b"Invites", *elements: Packet, cap: int | None = PRIVACY) -> bytes:
    """A non-transmitted BSSID profile: its capability, its name, its index, then its own elements."""
    parts: list[Packet] = []
    if cap is not None:
        parts.append(Dot11Elt(ID=83, info=struct.pack("<H", cap)))
    if ssid is not None:
        parts.append(Dot11Elt(ID=0, info=ssid))
    if index is not None:
        parts.append(Dot11Elt(ID=85, info=bytes([index, 1, 0])))
    return b"".join(bytes(part) for part in (*parts, *elements))


def hosting(indicator: int, *profiles: bytes, sub: int = 0) -> Dot11Elt:
    """A Multiple BSSID element: the Max BSSID Indicator, then one subelement per profile (or part of one)."""
    return Dot11Elt(ID=71, info=bytes([indicator]) + b"".join(bytes([sub, len(part)]) + part for part in profiles))


def not_inherited(*elements: int, extended: tuple[int, ...] = ()) -> Dot11Elt:
    return Dot11Elt(ID=255, info=bytes([56, len(elements), *elements, len(extended), *extended]))


def heard(declared: set[str], *elements: Packet, sender: str = TRANSMITTED, cap: int = PRIVACY) -> tuple[RadioBeacon, ...]:
    found = decode_all(beacon(sender, 5240, HT_40, VHT_80, HE, *elements, cap=cap), frozenset(declared))
    assert all(isinstance(event, RadioBeacon) for event in found)
    return found  # type: ignore[return-value]


class Hosted(unittest.TestCase):
    def test_a_declared_hosted_network_is_heard_like_a_radio(self) -> None:
        (event,) = heard({HOSTED_1}, rsn(2), hosting(3, profile(1)))
        self.assertEqual(event, RadioBeacon(HOSTED_1, 5240, "Invites", 48, 80, "wifi6", "wpa2", (), None, None, -40))
        self.assertEqual(decode(beacon(TRANSMITTED, 5240, hosting(3, profile(1))), frozenset({HOSTED_1})).bssid, HOSTED_1)

    def test_of_a_beacon_that_is_not_declared_only_the_declared_networks_are_kept(self) -> None:
        both = hosting(3, profile(1), profile(2, b"Objets"))
        self.assertEqual([e.bssid for e in heard({HOSTED_2}, both)], [HOSTED_2])
        self.assertEqual(heard({HOSTED_2}, both)[0].ssid, "Objets")
        self.assertEqual(heard({ELSEWHERE}, both), (), "nothing declared is hosted: nothing is kept")
        self.assertEqual(heard({HOSTED_1, HOSTED_2}, hosting(3, profile(1)), hosting(3, profile(2, b"Objets")))[1].ssid, "Objets",
                         "a beacon may carry several elements")

    def test_the_beacon_speaks_for_itself_first(self) -> None:
        events = heard({TRANSMITTED, HOSTED_1}, rsn(2), hosting(3, profile(1)))
        self.assertEqual([(e.bssid, e.ssid) for e in events], [(TRANSMITTED, SSID), (HOSTED_1, "Invites")])
        self.assertEqual(decode(beacon(TRANSMITTED, 5240, hosting(3, profile(1))), frozenset({TRANSMITTED, HOSTED_1})).bssid, TRANSMITTED)
        self.assertEqual([e.bssid for e in heard({TRANSMITTED}, hosting(3, profile(1)))], [TRANSMITTED])

    def test_the_address_moves_within_the_last_bits_only(self) -> None:
        self.assertEqual(heard({HOSTED_7}, hosting(3, profile(7)))[0].bssid, HOSTED_7)
        # The last three bits of ...:17 are 7: one more wraps to 0 inside them, never into the next bits.
        self.assertEqual(heard({TRANSMITTED}, hosting(3, profile(1)), sender=HOSTED_7)[0].bssid, TRANSMITTED)
        self.assertEqual(heard({"02:00:5e:00:20:18"}, hosting(3, profile(1)), sender=HOSTED_7), ())
        self.assertEqual(heard({"02:00:5e:00:20:90"}, hosting(8, profile(128)))[0].bssid, "02:00:5e:00:20:90")

    def test_protection_is_its_own_or_the_beacons(self) -> None:
        self.assertEqual(heard({HOSTED_1}, rsn(2), hosting(3, profile(1, b"Invites", rsn(8))))[0].security, "wpa3")
        self.assertEqual(heard({HOSTED_1}, rsn(2, 8), hosting(3, profile(1)))[0].security, "wpa2_wpa3", "none of its own: the beacon's")
        opened = profile(1, b"Invites", not_inherited(48), cap=OPEN)
        self.assertEqual(heard({HOSTED_1}, rsn(2), hosting(3, opened))[0].security, "open", "it says it does not take that element")
        self.assertEqual(heard({HOSTED_1}, hosting(3, profile(1, b"Invites", cap=OPEN)), cap=PRIVACY)[0].security, "open",
                         "its own capability says whether it is encrypted, not the beacon's")
        self.assertEqual(heard({HOSTED_1}, hosting(3, profile(1)), cap=OPEN)[0].security, "wep")
        # An extension element it does not take: without HE Operation the radio reads as the generation before.
        self.assertEqual(heard({HOSTED_1}, hosting(3, profile(1, b"Invites", not_inherited(extended=(36,)))))[0].standard, "wifi5")

    def test_its_name_is_never_the_beacons(self) -> None:
        self.assertIsNone(heard({HOSTED_1}, hosting(3, profile(1, b"")))[0].ssid, "a hidden hosted network has no name")
        self.assertIsNone(heard({HOSTED_1}, hosting(3, profile(1, None)))[0].ssid)

    def test_it_takes_the_occupancy_of_the_channel_not_the_clients_of_another_network(self) -> None:
        event = heard({HOSTED_1}, BSS_LOAD, hosting(3, profile(1)))[0]
        self.assertEqual((event.stations, event.utilization), (None, 78))
        event = heard({HOSTED_1}, BSS_LOAD, hosting(3, profile(1, b"Invites", load(3, 51))))[0]
        self.assertEqual((event.stations, event.utilization), (3, 20), "its own load when its profile carries one")

    def test_a_profile_too_long_for_one_element_goes_on_in_the_next(self) -> None:
        whole = profile(1, b"Invites", rsn(8))
        for cut in (4, 9, len(whole) - 3):
            with self.subTest(cut=cut):
                (event,) = heard({HOSTED_1}, rsn(2), hosting(3, whole[:cut]), hosting(3, whole[cut:]))
                self.assertEqual((event.bssid, event.ssid, event.security), (HOSTED_1, "Invites", "wpa3"))
        self.assertEqual(heard({HOSTED_1}, hosting(3, profile(None)[4:])), (), "a rest without a start is no profile")

    def test_what_hosts_nothing(self) -> None:
        cases = {
            "an index of zero": hosting(3, profile(0)),
            "an index beyond the indicator": hosting(3, profile(8)),
            "an indicator of zero": hosting(0, profile(1)),
            "an indicator beyond eight": hosting(9, profile(1)),
            "a profile without its index": hosting(3, profile(None)),
            "a profile without its capability": hosting(3, profile(1, cap=None)),
            "another subelement": hosting(3, profile(1), sub=221),
            "an empty element": Dot11Elt(ID=71, info=b""),
            "an element with its indicator alone": Dot11Elt(ID=71, info=bytes([3])),
            "a subelement cut short": Dot11Elt(ID=71, info=bytes([3, 0, 40]) + profile(1)[:6]),
        }
        for name, element in cases.items():
            with self.subTest(name):
                self.assertEqual(heard({HOSTED_1, HOSTED_2, TRANSMITTED[:-2] + "18"}, element), ())

    def test_altered_beacons_never_fail(self) -> None:
        whole = bytearray(beacon(TRANSMITTED, 5240, HT_40, rsn(2), BSS_LOAD,
                                 hosting(3, profile(1, b"Invites", rsn(8), not_inherited(11, extended=(36,))), profile(2, b"Objets"))))
        declared = frozenset({TRANSMITTED, HOSTED_1, HOSTED_2})
        self.assertEqual(len(decode_all(bytes(whole), declared)), 3)
        for end in range(len(whole)):
            decode_all(bytes(whole[:end]), declared)
        generator = random.Random(131)
        for _ in range(4000):
            altered = bytearray(whole)
            for _ in range(generator.randrange(1, 6)):
                altered[generator.randrange(40, len(altered))] = generator.getrandbits(8)
            for event in decode_all(bytes(altered), declared):
                self.assertIn(event.bssid, declared)


class Followed(unittest.TestCase):
    def test_the_tracker_knows_a_hosted_network_as_a_radio(self) -> None:
        tracker = Tracker(300.0, 7 * 86400.0)
        tracker.set_declared(frozenset({HOSTED_1}))
        (event,) = heard({HOSTED_1}, hosting(3, profile(1)))
        self.assertIn(Change(Kind.RADIO, HOSTED_1, Action.ANNOUNCE), tracker.beacon(event, 1000.0))
        self.assertEqual(tracker.radios[HOSTED_1].frequency, 5240)

    def test_the_occupancy_of_the_channel_is_published_without_a_count_of_clients(self) -> None:
        tracker = Tracker(300.0, 7 * 86400.0)
        tracker.set_declared(frozenset({HOSTED_1}))
        (event,) = heard({HOSTED_1}, BSS_LOAD, hosting(3, profile(1)))
        self.assertIn(Change(Kind.RADIO, HOSTED_1, Action.MEASURES_ANNOUNCE), tracker.beacon(event, 1000.0))
        radio = tracker.radios[HOSTED_1]
        self.assertTrue(radio.load_announced)
        measures = json.loads(radio_measures(radio))
        self.assertEqual((measures["stations"], measures["utilization"]), (None, 78))
        # The occupancy moves: it is told, although no count of clients comes with it.
        (busier,) = heard({HOSTED_1}, load(14, 255), hosting(3, profile(1)))
        self.assertIn(Change(Kind.RADIO, HOSTED_1, Action.MEASURES), tracker.beacon(busier, 1000.0 + 120))
        self.assertEqual(json.loads(radio_measures(radio))["utilization"], 100)
        # Taken back after a restart as it was published.
        again = Tracker(300.0, 7 * 86400.0)
        again.set_declared(frozenset({HOSTED_1}))
        again.restore_radio(HOSTED_1, {"frequency": 5240, "last_beacon_ts": 900.0}, 1000.0)
        again.restore_measures(HOSTED_1, {"stations": None, "utilization": 78})
        self.assertEqual(again.radios[HOSTED_1].load, (None, 78))


class _Program(ctypes.Structure):
    _fields_ = [("bf_len", ctypes.c_uint), ("bf_insns", ctypes.c_void_p)]


class _Header(ctypes.Structure):
    _fields_ = [("seconds", ctypes.c_long), ("microseconds", ctypes.c_long), ("caplen", ctypes.c_uint32), ("len", ctypes.c_uint32)]


@unittest.skipUnless(ctypes.util.find_library("pcap"), "libpcap is not installed")
class Kernel(unittest.TestCase):
    """The compiled filter, run by libpcap itself on frames."""

    def setUp(self) -> None:
        self.lib = ctypes.CDLL(ctypes.util.find_library("pcap"))
        self.lib.pcap_offline_filter.restype = ctypes.c_int
        self.lib.pcap_offline_filter.argtypes = [ctypes.POINTER(_Program), ctypes.POINTER(_Header), ctypes.c_char_p]
        self.code = ctypes.create_string_buffer(compile_filter(capture_filter({HOSTED_1})))
        self.program = _Program(len(self.code.raw) // 8, ctypes.cast(self.code, ctypes.c_void_p))

    def passes(self, frame: bytes) -> bool:
        header = _Header(0, 0, len(frame), len(frame))
        return bool(self.lib.pcap_offline_filter(ctypes.byref(self.program), ctypes.byref(header), frame))

    def test_the_frames_of_a_declared_bssid_pass(self) -> None:
        self.assertTrue(self.passes(beacon(HOSTED_1, 5240)))
        self.assertTrue(self.passes(data(HOSTED_1, CLIENT, HOSTED_1, to_ds=True, from_ds=False)))
        self.assertTrue(self.passes(data(CLIENT, HOSTED_1, HOSTED_1, to_ds=False, from_ds=True)))
        self.assertTrue(self.passes(association(CLIENT, HOSTED_1)))

    def test_of_another_bssid_of_the_radio_only_what_announces_it_passes(self) -> None:
        self.assertTrue(self.passes(beacon(TRANSMITTED, 5240, hosting(3, profile(1)))))
        self.assertTrue(self.passes(management(5, CLIENT, TRANSMITTED, TRANSMITTED)), "a probe response")
        self.assertFalse(self.passes(data(TRANSMITTED, CLIENT, TRANSMITTED, to_ds=True, from_ds=False)), "its clients are not ours")
        self.assertFalse(self.passes(data(CLIENT, TRANSMITTED, TRANSMITTED, to_ds=False, from_ds=True)))
        self.assertFalse(self.passes(association(CLIENT, TRANSMITTED)))
        self.assertFalse(self.passes(management(4, "ff:ff:ff:ff:ff:ff", CLIENT, TRANSMITTED)), "a probe request")

    def test_a_radio_that_shares_fewer_octets_does_not_pass(self) -> None:
        self.assertFalse(self.passes(beacon(ELSEWHERE, 5240, hosting(3, profile(1)))))
        self.assertFalse(self.passes(data(ELSEWHERE, CLIENT, ELSEWHERE, to_ds=True, from_ds=False)))


if __name__ == "__main__":
    unittest.main()
