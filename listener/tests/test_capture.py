"""The frames are taken together a few times a second: none is lost, and the listener is woken by the clock."""

from __future__ import annotations

import asyncio
import errno
import socket
import threading
import time
import unittest
from collections.abc import Callable
from unittest import mock

from hnc_listener import capture as capture_module
from hnc_listener.capture import Capture, Event, threadsafe
from hnc_listener.frames import ClientFrame, RadioBeacon
from synthetic import AP_5, BROADCAST, CLIENT, CLIENT_2, OTHER_AP, beacon, data

DECLARED = frozenset({AP_5})
BEACON = beacon(AP_5, 5240)
TALKS = data(AP_5, CLIENT, AP_5, to_ds=True, from_ds=False)
ANOTHER_TALKS = data(AP_5, CLIENT_2, AP_5, to_ds=True, from_ds=False)
NOT_OURS = data(OTHER_AP, CLIENT, OTHER_AP, to_ds=True, from_ds=False)


def _until(condition: Callable[[], bool], what: str) -> None:
    limit = time.monotonic() + 5
    while not condition():
        if time.monotonic() > limit:
            raise AssertionError("never happened: " + what)
        time.sleep(0.005)


class _Reading(unittest.TestCase):
    """A capture whose socket is one end of a pair: the test sends the frames the card would hear."""

    def setUp(self) -> None:
        self.readings: list[list[Event]] = []
        self.capture = Capture("wl0", self.readings.append)
        self.card, ours = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM)
        self.addCleanup(self.card.close)
        ours.setblocking(False)
        self.capture._socket, self.capture._declared = ours, DECLARED
        self.addCleanup(self.capture.close)

    def read(self) -> None:
        thread = threading.Thread(target=self.capture._read, daemon=True)
        self.capture._thread = thread
        thread.start()

    def heard(self) -> list[Event]:
        return [event for reading in self.readings for event in reading]


class Together(_Reading):
    def test_what_the_card_holds_is_handed_over_in_one_go(self) -> None:
        for frame in (BEACON, TALKS, NOT_OURS, ANOTHER_TALKS):
            self.card.send(frame)
        self.read()
        _until(lambda: bool(self.readings), "a reading")
        self.assertEqual(len(self.readings), 1, "one reading for the four frames")
        first, second, third = self.readings[0]
        self.assertIsInstance(first, RadioBeacon)
        self.assertEqual([event.client for event in (second, third) if isinstance(event, ClientFrame)], [CLIENT, CLIENT_2], "in their order")
        self.assertEqual((self.capture.frames, self.capture.decoded, self.capture.failed), (4, 3, 0))

    def test_a_steady_traffic_wakes_the_listener_a_few_times_a_second(self) -> None:
        self.read()
        started = time.monotonic()
        for _ in range(100):
            self.card.send(TALKS)
            time.sleep(0.005)
        _until(lambda: self.capture.frames == 100, "every frame read")
        _until(lambda: len(self.heard()) == 100, "every frame told")
        elapsed = time.monotonic() - started
        self.assertLessEqual(len(self.readings), elapsed / capture_module._GATHER + 2, "woken by the clock, not by each frame")

    def test_a_burst_is_taken_in_parts_that_follow_each_other_without_a_pause(self) -> None:
        with mock.patch.object(capture_module, "_BATCH", 3), mock.patch.object(capture_module, "_GATHER", 30.0):
            for _ in range(8):
                self.card.send(TALKS)
            self.read()
            _until(lambda: len(self.heard()) == 8, "the whole burst, long before the pause ends")
            self.assertEqual([len(reading) for reading in self.readings], [3, 3, 2])
            # The pause that follows does not hold a stop.
            started = time.monotonic()
            self.capture.close()
            self.assertLess(time.monotonic() - started, 2)
        self.assertFalse(self.capture.running)

    def test_a_reading_that_says_nothing_of_the_declared_radios_wakes_nobody(self) -> None:
        self.card.send(NOT_OURS)
        self.read()
        _until(lambda: self.capture.frames == 1, "the frame")
        self.card.send(TALKS)
        _until(lambda: bool(self.readings), "the next reading")
        self.assertEqual([len(reading) for reading in self.readings], [1])

    def test_a_frame_the_decoder_did_not_foresee_leaves_the_others(self) -> None:
        decode = capture_module.decode_all
        with mock.patch.object(capture_module, "decode_all", side_effect=lambda frame, declared: decode(frame, declared) if frame != b"?" else 1 // 0):
            for frame in (TALKS, b"?", BEACON):
                self.card.send(frame)
            self.read()
            _until(lambda: len(self.heard()) == 2, "the two others")
        self.assertEqual((self.capture.frames, self.capture.decoded, self.capture.failed), (3, 2, 1))
        self.assertTrue(self.capture.running)

    def test_a_card_that_goes_away_ends_the_reading_after_what_was_heard(self) -> None:
        class Gone:
            """A socket whose interface goes down once its frames are read."""

            def __init__(self, inner: socket.socket) -> None:
                self._inner = inner

            def fileno(self) -> int:
                return self._inner.fileno()

            def close(self) -> None:
                self._inner.close()

            def recv(self, size: int) -> bytes:
                try:
                    return self._inner.recv(size)
                except BlockingIOError:
                    raise OSError(errno.ENETDOWN, "wl0 is down") from None

        assert self.capture._socket is not None
        self.capture._socket = Gone(self.capture._socket)  # type: ignore[assignment]
        self.card.send(TALKS)
        with self.assertLogs("hnc_listener.capture", "ERROR") as logs:
            self.read()
            _until(lambda: not self.capture.running, "the end of the reading")
        self.assertEqual(len(self.heard()), 1, "the frame heard before is told")
        self.assertEqual(logs.output, ["ERROR:hnc_listener.capture:The capture stopped: OSError"], "never the text of the error")


class HandedOver(unittest.IsolatedAsyncioTestCase):
    async def test_the_events_of_a_reading_wake_the_loop_once_and_those_beyond_the_queue_are_counted(self) -> None:
        loop, dropped = asyncio.get_running_loop(), [0]
        queue: asyncio.Queue[Event] = asyncio.Queue(2)
        deliver = threadsafe(loop, queue, dropped)
        events: list[Event] = [ClientFrame(CLIENT, AP_5, 5240, rssi) for rssi in (-50, -51, -52)]
        with mock.patch.object(loop, "call_soon_threadsafe", wraps=loop.call_soon_threadsafe) as wake:
            await asyncio.to_thread(deliver, events)
            await asyncio.sleep(0)
            self.assertEqual(sum(1 for call in wake.call_args_list if call.args[1:] == (events,)), 1)
        self.assertEqual([queue.get_nowait(), queue.get_nowait()], events[:2])
        self.assertEqual(dropped, [1])


class Room(unittest.TestCase):
    """The socket is asked for the room a burst needs between two readings."""

    def asked(self, refuse: bool) -> list[tuple[int, int, int]]:
        found: list[tuple[int, int, int]] = []

        def setsockopt(level: int, option: int, value: int) -> None:
            if refuse and option == capture_module._SO_RCVBUFFORCE:
                raise PermissionError(errno.EPERM, "Operation not permitted")
            found.append((level, option, value))

        sock = mock.Mock(setsockopt=setsockopt, getsockopt=mock.Mock(return_value=425_984))
        Capture("wl0", lambda events: None)._widen(sock)
        return found

    def test_the_bound_of_the_host_is_passed_with_the_capability_and_kept_without_it(self) -> None:
        wanted = capture_module._RECEIVE_BUFFER
        self.assertEqual(self.asked(refuse=False), [(socket.SOL_SOCKET, capture_module._SO_RCVBUFFORCE, wanted)])
        self.assertEqual(self.asked(refuse=True), [(socket.SOL_SOCKET, socket.SO_RCVBUF, wanted)])


class OnAnInterface(unittest.TestCase):
    """The real packet socket and its kernel filter, on the loopback interface, where the machine allows it."""

    def test_a_burst_between_two_readings_loses_nothing_and_the_filter_keeps_the_declared_radios(self) -> None:
        try:
            sender = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0)
        except PermissionError:
            self.skipTest("a packet socket needs the NET_RAW capability")
        self.addCleanup(sender.close)
        sender.bind(("lo", 0))
        readings: list[list[Event]] = []
        capture = Capture("lo", readings.append)
        capture.open(DECLARED)
        self.addCleanup(capture.close)
        # The loopback interface hands each frame twice to a packet socket: as sent, then as received.
        for _ in range(500):
            sender.send(TALKS)
            sender.send(NOT_OURS)
        _until(lambda: sum(map(len, readings)) == 1_000, "every frame of the declared radio")
        self.assertEqual((capture.frames, capture.failed, capture.dropped()), (1_000, 0, 0), "nothing else passed the filter, nothing was lost")
        capture.set_declared(frozenset({OTHER_AP}))
        sender.send(beacon(AP_5, 5240))
        sender.send(data(BROADCAST, OTHER_AP, CLIENT_2, to_ds=False, from_ds=True))
        sender.send(NOT_OURS)
        _until(lambda: any(isinstance(event, ClientFrame) and event.bssid == OTHER_AP for reading in readings for event in reading),
               "the radio declared since")


if __name__ == "__main__":
    unittest.main()
