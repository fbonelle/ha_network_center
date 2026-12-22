"""Decoding of captured frames."""

from __future__ import annotations

import random
import struct
import unittest

from hnc_listener.frames import ClientFrame, RadioBeacon, decode
from synthetic import (
    AP_5,
    AP_6,
    AP_24,
    BROADCAST,
    CLIENT,
    DSSS_11,
    EHT_320,
    HE,
    HT_20,
    HT_40,
    OTHER_AP,
    SSID,
    VHT_80,
    VHT_160,
    beacon,
    data,
    he_6ghz,
    management,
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
        self.assertEqual(event, RadioBeacon(AP_5, 5240, SSID, 48, 320, "wifi7"))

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
        self.assertEqual(decode(beacon(AP_6, 6135, he_6ghz(37, 3)), declared), RadioBeacon(AP_6, 6135, SSID, 37, 160, "wifi6e"))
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
        self.assertEqual(decode(beacon(AP_6, 6135, he_6ghz(37, 3), EHT_320), declared), RadioBeacon(AP_6, 6135, SSID, 37, 320, "wifi7"))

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
        self.assertEqual(event, RadioBeacon(AP_24, 2462, SSID, 11, 20, None))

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


if __name__ == "__main__":
    unittest.main()
