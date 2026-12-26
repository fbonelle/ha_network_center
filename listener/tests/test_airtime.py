"""How long frames take, how busy a channel was, and an analysis of the channels from its command to its result."""

from __future__ import annotations

import asyncio
import ctypes
import ctypes.util
import json
import random
import socket
import struct
import threading
import unittest
from pathlib import Path
from unittest import mock

import jsonschema
from scapy.layers.dot11 import Dot11, RadioTap
from scapy.packet import raw

from hnc_listener import capture as capture_module
from hnc_listener import radio as radio_module
from hnc_listener import service as service_module
from hnc_listener.addresses import compact
from hnc_listener.airtime import AirtimeMeter, dsss_time, read, symbols_time
from hnc_listener.capture import Capture, CaptureError
from hnc_listener.capture_filter import HEADER_KEPT, analysis_filter
from hnc_listener.channels import survey_times
from hnc_listener.frames import ClientFrame
from hnc_listener.radio import Card, RadioError
from hnc_listener.service import _counted
from synthetic import AP_5, AP_24, CLIENT, CLIENT_2, DSSS_11, beacon, data, load
from test_contract import _Broker as _Kept
from test_contract import service
from test_hosted import _Header, _Program
from test_service import BASE

NEIGHBOUR, NEIGHBOUR_2, STRANGER = "02:00:77:00:01:01", "02:00:78:00:01:01", "02:00:79:00:01:01"
SCHEMA = json.loads((Path(__file__).parents[1] / "contract.schema.json").read_text(encoding="utf-8"))


def card_header(frequency: int = 5240, *, rate: int | None = 48, start: int | None = None, flags: int = 0x10, aggregate: int | None = None,
                ht: tuple[int, int, int] | None = None, vht: tuple[int, int] | None = None, he: tuple[int, int, int] | None = None,
                lsig: int | None = None, nothing: bool = False) -> bytes:
    """A radiotap header as Linux writes it, field by field in the order of their bits."""
    present, body = 0, b""

    def put(bit: int, align: int, value: bytes) -> None:
        nonlocal present, body
        present |= 1 << bit
        body += bytes(-(8 + len(body)) % align) + value

    if start is not None:
        put(0, 8, struct.pack("<Q", start))
    put(1, 1, bytes([flags]))
    if rate is not None:
        put(2, 1, bytes([rate]))
    put(3, 2, struct.pack("<HH", frequency, 0x0140))
    if ht is not None:
        put(19, 1, bytes(ht))
    if aggregate is not None:
        put(20, 4, struct.pack("<IHBB", aggregate, 0, 0, 0))
    if vht is not None:
        width, rates = vht
        put(21, 2, struct.pack("<HBB4sBBH", 0x44, 0x04, width, bytes([rates, 0, 0, 0]), 0, 0, 0))
    if he is not None:
        mcs, part_and_guard, streams = he
        put(23, 2, struct.pack("<6H", 0, 0, mcs << 8, 0, part_and_guard, streams))
    if nothing:
        put(26, 1, b"\0")
    if lsig is not None:
        put(27, 2, struct.pack("<HH", 0x0002, lsig << 4))
    return struct.pack("<BBHI", 0, 0, 8 + len(body), present) + body


def frame(kind: int, subtype: int, duration: int, *addresses: str, size: int = 0) -> bytes:
    """An 802.11 header with its Duration field, then ``size`` bytes in all."""
    head = bytes([kind << 2 | subtype << 4, 0]) + struct.pack("<H", duration) + b"".join(bytes.fromhex(compact(item)) for item in addresses)
    return head + bytes(max(size - len(head), 0))


def talk(start: int | None, sender: str, receiver: str, bssid: str, size: int = 1536, duration: int = 44, **card: object) -> bytes:
    return card_header(start=start, rate=108, **card) + frame(2, 8, duration, receiver, sender, bssid, size=size)  # type: ignore[arg-type]


def acknowledge(start: int | None, receiver: str) -> bytes:
    return card_header(start=start) + frame(1, 13, 0, receiver, size=14)


def meter(*frames: bytes, declared: frozenset[str] = frozenset({AP_5}), clients: frozenset[str] = frozenset()) -> AirtimeMeter:
    found = AirtimeMeter(declared, clients)
    for item in frames:
        found.add(item, len(item))
    return found


def shares(found: AirtimeMeter, listened: float = 1000.0, frequency: int = 5240) -> tuple[int | None, int | None]:
    occupancy = found.occupancy(frequency, listened)
    return occupancy.heard, occupancy.own


class Times(unittest.TestCase):
    """The times are those of the standard, for transmissions whose length is known."""

    def airtime(self, size: int, **card: object) -> float:
        taken = read(card_header(**card) + bytes([0x88]) + bytes(size - 1), 0 + len(card_header(**card)) + size)  # type: ignore[arg-type]
        assert taken is not None
        return round(taken.airtime, 1)

    def test_the_older_rates(self) -> None:
        self.assertEqual(self.airtime(14, rate=48), 28, "an acknowledgement at 24 Mbit/s")
        self.assertEqual(self.airtime(1536, rate=108), 248, "at 54 Mbit/s")
        self.assertEqual(self.airtime(1536, rate=108, frequency=2437), 254, "with the silence that follows on 2.4 GHz")
        self.assertEqual(self.airtime(100, rate=2, frequency=2437), 992, "at 1 Mbit/s, the long preamble")
        self.assertEqual(self.airtime(110, rate=11, frequency=2437, flags=0x12), 96 + 160, "at 5.5 Mbit/s, the short one")
        self.assertEqual((dsss_time(100, 2, True), dsss_time(100, 22, False)), (992, 192 + 73), "1 Mbit/s has no short preamble")

    def test_a_length_without_its_check_sequence_counts_the_four_bytes_it_had(self) -> None:
        self.assertEqual(self.airtime(1532, rate=108, flags=0), self.airtime(1536, rate=108))

    def test_the_wide_rates_are_those_of_the_standard(self) -> None:
        # The rate of a long transmission, preamble aside, in Mbit/s; it lasts a whole number of symbols.
        for card, expected in (({"ht": (0x07, 0x00, 7)}, 65), ({"ht": (0x07, 0x05, 15)}, 300), ({"vht": (4, 0x92)}, 866.7), ({"vht": (0, 0x81)}, 86.7),
                               ({"he": (11, 2, 2)}, 1201), ({"he": (7, 0 | 1 << 4, 1)}, 81.3), ({"he": (9, 4 | 2 << 4, 1)}, 10)):
            with self.subTest(card=card):
                short, long = self.airtime(10_000, rate=None, **card), self.airtime(510_000, rate=None, **card)
                self.assertAlmostEqual(500_000 * 8 / (long - short), expected, delta=expected / 100)

    def test_the_length_the_older_preamble_announces_is_the_whole_transmission(self) -> None:
        self.assertEqual(self.airtime(1000, rate=None, he=(11, 2, 2), lsig=297), 20 + 4 * 100)

    def test_a_rate_that_cannot_be_read_counts_the_preamble_alone(self) -> None:
        for card in ({"rate": 0}, {"rate": None}, {"rate": None, "ht": (0x07, 0, 77)}, {"rate": None, "ht": (0, 0, 7)}, {"rate": None, "vht": (9, 0x92)},
                     {"rate": None, "vht": (4, 0xF2)}, {"rate": None, "he": (15, 2, 2)}, {"rate": None, "he": (11, 12, 2)}, {"rate": None, "he": (11, 3 << 4, 2)}):
            with self.subTest(card=card):
                self.assertEqual(self.airtime(1500, **card), 20)
        self.assertEqual(symbols_time(0, 48, 20), 24)

    def test_what_is_no_frame_takes_nothing(self) -> None:
        good = talk(0, CLIENT, AP_5, AP_5)
        for broken in (b"", good[:7], b"\1" + good[1:], good[:12], struct.pack("<BBHI", 0, 0, 8, 1 << 31), struct.pack("<BBHI", 0, 0, 8, 0) + bytes(40),
                       card_header(900) + bytes(40), card_header(nothing=True) + bytes(40), struct.pack("<BBHI", 0, 0, 9, 1 << 3) + bytes(40)):
            self.assertIsNone(read(broken, len(broken)))
        self.assertIsNone(read(good, 5), "a length shorter than the header of the card")

    def test_a_damaged_frame_took_the_channel_and_says_nothing_else(self) -> None:
        taken = read(damaged := talk(0, CLIENT, AP_5, AP_5, flags=0x50), len(damaged))
        assert taken is not None
        self.assertEqual((taken.airtime, taken.reserved, taken.stations, taken.announces), (248, 0, (), None))

    def test_whatever_is_received_never_fails(self) -> None:
        chance = random.Random(20261225)
        models = [talk(0, CLIENT, AP_5, AP_5), acknowledge(5, AP_5), beacon(NEIGHBOUR, 2462, DSSS_11, load(3, 100)),
                  card_header(rate=None, he=(11, 2, 2), lsig=40, aggregate=4) + bytes(60)]
        found = meter()
        for _ in range(8000):
            changed = bytearray(chance.choice(models))
            for _ in range(chance.randrange(1, 6)):
                changed[chance.randrange(len(changed))] = chance.randrange(256)
            found.add(bytes(changed[:chance.randrange(len(changed) + 1)]), chance.randrange(5000))
        for frequency in found._channels:
            occupancy = found.occupancy(frequency, 1e6)
            assert occupancy.heard is not None and occupancy.own is not None
            self.assertTrue(0 <= occupancy.own <= occupancy.heard <= 100)

    def test_the_header_is_read_as_another_implementation_writes_it(self) -> None:
        packet = raw(RadioTap(present="TSFT+Flags+Rate+Channel", mac_timestamp=77, Flags="FCS", Rate=54, ChannelFrequency=5240, ChannelFlags=0x0140)
                     / Dot11(type=2, subtype=8, FCfield=1, ID=44, addr1=AP_5, addr2=CLIENT, addr3=AP_5) / bytes(1512))
        taken = read(packet, len(packet))
        assert taken is not None
        self.assertEqual((taken.frequency, taken.start, taken.stations), (5240, 77, (AP_5, CLIENT, AP_5)))


class Occupancies(unittest.TestCase):
    def test_a_frame_and_the_answer_it_reserves_count_once(self) -> None:
        # 248 microseconds, then 44 reserved: a silence of 16 and an acknowledgement of 28.
        self.assertEqual(shares(meter(talk(0, CLIENT, AP_5, AP_5))), (29, 29))
        self.assertEqual(shares(meter(talk(0, CLIENT, AP_5, AP_5), acknowledge(264, CLIENT))), (29, 29))
        self.assertEqual(shares(meter(talk(0, CLIENT, AP_5, AP_5), talk(500, CLIENT, AP_5, AP_5))), (58, 58))

    def test_a_card_that_dates_no_frame_adds_them_one_after_the_other(self) -> None:
        undated = meter(talk(None, CLIENT, AP_5, AP_5), acknowledge(None, CLIENT), talk(None, NEIGHBOUR, STRANGER, NEIGHBOUR))
        self.assertEqual(shares(undated), (57, 29))

    def test_the_frames_of_one_aggregate_follow_each_other(self) -> None:
        parts = [talk(1000, CLIENT, AP_5, AP_5, duration=0, aggregate=9) for _ in range(3)]
        self.assertEqual(shares(meter(*parts)), (74, 74))
        self.assertEqual(shares(meter(*parts, talk(1000 + 744, CLIENT, AP_5, AP_5, duration=0, aggregate=10))), (99, 99))

    def test_a_time_given_back_was_not_taken(self) -> None:
        reserving = card_header(start=0) + frame(1, 11, 900, AP_5, CLIENT, size=20)
        given_back = card_header(start=100) + frame(1, 14, 0, AP_5, CLIENT, size=20)
        self.assertEqual(shares(meter(reserving)), (93, 93))
        self.assertEqual(shares(meter(reserving, given_back)), (13, 13))
        self.assertEqual(shares(meter(given_back)), (3, 3), "nothing was reserved before it")

    def test_a_number_that_is_no_time_reserves_nothing(self) -> None:
        asleep = card_header(start=0) + frame(1, 10, 0xC001, AP_5, CLIENT, size=20)
        self.assertEqual(shares(meter(asleep)), (3, 3), "the field holds an association number")

    def test_a_clock_that_starts_again_is_followed(self) -> None:
        self.assertEqual(shares(meter(talk(9_000_000, CLIENT, AP_5, AP_5), talk(5, CLIENT, AP_5, AP_5))), (58, 58))

    def test_what_is_ours_is_told_from_the_rest(self) -> None:
        # The client is learnt from its frame: the acknowledgement that names it alone is ours too.
        found = meter(talk(0, CLIENT_2, AP_5, AP_5, duration=0), acknowledge(400, CLIENT_2), talk(600, STRANGER, NEIGHBOUR, NEIGHBOUR, duration=0))
        self.assertEqual(shares(found), (52, 28))
        self.assertEqual(shares(meter(acknowledge(0, CLIENT), clients=frozenset({CLIENT}))), (3, 3), "a client known before the analysis")
        self.assertEqual(shares(meter(acknowledge(0, CLIENT))), (3, 0))

    def test_a_channel_is_never_more_than_full_and_one_not_heard_is_empty(self) -> None:
        self.assertEqual(shares(meter(talk(0, CLIENT, AP_5, AP_5, duration=32_000))), (100, 100))
        self.assertEqual(shares(meter(), frequency=2412), (0, 0))
        self.assertEqual(shares(meter(), listened=0), (None, None))

    def test_a_network_is_counted_on_the_channel_it_names(self) -> None:
        frames = [beacon(NEIGHBOUR, 2462, DSSS_11, load(3, 128)), beacon(NEIGHBOUR, 2462, DSSS_11, load(3, 51)), beacon(NEIGHBOUR_2, 2462, DSSS_11),
                  beacon(NEIGHBOUR_2, 2457, DSSS_11), beacon(NEIGHBOUR, 5240), beacon(AP_24, 2462, DSSS_11, load(1, 255)),
                  beacon("06:00:5e:00:00:42", 2462, DSSS_11)]
        found = meter(*frames, declared=frozenset({AP_24}))
        heard = found.occupancy(2462, 1000.0, counted=64)
        self.assertEqual((heard.networks, heard.announced, heard.counted), (2, 100, 64), "another network of a declared radio is no neighbour")
        self.assertEqual(found.occupancy(2457, 1000.0).networks, 0, "heard beside its channel")
        self.assertEqual((found.occupancy(5240, 1000.0).networks, found.occupancy(5240, 1000.0).announced), (1, None))


@unittest.skipUnless(ctypes.util.find_library("pcap"), "libpcap is not installed")
class Kernel(unittest.TestCase):
    """The filter of an analysis, run by libpcap itself."""

    def kept(self, declared: frozenset[str], packet: bytes) -> int:
        lib = ctypes.CDLL(ctypes.util.find_library("pcap"))
        lib.pcap_offline_filter.restype = ctypes.c_int
        lib.pcap_offline_filter.argtypes = [ctypes.POINTER(_Program), ctypes.POINTER(_Header), ctypes.c_char_p]
        code = ctypes.create_string_buffer(analysis_filter(declared))
        program = _Program(len(code.raw) // 8, ctypes.cast(code, ctypes.c_void_p))
        return min(int(lib.pcap_offline_filter(ctypes.byref(program), ctypes.byref(_Header(0, 0, len(packet), len(packet))), packet)), len(packet))

    def test_what_the_others_send_is_cut_after_its_addresses(self) -> None:
        for declared in (frozenset({AP_5, AP_24}), frozenset[str]()):
            for card in ({}, {"start": 5, "aggregate": 3}):
                private = card_header(**card) + frame(2, 8, 44, NEIGHBOUR, STRANGER, NEIGHBOUR, size=900)  # type: ignore[arg-type]
                self.assertEqual(self.kept(declared, private), len(card_header(**card)) + HEADER_KEPT)  # type: ignore[arg-type]
                taken, whole = read(private[:self.kept(declared, private)], len(private)), read(private, len(private))
                self.assertEqual(taken, whole, "all the analysis reads stands in what is kept")
            announced = beacon(NEIGHBOUR, 5240)
            self.assertEqual(self.kept(declared, announced), len(announced), "a beacon stays whole")
            self.assertEqual(self.kept(declared, b"\0\0"), 0)

    def test_what_the_declared_radios_exchange_stays_whole(self) -> None:
        exchanged = data(AP_5, CLIENT, AP_5, to_ds=True, from_ds=False)
        self.assertEqual(self.kept(frozenset({AP_5}), exchanged), len(exchanged))

    def test_the_longest_list_stays_under_the_limit_of_the_kernel(self) -> None:
        declared = frozenset(f"02:00:{n:02x}:00:00:01" for n in range(76))
        self.assertLessEqual(len(analysis_filter(declared)) // 8, 4096)


class Reading(unittest.TestCase):
    def setUp(self) -> None:
        self.heard: list[object] = []
        self.capture = Capture("wl0", self.heard.extend)
        self.card, ours = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(self.card.close)
        ours.setblocking(False)
        self.capture._socket, self.capture._declared = ours, frozenset({AP_5})
        self.addCleanup(self.capture.close)

    def test_the_clients_stay_followed_while_every_frame_is_counted(self) -> None:
        counter = AirtimeMeter(frozenset({AP_5}))
        with mock.patch.object(self.capture, "_attach") as attach:
            self.capture.measure(counter)
            self.assertIs(self.capture._meter, counter)
            for item in (talk(0, NEIGHBOUR, STRANGER, NEIGHBOUR), data(AP_5, CLIENT, AP_5, to_ds=True, from_ds=False)):
                self.card.send(item)
            events: list[object] = []
            self.capture._gather(self.capture._socket, events)  # type: ignore[arg-type]
            self.assertEqual((counter.frames, self.capture.frames, len(events)), (2, 1, 1))
            self.capture.measure(None)
            self.assertIsNone(self.capture._meter)
            self.assertEqual(attach.call_count, 2, "the filter of the declared radios is back")

    def test_a_filter_that_is_refused_changes_nothing(self) -> None:
        with mock.patch.object(self.capture, "_attach", side_effect=CaptureError("refused")), self.assertRaises(CaptureError):
            self.capture.measure(AirtimeMeter(frozenset()))
        self.assertIsNone(self.capture._meter)
        closed = Capture("wl0", self.heard.extend)
        closed.measure(None)
        with self.assertRaises(CaptureError):
            closed.measure(AirtimeMeter(frozenset()))

    def test_a_capture_that_cannot_go_back_to_the_declared_radios_is_closed(self) -> None:
        with mock.patch.object(self.capture, "_attach", side_effect=[None, CaptureError("refused")]):
            self.capture.measure(AirtimeMeter(frozenset()))
            with self.assertRaises(CaptureError):
                self.capture.measure(None)
        self.assertEqual((self.capture._meter, self.capture._socket, self.capture.running), (None, None, False), "nothing of the others is read any more")

    def test_the_length_on_the_air_comes_with_a_frame_that_was_cut(self) -> None:
        aux = struct.pack("=5I", 0, 1500, 60, 0, 0)

        class Sock:
            def recvmsg(self, size: int, room: int) -> tuple[bytes, list[tuple[int, int, bytes]], int, object]:
                return b"x" * 60, [(1, 2, b""), (263, 8, aux)], 0, None

        self.assertEqual(capture_module._receive(Sock()), (b"x" * 60, 1500))  # type: ignore[arg-type]

    @unittest.skipUnless(threading.active_count() and hasattr(socket, "AF_PACKET"), "no packet socket")
    def test_a_real_packet_socket_says_the_length_a_filter_cut(self) -> None:
        try:
            receiver = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0)
        except PermissionError:
            self.skipTest("a packet socket needs a capability")
        with receiver, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sender:
            # Every frame of the loopback, cut to 20 bytes.
            code = ctypes.create_string_buffer(struct.pack("=HBBI", 0x06, 0, 0, 20), 8)
            receiver.setsockopt(socket.SOL_SOCKET, 26, bytes(capture_module._SockFprog(1, ctypes.cast(code, ctypes.c_void_p))))
            receiver.setsockopt(263, 8, 1)
            receiver.bind(("lo", 3))
            receiver.settimeout(3)
            sender.sendto(bytes(400), ("127.0.0.1", 9))
            kept, length = capture_module._receive(receiver)
        self.assertEqual((len(kept), length), (20, 14 + 20 + 8 + 400))


class Counters(unittest.IsolatedAsyncioTestCase):
    PRINTED = ("Survey data from wl0\n\tfrequency:\t\t\t2412 MHz\n\tnoise:\t\t\t\t-95 dBm\n"
               "Survey data from wl0\n\tfrequency:\t\t\t2437 MHz [in use]\n\tnoise:\t\t\t\t-92 dBm\n\tchannel active time:\t\t5000 ms\n"
               "\tchannel busy time:\t\t1500 ms\n\tchannel receive time:\t\t1200 ms\n")

    def test_the_counters_of_a_card_are_those_of_the_channel_asked(self) -> None:
        self.assertEqual(survey_times(self.PRINTED, 2437), (5000, 1500))
        self.assertIsNone(survey_times(self.PRINTED, 2412), "a card that does not count it")
        self.assertIsNone(survey_times("", 2437))
        self.assertIsNone(survey_times("\tfrequency: ? MHz\n\tchannel active time: many ms\n", 2437))

    async def test_a_card_that_cannot_be_asked_counts_nothing(self) -> None:
        with mock.patch.object(radio_module, "_run", mock.AsyncMock(return_value=self.PRINTED)) as run:
            self.assertEqual(await Card("wl0").survey(2437), (5000, 1500))
            self.assertEqual(run.await_args.args[1:], ("iw", "dev", "wl0", "survey", "dump"))  # type: ignore[union-attr]
            run.side_effect = RadioError("survey: iw failed with status 95")
            self.assertIsNone(await Card("wl0").survey(2437))

    def test_the_share_is_that_of_the_listening(self) -> None:
        self.assertEqual(_counted((5000, 1500), (8000, 3000), 3.0), 50)
        self.assertEqual(_counted((9000, 1500), (3000, 300), 3.0), 10, "a card that counts from each change of channel")
        self.assertIsNone(_counted((5000, 1500), (5200, 1600), 3.0), "counters that did not follow")
        self.assertEqual(_counted(None, (3000, 9000), 3.0), 100)
        self.assertIsNone(_counted(None, None, 3.0))


class Analysis(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.broker, self.now = _Kept(), [1000.0]
        self.service, self.capture = service(self.broker, self.now)
        self.meters: list[AirtimeMeter | None] = []
        self.capture.measure = self.meters.append  # type: ignore[attr-defined]
        self.card = self.service._card
        self.card.survey = mock.AsyncMock(return_value=None)  # type: ignore[method-assign]
        for name in ("_ANALYSIS_DWELL", "_ANALYSIS_SHORTEST"):
            patched = mock.patch.object(service_module, name, 0.01)
            patched.start()
            self.addCleanup(patched.stop)
        patched = mock.patch.object(service_module, "_ANALYSIS_REST", 0.0)
        patched.start()
        self.addCleanup(patched.stop)

    def told(self) -> list[dict[str, object]]:
        found = [json.loads(payload) for topic, payload in self.broker.published if topic == f"{BASE}/analysis"]
        for payload in found:
            jsonschema.validate(payload, {"$defs": SCHEMA["$defs"], "$ref": "#/$defs/analysis"})
        return found

    async def test_every_channel_is_listened_to_then_told(self) -> None:
        await self.service._set_slot(1, "02005e000001")
        tuned = self.card.tuned  # type: ignore[attr-defined]
        with mock.patch.object(self.card, "tune", side_effect=self._tune_and_hear) as tune:
            self.service._ask_analysis("start")
            self.assertTrue(self.service._analysis_asked and self.service._hop_wake.is_set())
            self.service._ask_analysis("start")
            await self.service._analyse()
        self.assertEqual([call.args for call in tune.await_args_list], [(2412,), (5240,)], "each channel on 20 MHz")
        running, done = self.told()
        self.assertEqual((running["state"], running["channels"], done["state"]), ("running", [], "done"))
        channels = done["channels"]
        assert isinstance(channels, list)
        self.assertEqual([(item["band"], item["channel"], item["networks"]) for item in channels], [("2.4", 1, 0), ("5", 48, 1)])
        self.assertGreater(channels[1]["heard"], channels[1]["own"])
        self.assertEqual((self.meters[-1], self.service._analysis_asked, tuned), (None, False, []))
        for address in (NEIGHBOUR, STRANGER, AP_5, CLIENT):
            self.assertNotIn(compact(address), json.dumps(self.told()).replace(":", ""), "nothing names anybody")

    async def _tune_and_hear(self, frequency: int, *_wide: object) -> None:
        if frequency == 5240 and (counter := self.meters[-1]) is not None:
            for item in (talk(0, CLIENT, AP_5, AP_5, duration=0), talk(400, NEIGHBOUR, STRANGER, NEIGHBOUR, duration=4000), beacon(NEIGHBOUR, 5240)):
                counter.add(item, len(item))

    async def test_a_channel_the_card_refuses_is_left_out(self) -> None:
        async def tune(frequency: int, *_wide: object) -> None:
            if frequency == 2412:
                raise RadioError("refused")

        with mock.patch.object(self.card, "tune", side_effect=tune), self.assertLogs("hnc_listener.service", "WARNING"):
            await self.service._analyse()
        self.assertEqual([item["channel"] for item in self.told()[-1]["channels"]], [48])  # type: ignore[attr-defined]

    async def test_an_analysis_that_cannot_run_ends_and_the_listener_goes_on(self) -> None:
        with mock.patch.object(self.card, "tune", side_effect=RadioError("refused")), self.assertLogs("hnc_listener.service", "WARNING"):
            await self.service._analyse()
        self.assertEqual((self.told()[-1]["state"], self.meters[-1]), ("failed", None))
        # Every channel refused is left out: nothing is left to listen to.
        with self.assertLogs("hnc_listener.service", "WARNING"):
            await self.service._analyse()
        self.assertEqual(self.told()[-1]["state"], "failed")

        def refuse(_meter: object) -> None:
            raise CaptureError("the capture filter was refused")

        self.service._failed_until.clear()
        self.capture.measure = refuse  # type: ignore[attr-defined]
        with self.assertLogs("hnc_listener.service", "WARNING"):
            await self.service._analyse()
        self.assertEqual((self.told()[-1]["state"], self.service._analysis_asked), ("failed", False))

    async def test_a_capture_that_stops_on_the_way_gives_no_free_channel(self) -> None:
        for again in (False, True):
            self.capture.running, self.capture.openings = True, 1  # type: ignore[misc]

            async def stop(frequency: int, *_wide: object, again: bool = again) -> None:
                if frequency == 5240:
                    # Stopped while the second channel is listened to, then opened again by the service or not.
                    self.capture.running, self.capture.openings = again, 1 + again  # type: ignore[misc]

            with self.subTest(again=again), mock.patch.object(self.card, "tune", side_effect=stop), self.assertLogs("hnc_listener.service", "WARNING") as logs:
                await self.service._analyse()
            self.assertEqual((self.told()[-1]["state"], self.told()[-1]["channels"], self.meters[-1]), ("failed", [], None))
            self.assertIn("the capture stopped", logs.output[0])

    async def test_a_card_that_counts_is_believed(self) -> None:
        self.card.survey = mock.AsyncMock(side_effect=[(0, 0), (1000, 350), None, None])  # type: ignore[method-assign]
        await self.service._analyse()
        self.assertEqual([item["counted"] for item in self.told()[-1]["channels"]], [35, None])  # type: ignore[attr-defined]

    async def test_a_command_it_does_not_know_starts_nothing(self) -> None:
        with self.assertLogs("hnc_listener.service", "WARNING"):
            self.service._ask_analysis("stop")
        self.assertFalse(self.service._analysis_asked)

    async def test_the_analysis_is_announced_with_the_listener_and_starts_as_not_run(self) -> None:
        await self.service._announce_all()
        self.assertEqual(self.told()[-1], {"contract": 1, "state": "idle", "started": None, "started_ts": None, "finished": None, "finished_ts": None,
                                           "dwell_ms": 0, "expected_s": 0, "channels": []})
        config = json.loads(self.broker.last(f"homeassistant/sensor/hnc_listener_{BASE.rsplit('/', 1)[1]}/analysis/config") or "{}")
        self.assertEqual((config["options"], config["json_attributes_topic"]), (["idle", "running", "done", "failed"], f"{BASE}/analysis"))

    async def test_the_plan_runs_it_between_two_passes_and_goes_on(self) -> None:
        await self.service._set_slot(1, "02005e000001")
        ran = asyncio.Event()

        async def analyse() -> None:
            self.service._analysis_asked = False
            ran.set()

        with mock.patch.object(self.service, "_analyse", analyse), mock.patch.object(service_module, "_SWEEP_DWELL", 0.001):
            loop = asyncio.create_task(self.service._hop_loop())
            await asyncio.sleep(0.02)
            self.service._ask_analysis("start")
            await asyncio.wait_for(ran.wait(), 2)
            before = len(self.card.tuned)  # type: ignore[attr-defined]
            await asyncio.sleep(0.05)
            loop.cancel()
        self.assertGreater(len(self.card.tuned), before)  # type: ignore[attr-defined]
        self.assertEqual(ClientFrame(CLIENT, AP_5, 5240, None).client, CLIENT)


if __name__ == "__main__":
    unittest.main()
