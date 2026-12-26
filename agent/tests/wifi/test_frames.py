"""Decoding of captured frames."""

from __future__ import annotations

import random
import struct
import unittest

from hnc_agent.wifi.frames import BANDS, ROAMING, SECURITIES, STANDARDS, ClientFrame, RadioBeacon, decode
from scapy.layers.dot11 import Dot11Elt
from scapy.packet import Packet
from synthetic import (
    AP_5,
    AP_6,
    AP_24,
    BROADCAST,
    BSS_LOAD,
    CAP_OPEN,
    CAP_PRIVACY,
    CAP_RADIO_MEASUREMENT,
    CLIENT,
    DSSS_11,
    EHT_320,
    EHT_CAPABILITIES,
    EXTENDED_BSS_TRANSITION,
    HE,
    HE_6GHZ_CAPABILITIES,
    HE_CAPABILITIES,
    HT_20,
    HT_40,
    HT_CAPABILITIES,
    MOBILITY_DOMAIN,
    OTHER_AP,
    RRM,
    SSID,
    VHT_80,
    VHT_160,
    VHT_CAPABILITIES,
    WMM,
    WPA,
    association,
    beacon,
    data,
    he_6ghz,
    load,
    management,
    operating_classes,
    rsn,
)

DECLARED = frozenset({AP_5, AP_24})


class ClientFrames(unittest.TestCase):
    def test_client_to_access_point(self) -> None:
        event = decode(data(AP_5, CLIENT, BROADCAST, to_ds=True, from_ds=False), DECLARED)
        self.assertEqual(event, ClientFrame(CLIENT, AP_5, 5240, -52))

    def test_access_point_to_client(self) -> None:
        event = decode(data(CLIENT, AP_5, AP_5, to_ds=False, from_ds=True), DECLARED)
        self.assertEqual(event, ClientFrame(CLIENT, AP_5, 5240, None), "the signal of that frame is the access point's, not the client's")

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

    def test_a_station_that_only_tries_to_join_is_not_present(self) -> None:
        # An authentication and an action frame are sent by a station the access point refuses too.
        for subtype in (11, 13):
            with self.subTest(subtype=subtype):
                self.assertIsNone(decode(management(subtype, AP_5, CLIENT, AP_5), DECLARED))
        asked = decode(association(CLIENT, AP_5, HT_CAPABILITIES), DECLARED)
        assert isinstance(asked, ClientFrame)
        self.assertFalse(asked.present, "a request says what the station can do, and does not make it present")
        self.assertEqual(asked.rssi, -55, "its signal is the station's own")

    def test_probe_request_and_leaving_frames_are_not_presence(self) -> None:
        for subtype in (4, 10, 12):
            with self.subTest(subtype=subtype):
                self.assertIsNone(decode(management(subtype, AP_5, CLIENT, AP_5), DECLARED))

    def test_an_accepted_association_names_the_client_in_addr1(self) -> None:
        for subtype in (1, 3):
            with self.subTest(subtype=subtype):
                self.assertEqual(decode(management(subtype, CLIENT, AP_5, AP_5), DECLARED), ClientFrame(CLIENT, AP_5, 5240, None))

    def test_a_refused_or_truncated_association_joins_nobody(self) -> None:
        answer = bytearray(management(1, CLIENT, AP_5, AP_5))
        status = int.from_bytes(answer[2:4], "little") + 24 + 2
        refused = bytes(answer[:status]) + (17).to_bytes(2, "little") + bytes(answer[status + 2:])
        self.assertIsNone(decode(refused, DECLARED), "the access point is unable to handle more stations")
        self.assertIsNone(decode(bytes(answer[:status + 1]), DECLARED), "an answer cut before its status says nothing")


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


class Capabilities(unittest.TestCase):
    """What a client says it can do when it asks to join."""

    def said(self, *elements: Packet, again: bool = False, frequency: int = 5240) -> ClientFrame:
        event = decode(association(CLIENT, AP_5, *elements, again=again, frequency=frequency), DECLARED)
        assert isinstance(event, ClientFrame)
        self.assertEqual((event.client, event.bssid, event.rssi), (CLIENT, AP_5, -55))
        return event

    def test_the_newest_generation_a_client_announces(self) -> None:
        cases = {
            None: (),
            "wifi4": (HT_CAPABILITIES,),
            "wifi5": (HT_CAPABILITIES, VHT_CAPABILITIES),
            "wifi6": (HT_CAPABILITIES, VHT_CAPABILITIES, HE_CAPABILITIES),
            "wifi6e": (HE_CAPABILITIES, HE_6GHZ_CAPABILITIES),
            "wifi7": (HT_CAPABILITIES, VHT_CAPABILITIES, HE_CAPABILITIES, EHT_CAPABILITIES),
        }
        self.assertEqual({name for name in cases if name}, set(STANDARDS), "every generation the contract names is read")
        for expected, elements in cases.items():
            with self.subTest(expected=expected):
                self.assertEqual(self.said(*elements).standard, expected)

    def test_the_bands_of_the_operating_classes_it_lists(self) -> None:
        self.assertEqual(self.said().bands, (), "a client that lists none says nothing of its bands")
        self.assertEqual(self.said(operating_classes(81, 81, 83, 84)).bands, ("2.4",))
        self.assertEqual(self.said(operating_classes(128, 131, 115, 81, 128)).bands, BANDS, "in the order of the contract")
        self.assertEqual(self.said(operating_classes(81, 81, 130)).bands, ("2.4",), "class 130 also ends the list: it names no band")
        self.assertEqual(self.said(operating_classes(81, 81, 0, 128, 131)).bands, ("2.4",), "nothing is read past the zero that ends the list")
        self.assertEqual(self.said(operating_classes(180, 200)).bands, (), "classes outside the three bands")

    def test_a_client_that_works_on_6_ghz_reads_as_wifi_6e(self) -> None:
        self.assertEqual(self.said(HE_CAPABILITIES, operating_classes(131, 131)).standard, "wifi6e", "by its operating classes")
        self.assertEqual(self.said(HE_CAPABILITIES, frequency=6135).standard, "wifi6e", "by the band it joins on")
        self.assertEqual(self.said(HE_CAPABILITIES, operating_classes(115, 115)).standard, "wifi6")

    def test_a_request_to_join_again_is_read_past_the_address_of_the_current_access_point(self) -> None:
        heard = self.said(HT_CAPABILITIES, VHT_CAPABILITIES, operating_classes(115, 115, 81), again=True)
        self.assertEqual((heard.standard, heard.bands), ("wifi5", ("2.4", "5")))

    def test_only_the_request_of_the_client_says_what_it_can_do(self) -> None:
        # The access point's answer carries its own capabilities, not the client's.
        answer = bytearray(association(AP_5, CLIENT, HT_CAPABILITIES, VHT_CAPABILITIES))
        start = int.from_bytes(answer[2:4], "little")
        answer[start] = 0x10
        answer[start + 10:start + 16] = bytes.fromhex(AP_5.replace(":", ""))
        answer[start + 16:start + 22] = bytes.fromhex(AP_5.replace(":", ""))
        answer[start + 24 + 2:start + 24 + 4] = bytes(2)  # the status: accepted
        event = decode(bytes(answer), DECLARED)
        assert isinstance(event, ClientFrame)
        self.assertEqual((event.client, event.standard, event.bands, event.present), (CLIENT, None, (), True))

    def test_a_truncated_request_says_what_is_left_of_it(self) -> None:
        whole = association(CLIENT, AP_5, HT_CAPABILITIES, VHT_CAPABILITIES)
        for cut in range(1, 40):
            event = decode(whole[:-cut], DECLARED)
            self.assertIn(getattr(event, "standard", None), (None, "wifi4", "wifi5"))


class Bounds(unittest.TestCase):
    """A beacon can announce anything, and a card write anything: only what the contract can name is kept."""

    def heard(self, frame: bytes) -> RadioBeacon:
        found = decode(frame, DECLARED)
        assert isinstance(found, RadioBeacon)
        return found

    def test_a_name_longer_than_the_standard_allows_is_no_name(self) -> None:
        self.assertEqual(self.heard(beacon(AP_24, 2437, ssid=b"A" * 32)).ssid, "A" * 32)
        self.assertIsNone(self.heard(beacon(AP_24, 2437, ssid=b"A" * 33)).ssid)
        self.assertIsNone(self.heard(beacon(AP_24, 2437, ssid=b"A" * 40)).ssid, "nothing is published in its place")

    def test_a_channel_that_does_not_exist_on_the_band_heard_leaves_the_one_heard(self) -> None:
        for announced, kept in ((6, 6), (5, 5), (14, 14), (0, 6), (15, 6), (149, 6), (251, 6)):
            with self.subTest(announced=announced):
                self.assertEqual(self.heard(beacon(AP_24, 2437, Dot11Elt(ID=3, info=bytes([announced])))).channel, kept)
        # The same through the HT element of a 5 GHz radio, and the HE element of a 6 GHz one.
        self.assertEqual(self.heard(beacon(AP_5, 5240, Dot11Elt(ID=61, info=bytes([6, 0]) + bytes(20)))).channel, 48)
        self.assertEqual(self.heard(beacon(AP_5, 5240, Dot11Elt(ID=61, info=bytes([44, 0]) + bytes(20)))).channel, 44)
        six = frozenset({AP_6})
        for primary, kept in ((37, 37), (250, 1)):
            found = decode(beacon(AP_6, 5955, he_6ghz(primary, 2)), six)
            assert isinstance(found, RadioBeacon)
            self.assertEqual(found.channel, kept)

    def test_a_frequency_outside_the_three_bands_says_nothing(self) -> None:
        for frequency in (632, 2399, 2500, 5900, 7125, 55672):
            with self.subTest(frequency=frequency):
                self.assertIsNone(decode(beacon(AP_5, frequency), DECLARED))
                self.assertIsNone(decode(data(AP_5, CLIENT, AP_5, to_ds=True, from_ds=False, frequency=frequency), DECLARED))

    def test_a_signal_above_zero_is_no_signal(self) -> None:
        self.assertEqual(self.heard(beacon(AP_5, 5240, signal=0)).rssi, 0)
        self.assertIsNone(self.heard(beacon(AP_5, 5240, signal=60)).rssi)
        client = decode(data(AP_5, CLIENT, AP_5, to_ds=True, from_ds=False, signal=1), DECLARED)
        assert isinstance(client, ClientFrame)
        self.assertIsNone(client.rssi)

    def test_whatever_is_heard_what_is_published_follows_the_contract(self) -> None:
        """A fixed-seed probe: frames altered at random, tracked, then every payload checked against the contract."""
        import json
        from pathlib import Path

        from hnc_agent.wifi.channels import band_of, frequency_of
        from hnc_agent.wifi.contract import client_attributes, radio_attributes, radio_measures
        from hnc_agent.wifi.tracker import Tracker

        try:
            import jsonschema
        except ImportError:
            validator = None
        else:
            schema = json.loads((Path(__file__).resolve().parents[2] / "contract.schema.json").read_text(encoding="utf-8"))
            validator = jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())
        seeds = [
            data(AP_5, CLIENT, AP_5, to_ds=True, from_ds=False), data(CLIENT, AP_5, AP_5, to_ds=False, from_ds=True),
            management(0, AP_5, CLIENT, AP_5), management(11, AP_5, CLIENT, AP_5),
            beacon(AP_5, 5240), beacon(AP_24, 2437, rsn(2), WPA, WMM, BSS_LOAD, RRM, EXTENDED_BSS_TRANSITION, MOBILITY_DOMAIN),
            beacon(AP_5, 5955, HE, he_6ghz(1, 3), rsn(8)), beacon(AP_24, 2437, load(6, 104), rsn(1), DSSS_11),
            association(CLIENT, AP_5, HT_CAPABILITIES, VHT_CAPABILITIES, HE_CAPABILITIES, EHT_CAPABILITIES, operating_classes(81, 115, 131)),
        ]
        chance = random.Random(20261222)
        tracker = Tracker(away_after=300, forget_after=7 * 86_400)
        tracker.set_declared(DECLARED)
        now, kept = 1_767_000_000.0, 0
        for seed in seeds:
            for _ in range(700):
                altered = bytearray(seed)
                for _ in range(chance.randint(0, 5)):
                    altered[chance.randrange(len(altered))] = chance.randrange(256)
                if chance.random() < 0.2:
                    altered = altered[:chance.randrange(len(altered) + 1)]
                now += 0.7
                event = decode(bytes(altered), DECLARED)
                if event is None:
                    continue
                kept += 1
                self.assertIn(event.bssid, DECLARED)
                self.assertIsNotNone(band_of(event.frequency))
                self.assertTrue(event.rssi is None or -128 <= event.rssi <= 0)
                if isinstance(event, RadioBeacon):
                    self.assertTrue(event.ssid is None or len(event.ssid.encode()) <= 96, "32 bytes, each read as three at most")
                    self.assertTrue(event.channel is None or frequency_of(event.channel, band_of(event.frequency) or "") is not None)
                    tracker.beacon(event, now)
                else:
                    tracker.client_frame(event, now)
                tracker.tick(now)
                if validator is None:
                    continue
                payloads = [payload for radio in tracker.radios.values() for payload in (radio_attributes(radio), radio_measures(radio))]
                payloads += [client_attributes(client, tracker.radios.get(client.bssid)) for client in list(tracker.clients.values())[:3]]
                for payload in payloads:
                    self.assertEqual([error.message for error in validator.iter_errors(json.loads(payload))], [])
        self.assertGreater(kept, 1000, "the probe reaches the tracker")


if __name__ == "__main__":
    unittest.main()
