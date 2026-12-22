"""Decoding of captured frames."""

from __future__ import annotations

import random
import struct
import unittest

from scapy.layers.dot11 import Dot11Elt
from scapy.packet import Packet

from hnc_listener.frames import ROAMING, SECURITIES, ClientFrame, RadioBeacon, decode
from synthetic import (
    AP_24,
    AP_5,
    AP_6,
    BROADCAST,
    BSS_LOAD,
    CAP_OPEN,
    CAP_PRIVACY,
    CAP_RADIO_MEASUREMENT,
    CLIENT,
    DSSS_11,
    EHT_320,
    EXTENDED_BSS_TRANSITION,
    HE,
    HT_20,
    HT_40,
    MOBILITY_DOMAIN,
    OTHER_AP,
    RRM,
    SSID,
    VHT_160,
    VHT_80,
    WMM,
    WPA,
    beacon,
    data,
    he_6ghz,
    load,
    management,
    rsn,
)

DECLARED = frozenset({AP_5, AP_24})


class ClientFrames(unittest.TestCase):
    def test_client_to_access_point(self) -> None:
        event = decode(data(AP_5, CLIENT, BROADCAST, to_ds=True, from_ds=False), DECLARED)
        self.assertEqual(event, ClientFrame(CLIENT, AP_5, 5240, -52))

    def test_access_point_to_client(self) -> None:
        event = decode(data(CLIENT, AP_5, AP_5, to_ds=False, from_ds=True), DECLARED)
        self.assertEqual(event, ClientFrame(CLIENT, AP_5, 5240, -52))

    def test_signal_missing(self) -> None:
        event = decode(data(AP_5, CLIENT, AP_5, to_ds=True, from_ds=False, signal=None), DECLARED)
        self.assertIsInstance(event, ClientFrame)
        assert isinstance(event, ClientFrame)
        self.assertIsNone(event.rssi)

    def test_group_destination_is_not_a_client(self) -> None:
        self.assertIsNone(decode(data(BROADCAST, AP_5, AP_5, to_ds=False, from_ds=True), DECLARED))

    def test_four_address_frame_is_backhaul(self) -> None:
        self.assertIsNone(decode(data(AP_24, AP_5, CLIENT, to_ds=True, from_ds=True), DECLARED))

    def test_frame_between_two_declared_radios(self) -> None:
        self.assertIsNone(decode(data(AP_24, AP_5, AP_5, to_ds=False, from_ds=True), DECLARED))

    def test_undeclared_bssid(self) -> None:
        self.assertIsNone(decode(data(OTHER_AP, CLIENT, OTHER_AP, to_ds=True, from_ds=False), DECLARED))

    def test_management_frame_names_the_bssid_in_addr3(self) -> None:
        event = decode(management(11, AP_5, CLIENT, AP_5), DECLARED)
        self.assertEqual(event, ClientFrame(CLIENT, AP_5, 5240, -60))

    def test_probe_request_and_leaving_frames_are_not_presence(self) -> None:
        for subtype in (4, 10, 12):
            with self.subTest(subtype=subtype):
                self.assertIsNone(decode(management(subtype, AP_5, CLIENT, AP_5), DECLARED))

    def test_association_response_names_the_client_in_addr1(self) -> None:
        self.assertEqual(decode(management(1, CLIENT, AP_5, AP_5), DECLARED), ClientFrame(CLIENT, AP_5, 5240, -60))


class Beacons(unittest.TestCase):
    def test_wifi7_beacon(self) -> None:
        event = decode(beacon(AP_5, 5240, HT_40, VHT_160, HE, EHT_320), DECLARED)
        self.assertEqual(event, RadioBeacon(AP_5, 5240, SSID, 48, 320, "wifi7", "open", rssi=-40))

    def test_generations_and_widths(self) -> None:
        cases = [
            ((HT_20,), 20, "wifi4"),
            ((HT_40,), 40, "wifi4"),
            ((HT_40, VHT_80), 80, "wifi5"),
            ((HT_40, VHT_160), 160, "wifi5"),
            ((HT_40, VHT_80, HE), 80, "wifi6"),
        ]
        for elements, width, standard in cases:
            with self.subTest(standard=standard, width=width):
                event = decode(beacon(AP_5, 5240, *elements), DECLARED)
                assert isinstance(event, RadioBeacon)
                self.assertEqual((event.channel_width, event.standard), (width, standard))

    def test_6ghz_beacon_names_its_primary_channel_and_width(self) -> None:
        declared = DECLARED | {AP_6}
        # No DSSS and no HT element on 6 GHz: HE Operation carries the channel and the width.
        self.assertEqual(decode(beacon(AP_6, 6135, he_6ghz(37, 3)), declared), RadioBeacon(AP_6, 6135, SSID, 37, 160, "wifi6e", "open", rssi=-40))
        for code, width in ((0, 20), (1, 40), (2, 80), (3, 160)):
            with self.subTest(width=width):
                event = decode(beacon(AP_6, 5955, he_6ghz(1, code)), declared)
                assert isinstance(event, RadioBeacon)
                self.assertEqual((event.channel, event.channel_width, event.standard), (1, width, "wifi6e"))
        # The optional fields that come first move the information: it is still found.
        event = decode(beacon(AP_6, 6135, he_6ghz(37, 2, vht=True, co_hosted=True)), declared)
        assert isinstance(event, RadioBeacon)
        self.assertEqual((event.channel, event.channel_width), (37, 80))
        # Wi-Fi 7 on 320 MHz: the EHT element gives the width, HE the primary channel.
        self.assertEqual(decode(beacon(AP_6, 6135, he_6ghz(37, 3), EHT_320), declared), RadioBeacon(AP_6, 6135, SSID, 37, 320, "wifi7", "open", rssi=-40))

    def test_6ghz_beacon_repeated_beside_its_primary_channel(self) -> None:
        event = decode(beacon(AP_6, 6155, he_6ghz(37, 2)), DECLARED | {AP_6})
        assert isinstance(event, RadioBeacon)
        self.assertEqual((event.frequency, event.channel), (6155, 37), "heard on channel 41, announced on channel 37")

    def test_6ghz_beacon_that_says_too_little(self) -> None:
        declared = DECLARED | {AP_6}
        for element in (HE, he_6ghz(37, 3, cut=5), he_6ghz(0, 3), he_6ghz(37, 3, vht=True, cut=6)):
            with self.subTest(element=bytes(element)):
                event = decode(beacon(AP_6, 6135, element), declared)
                assert isinstance(event, RadioBeacon)
                self.assertEqual((event.channel, event.channel_width, event.standard), (37, None, "wifi6e"),
                                 "the channel is then the one the frame was heard on")
        # The information of a 6 GHz radio means nothing in a frame heard on another band.
        event = decode(beacon(AP_5, 5240, HT_40, VHT_80, he_6ghz(37, 3)), declared)
        assert isinstance(event, RadioBeacon)
        self.assertEqual((event.channel, event.channel_width, event.standard), (48, 80, "wifi6"))

    def test_client_frame_on_6ghz(self) -> None:
        frame = data(AP_6, CLIENT, AP_6, to_ds=True, from_ds=False, frequency=6135)
        self.assertEqual(decode(frame, DECLARED | {AP_6}), ClientFrame(CLIENT, AP_6, 6135, -52))

    def test_legacy_2_4_ghz_beacon(self) -> None:
        event = decode(beacon(AP_24, 2462, DSSS_11), DECLARED)
        self.assertEqual(event, RadioBeacon(AP_24, 2462, SSID, 11, 20, None, "open", rssi=-40))

    def test_hidden_network_has_no_name(self) -> None:
        event = decode(beacon(AP_5, 5240, HT_20, ssid=b"\x00\x00\x00"), DECLARED)
        assert isinstance(event, RadioBeacon)
        self.assertIsNone(event.ssid)

    def test_beacon_of_another_network(self) -> None:
        self.assertIsNone(decode(beacon(OTHER_AP, 5240, HT_20), DECLARED))


def radiotap(present: list[int], fields: bytes, frame: bytes) -> bytes:
    """A radiotap header with the given presence words and fields, before ``frame``."""
    header = struct.pack("<BBH", 0, 0, 4 + 4 * len(present) + len(fields)) + b"".join(struct.pack("<I", w) for w in present)
    return header + fields + frame


DATA_TO_AP = bytes([0x88, 0x01, 0, 0]) + bytes.fromhex("02005e000001" "02005e100001" "02005e000001") + bytes(2) + bytes(26)


class Radiotap(unittest.TestCase):
    def test_extended_presence_words_and_alignment(self) -> None:
        # TSFT, flags, channel and signal in the first word, a second namespace word after it
        # (as iwlwifi sends per-antenna signals): the fields start after every word, TSFT on 8 bytes.
        first = (1 << 0) | (1 << 1) | (1 << 3) | (1 << 5) | (1 << 31)
        fields = bytes(4) + bytes(8) + bytes([0x00, 0x00]) + struct.pack("<HH", 2412, 0x00A0) + struct.pack("<b", -71)
        event = decode(radiotap([first, 0x20], fields, DATA_TO_AP), DECLARED)
        self.assertEqual(event, ClientFrame(CLIENT, AP_5, 2412, -71))

    def test_check_sequence_is_left_out_and_a_bad_one_drops_the_frame(self) -> None:
        present = (1 << 1) | (1 << 3)
        good = radiotap([present], bytes([0x10, 0]) + struct.pack("<HH", 5240, 0x0140), DATA_TO_AP + bytes(4))
        self.assertEqual(decode(good, DECLARED), ClientFrame(CLIENT, AP_5, 5240, None))
        bad = radiotap([present], bytes([0x50, 0]) + struct.pack("<HH", 5240, 0x0140), DATA_TO_AP + bytes(4))
        self.assertIsNone(decode(bad, DECLARED))

    def test_without_frequency_nothing_is_said(self) -> None:
        self.assertIsNone(decode(radiotap([1 << 1], bytes([0]), DATA_TO_AP), DECLARED))

    def test_truncated_and_random_bytes_never_raise(self) -> None:
        frame = data(AP_5, CLIENT, AP_5, to_ds=True, from_ds=False)
        for end in range(len(frame)):
            decode(frame[:end], DECLARED)
        generator = random.Random(28)
        for _ in range(3000):
            blob = bytes(generator.getrandbits(8) for _ in range(generator.randrange(0, 120)))
            decode(b"\x00" + blob, DECLARED)
            decode(frame[:40] + blob, DECLARED)

    def test_truncated_beacon_elements(self) -> None:
        whole = beacon(AP_5, 5240, HT_40, VHT_160, HE, EHT_320)
        for end in range(len(whole) - 30, len(whole)):
            event = decode(whole[:end], DECLARED)
            self.assertIsInstance(event, RadioBeacon)


class Announcements(unittest.TestCase):
    """What a beacon announces beside its channel: protection, aids to roaming, load."""

    def read(self, *elements: Packet, cap: int = CAP_PRIVACY) -> RadioBeacon:
        event = decode(beacon(AP_5, 5240, *elements, cap=cap), DECLARED)
        assert isinstance(event, RadioBeacon)
        return event

    def test_protection_of_a_network(self) -> None:
        cases = {
            "open": ((), CAP_OPEN),
            "wep": ((), CAP_PRIVACY),
            "wpa": ((WPA,), CAP_PRIVACY),
            "wpa_wpa2": ((WPA, rsn(2)), CAP_PRIVACY),
            "wpa2": ((rsn(2),), CAP_PRIVACY),
            "wpa2_wpa3": ((rsn(2, 8),), CAP_PRIVACY),
            "wpa3": ((rsn(8),), CAP_PRIVACY),
            "owe": ((rsn(18),), CAP_PRIVACY),
            "enterprise": ((rsn(1),), CAP_PRIVACY),
        }
        self.assertEqual(set(cases), set(SECURITIES), "every protection the contract names is read")
        for expected, (elements, cap) in cases.items():
            with self.subTest(expected=expected):
                self.assertEqual(self.read(*elements, cap=cap).security, expected)

    def test_fast_transition_suites_read_as_the_protection_they_give(self) -> None:
        self.assertEqual(self.read(rsn(4)).security, "wpa2", "FT-PSK")
        self.assertEqual(self.read(rsn(6, 9)).security, "wpa2_wpa3", "PSK-SHA256 and FT-SAE")
        self.assertEqual(self.read(rsn(24)).security, "wpa3", "SAE with an extended key")
        self.assertEqual(self.read(rsn(2, 1)).security, "enterprise", "a sign-in per user wins")

    def test_another_vendor_element_is_not_the_first_wpa(self) -> None:
        self.assertEqual(self.read(WMM, rsn(2)).security, "wpa2")
        self.assertEqual(self.read(WMM, cap=CAP_OPEN).security, "open")

    def test_an_rsn_element_that_cannot_be_read_says_nothing(self) -> None:
        whole = bytes(rsn(2))[2:]
        for cut in (b"", whole[:7], whole[:13], whole[:16], whole[:-18] + bytes([9, 0])):
            with self.subTest(length=len(cut)):
                self.assertIsNone(self.read(Dot11Elt(ID=48, info=cut)).security)
        self.assertIsNone(self.read(rsn(7)).security, "a suite that protects no network of a household")

    def test_aids_to_roaming(self) -> None:
        self.assertEqual(self.read().roaming, ())
        self.assertEqual(self.read(RRM, cap=CAP_PRIVACY | CAP_RADIO_MEASUREMENT).roaming, ("k",))
        self.assertEqual(self.read(RRM).roaming, (), "the capability field must say so too")
        self.assertEqual(self.read(EXTENDED_BSS_TRANSITION).roaming, ("v",))
        self.assertEqual(self.read(Dot11Elt(ID=127, info=bytes([0xFF, 0xFF]))).roaming, (), "too short to hold bit 19")
        self.assertEqual(self.read(Dot11Elt(ID=127, info=bytes(8))).roaming, ())
        self.assertEqual(self.read(MOBILITY_DOMAIN).roaming, ("r",))
        every = self.read(MOBILITY_DOMAIN, EXTENDED_BSS_TRANSITION, RRM, cap=CAP_PRIVACY | CAP_RADIO_MEASUREMENT)
        self.assertEqual(every.roaming, ROAMING, "in the order of the contract, whatever the order of the elements")

    def test_load_a_radio_announces(self) -> None:
        heard = self.read(BSS_LOAD)
        self.assertEqual((heard.stations, heard.utilization), (14, 78))
        self.assertEqual((self.read(load(300, 255)).stations, self.read(load(300, 255)).utilization), (300, 100))
        self.assertEqual((self.read(load(0, 0)).stations, self.read(load(0, 0)).utilization), (0, 0))
        silent = self.read()
        self.assertEqual((silent.stations, silent.utilization), (None, None), "a radio that announces no load")
        short = self.read(Dot11Elt(ID=11, info=bytes([14, 0])))
        self.assertEqual((short.stations, short.utilization), (None, None))

    def test_the_signal_a_beacon_is_received_with(self) -> None:
        heard = decode(beacon(AP_5, 5240, signal=-67), DECLARED)
        assert isinstance(heard, RadioBeacon)
        self.assertEqual(heard.rssi, -67)
        silent = decode(beacon(AP_5, 5240, signal=None), DECLARED)
        assert isinstance(silent, RadioBeacon)
        self.assertIsNone(silent.rssi, "a card that reports no signal")

    def test_a_probe_response_announces_the_same(self) -> None:
        raw = bytearray(beacon(AP_5, 5240, rsn(2, 8), BSS_LOAD, cap=CAP_PRIVACY))
        start = int.from_bytes(raw[2:4], "little")
        raw[start] = 0x50
        event = decode(bytes(raw), DECLARED)
        assert isinstance(event, RadioBeacon)
        self.assertEqual((event.security, event.stations), ("wpa2_wpa3", 14))


if __name__ == "__main__":
    unittest.main()
