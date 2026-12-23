"""Addresses, channels, the capture filter and the channel plan."""

from __future__ import annotations

import ctypes.util
import unittest

from hnc_listener.addresses import PER_SLOT, SLOTS, colon, compact, is_unicast, normalize, parse_slot, slot_values
from hnc_listener.capture_filter import NOTHING, FilterError, capture_filter, compile_filter
from hnc_listener.channels import band_of, channel_of, enabled_frequencies, frequency_of
from hnc_listener.hopper import FOLLOW_LOST_AFTER, FULL_SWEEP_EVERY, RETRY_UNHEARD_AFTER, STALE_AFTER, HopPlan
from synthetic import AP_5, AP_24

IW_INFO = """Wiphy phy0
	Band 1:
		Frequencies:
			* 2412.0 MHz [1] (22.0 dBm)
			* 2467.0 MHz [12] (22.0 dBm) (no IR)
			* 2484.0 MHz [14] (disabled)
	Band 2:
		Frequencies:
			* 5180.0 MHz [36] (22.0 dBm)
			* 5500.0 MHz [100] (22.0 dBm) (no IR, radar detection)
			* 5925.0 MHz [165] (disabled)
	Band 4:
		Frequencies:
			* 5955.0 MHz [1] (12.0 dBm) (no IR)
			* 6135.0 MHz [37] (12.0 dBm)
			* 6435.0 MHz [97] (disabled)
"""


class Addresses(unittest.TestCase):
    def test_slot_round_trip(self) -> None:
        bssids = {f"02:00:5e:00:00:{i:02x}" for i in range(SLOTS * PER_SLOT)}
        values = slot_values(bssids)
        self.assertEqual(len(values), SLOTS)
        self.assertTrue(all(len(v) <= 255 for v in values))
        parsed = frozenset().union(*(parse_slot(v) or frozenset() for v in values))
        self.assertEqual(parsed, bssids)

    def test_too_many_bssids(self) -> None:
        with self.assertRaises(ValueError):
            slot_values({f"02:00:5e:00:01:{i:02x}" for i in range(SLOTS * PER_SLOT + 1)})

    def test_slot_form(self) -> None:
        self.assertEqual(parse_slot(""), frozenset())
        self.assertEqual(parse_slot(" 02005E000001 "), frozenset({AP_5}))
        for wrong in ("02:00:5e:00:00:01", "02005e00000", "02005e000001  02005e000002", " ".join(["02005e000001"] * 20)):
            with self.subTest(wrong=wrong):
                self.assertIsNone(parse_slot(wrong))

    def test_forms(self) -> None:
        self.assertEqual(compact(AP_5), "02005e000001")
        self.assertEqual(colon("02005e000001"), AP_5)
        self.assertEqual(normalize("02-00-5E-00-00-01"), AP_5)
        self.assertIsNone(normalize("02:00:5e"))
        self.assertTrue(is_unicast(AP_5))
        self.assertFalse(is_unicast("01:00:5e:00:00:01"))


class Channels(unittest.TestCase):
    def test_channel_numbers(self) -> None:
        for frequency, channel, band in (
            (2412, 1, "2.4"), (2484, 14, "2.4"), (5240, 48, "5"), (5500, 100, "5"),
            (5955, 1, "6"), (5935, 2, "6"), (6135, 37, "6"), (7115, 233, "6"),
        ):
            with self.subTest(frequency=frequency):
                self.assertEqual(channel_of(frequency), channel)
                self.assertEqual(frequency_of(channel, band), frequency)
                self.assertEqual(band_of(frequency), band)
        for outside in (2399, 5910, 7125):
            with self.subTest(frequency=outside):
                self.assertIsNone(band_of(outside))
                self.assertIsNone(channel_of(outside))
        self.assertIsNone(frequency_of(234, "6"))
        self.assertIsNone(frequency_of(0, "6"))

    def test_enabled_frequencies(self) -> None:
        self.assertEqual(enabled_frequencies(IW_INFO), (2412, 2467, 5180, 5500, 5955, 6135), "6 GHz when the card may listen there")
        without = IW_INFO[: IW_INFO.index("\tBand 4:")]
        self.assertEqual(enabled_frequencies(without), (2412, 2467, 5180, 5500), "a card without 6 GHz hears two bands")
        disabled = IW_INFO.replace("(12.0 dBm) (no IR)", "(disabled)").replace("6135.0 MHz [37] (12.0 dBm)", "6135.0 MHz [37] (disabled)")
        self.assertEqual(enabled_frequencies(disabled), (2412, 2467, 5180, 5500), "a band the regulatory domain disables is not heard")


@unittest.skipUnless(ctypes.util.find_library("pcap"), "libpcap is not installed")
class Filter(unittest.TestCase):
    def test_filter_of_the_largest_list_fits_the_kernel(self) -> None:
        bssids = {f"02:00:5e:00:00:{i:02x}" for i in range(SLOTS * PER_SLOT)}
        self.assertLessEqual(len(compile_filter(capture_filter(bssids))) // 8, 4096)
        # The longest expression: every BSSID on a radio of its own, each with its own hosts.
        apart = {f"02:00:5e:{i:02x}:00:01" for i in range(SLOTS * PER_SLOT)}
        self.assertLessEqual(len(compile_filter(capture_filter(apart))) // 8, 4096)
        self.assertEqual(len(compile_filter(NOTHING)) // 8, 4)

    def test_refused_expression(self) -> None:
        with self.assertRaises(FilterError):
            compile_filter("wlan addr9 nothing")

    def test_expression(self) -> None:
        self.assertEqual(capture_filter(set()), NOTHING)
        announcements = "wlan type mgt subtype beacon or wlan type mgt subtype probe-resp"
        self.assertEqual(
            capture_filter({AP_5, AP_24}),
            f"wlan addr1 {AP_5} or wlan addr2 {AP_5} or wlan addr3 {AP_5} or wlan addr1 {AP_24} or wlan addr2 {AP_24} or wlan addr3 {AP_24}"
            f" or (({announcements}) and ((wlan[16:4] = 0x02005e00 and wlan[20] = 0x00)))",
            "two BSSIDs of one radio share one host term",
        )


class Plan(unittest.TestCase):
    FREQUENCIES = (2412, 2437, 2462, 5180, 5240)
    DECLARED = frozenset({AP_5, AP_24})

    def test_nothing_declared_listens_nowhere(self) -> None:
        self.assertEqual(HopPlan(self.FREQUENCIES).cycle(0, frozenset(), {}), ((), False))

    def test_sweeps_until_found_then_focuses(self) -> None:
        plan = HopPlan(self.FREQUENCIES)
        self.assertEqual(plan.cycle(0, self.DECLARED, {}), (self.FREQUENCIES, True))
        plan.swept(10, self.DECLARED)
        heard = {AP_5: (5240, 9.0), AP_24: (2462, 8.0)}
        self.assertEqual(plan.cycle(20, self.DECLARED, heard), ((2462, 5240), False))

    def test_unheard_bssid_is_looked_for_again_later(self) -> None:
        plan = HopPlan(self.FREQUENCIES)
        plan.swept(10, self.DECLARED)
        heard = {AP_5: (5240, 9.0)}
        self.assertEqual(plan.cycle(20, self.DECLARED, heard), ((5240,), False))
        self.assertTrue(plan.cycle(10 + RETRY_UNHEARD_AFTER, self.DECLARED, {AP_5: (5240, 10 + RETRY_UNHEARD_AFTER)})[1])

    def test_silent_radio_triggers_a_search(self) -> None:
        plan = HopPlan(self.FREQUENCIES)
        plan.swept(0, self.DECLARED)
        heard = {AP_5: (5240, 1.0), AP_24: (2462, 1.0)}
        self.assertFalse(plan.cycle(STALE_AFTER, self.DECLARED, heard)[1])
        self.assertTrue(plan.cycle(RETRY_UNHEARD_AFTER, self.DECLARED, heard)[1])

    def test_full_sweep_every_six_hours(self) -> None:
        plan = HopPlan(self.FREQUENCIES)
        plan.swept(0, self.DECLARED)
        heard = {AP_5: (5240, FULL_SWEEP_EVERY), AP_24: (2462, FULL_SWEEP_EVERY)}
        self.assertTrue(plan.cycle(FULL_SWEEP_EVERY, self.DECLARED, heard)[1])

    def test_newly_declared_bssid_is_looked_for(self) -> None:
        plan = HopPlan(self.FREQUENCIES)
        plan.swept(0, frozenset({AP_5}))
        self.assertTrue(plan.cycle(5, self.DECLARED, {AP_5: (5240, 4.0)})[1])

    def test_a_followed_radio_keeps_the_card_on_its_frequency(self) -> None:
        plan = HopPlan(self.FREQUENCIES)
        heard = {AP_5: (5240, 100.0), AP_24: (2462, 100.0)}
        follow = frozenset({AP_5})
        self.assertEqual(plan.cycle(101, self.DECLARED, heard, follow), ((5240,), False), "the other radio is left aside")
        # Neither the six-hour sweep nor a declared BSSID nobody heard takes the card away from it.
        late = FULL_SWEEP_EVERY + 5
        self.assertEqual(plan.cycle(late, self.DECLARED, {AP_5: (5240, late - 1)}, follow), ((5240,), False))

    def test_a_followed_radio_that_falls_silent_is_searched_until_heard_again(self) -> None:
        plan = HopPlan(self.FREQUENCIES)
        follow = frozenset({AP_5})
        self.assertEqual(plan.cycle(0, self.DECLARED, {}, follow), (self.FREQUENCIES, True), "never heard: searched")
        heard = {AP_5: (5240, 100.0)}
        self.assertEqual(plan.cycle(100 + FOLLOW_LOST_AFTER - 1, self.DECLARED, heard, follow), ((5240,), False))
        self.assertEqual(plan.cycle(100 + FOLLOW_LOST_AFTER, self.DECLARED, heard, follow), (self.FREQUENCIES, True))
        plan.swept(140, self.DECLARED)
        self.assertEqual(plan.cycle(141, self.DECLARED, heard, follow), (self.FREQUENCIES, True), "a sweep that found nothing is followed by another")
        # Heard again on another channel: the card stays there.
        self.assertEqual(plan.cycle(151, self.DECLARED, {AP_5: (5180, 150.0)}, follow), ((5180,), False))

    def test_the_latest_beacon_of_a_radio_with_several_networks_decides(self) -> None:
        plan = HopPlan(self.FREQUENCIES)
        heard = {AP_5: (5180, 90.0), AP_24: (5240, 100.0)}
        self.assertEqual(plan.cycle(101, self.DECLARED, heard, frozenset({AP_5, AP_24})), ((5240,), False))
        self.assertEqual(plan.followed_frequency(101, {AP_5: (5745, 100.0)}, frozenset({AP_5})), None,
                         "a frequency the card cannot listen on is no place to stay")


if __name__ == "__main__":
    unittest.main()
