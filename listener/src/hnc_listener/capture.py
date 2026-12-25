"""Reading frames from the card in monitor mode.

A raw packet socket receives the radiotap frames of the interface. The kernel filter is
attached before the socket is bound to the interface and starts receiving, so that no frame
outside the declared BSSIDs is ever queued, and it is replaced in place when the declared list changes. A reader thread takes
what the socket holds about ten times a second, decodes each frame and hands what they say to the event loop in one go.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import select
import socket
import threading
from collections.abc import Callable

from .capture_filter import NOTHING, FilterError, capture_filter, compile_filter
from .frames import ClientFrame, RadioBeacon, decode_all

_LOGGER = logging.getLogger(__name__)
_ETH_P_ALL = 0x0003
# Linux socket option that attaches a classic BPF program (asm-generic/socket.h).
_SO_ATTACH_FILTER = 26
_SNAPLEN = 4096
# What the socket may hold between two readings. The host bounds what a program may ask with
# SO_RCVBUF (often far below this); SO_RCVBUFFORCE (asm-generic/socket.h) goes past that bound
# with the NET_ADMIN capability, which the listener holds to drive the card.
_RECEIVE_BUFFER = 4 * 1024 * 1024
_SO_RCVBUFFORCE = 33
# The pause between two readings, in seconds. Waking the reader and the event loop costs far
# more than decoding a frame: frames taken together cost several times less than one by one,
# and nothing the listener tells is a tenth of a second apart.
_GATHER = 0.1
# The frames decoded before they are handed over: a burst is taken in several parts, which
# follow each other without a pause.
_BATCH = 512
# How often an idle reader looks whether it is asked to stop, in milliseconds.
_IDLE_WAIT = 1000
# Linux packet socket statistics (linux/if_packet.h): frames received and frames dropped
# because the socket buffer was full, both counted since the option was last read.
_SOL_PACKET, _PACKET_STATISTICS = 263, 6

Event = ClientFrame | RadioBeacon


class CaptureError(RuntimeError):
    """The capture socket could not be opened or filtered."""


class _SockFprog(ctypes.Structure):
    _fields_ = [("len", ctypes.c_ushort), ("filter", ctypes.c_void_p)]


class Capture:
    """Frames of the declared BSSIDs, read on one interface."""

    def __init__(self, interface: str, deliver: Callable[[list[Event]], None]) -> None:
        self._interface = interface
        self._deliver = deliver
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._declared: frozenset[str] = frozenset()
        self.frames = 0
        self.decoded = 0
        self.failed = 0
        self._kernel_dropped = 0

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def open(self, declared: frozenset[str]) -> None:
        """Open the socket with the filter of ``declared`` and start reading.

        The socket is opened on protocol 0, which receives nothing, and only starts receiving
        once bound to the interface, after its filter is attached: a socket opened on every
        protocol would queue the frames of every interface (Ethernet included) until then.
        """
        sock = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, 0)
        try:
            self._widen(sock)
            self._attach(sock, declared)
            sock.bind((self._interface, _ETH_P_ALL))
            sock.setblocking(False)
        except (OSError, CaptureError, FilterError) as err:
            sock.close()
            raise CaptureError(f"the capture socket could not be opened ({type(err).__name__})") from None
        self._socket = sock
        self._stop.clear()
        self._thread = threading.Thread(target=self._read, name="capture", daemon=True)
        self._thread.start()

    def set_declared(self, declared: frozenset[str]) -> None:
        """Replace the filter on the open socket; the frames already queued are checked again."""
        if self._socket is None:
            self._declared = declared
            return
        self._attach(self._socket, declared)

    def dropped(self) -> int:
        """Frames the kernel dropped since the capture was first opened, because the reader could not keep up.

        The kernel counts them since the last reading: each call adds what it dropped since.
        A socket that cannot be asked adds nothing.
        """
        sock = self._socket
        if sock is not None:
            try:
                raw = sock.getsockopt(_SOL_PACKET, _PACKET_STATISTICS, 8)
            except OSError:
                raw = b""
            if len(raw) >= 8:
                self._kernel_dropped += int.from_bytes(raw[4:8], "little")
        return self._kernel_dropped

    def close(self) -> None:
        """Stop reading and close the socket."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None
        if self._socket is not None:
            self._socket.close()
            self._socket = None

    def _widen(self, sock: socket.socket) -> None:
        """Give the socket the room for the frames that arrive between two readings."""
        try:
            sock.setsockopt(socket.SOL_SOCKET, _SO_RCVBUFFORCE, _RECEIVE_BUFFER)
        except OSError:
            # Without the capability the host's own bound applies.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, _RECEIVE_BUFFER)
        _LOGGER.debug("Receive buffer: %d KiB", sock.getsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF) // 1024)

    def _attach(self, sock: socket.socket, declared: frozenset[str]) -> None:
        try:
            code = compile_filter(capture_filter(declared) if declared else NOTHING)
        except FilterError as err:
            raise CaptureError(str(err)) from None
        buffer = ctypes.create_string_buffer(code, len(code))
        program = _SockFprog(len(code) // 8, ctypes.cast(buffer, ctypes.c_void_p))
        try:
            sock.setsockopt(socket.SOL_SOCKET, _SO_ATTACH_FILTER, bytes(program))
        except OSError as err:
            raise CaptureError(f"the capture filter was refused ({type(err).__name__})") from None
        # The decoder checks every frame against the same list, which also covers the frames
        # queued under the former filter.
        self._declared = declared
        _LOGGER.debug("Kernel filter set: declared=%d instructions=%d", len(declared), len(code) // 8)

    def _read(self) -> None:
        sock = self._socket
        assert sock is not None
        waiting = select.poll()
        waiting.register(sock, select.POLLIN)
        while not self._stop.is_set():
            if not waiting.poll(_IDLE_WAIT):
                continue
            events: list[Event] = []
            stopped: OSError | None = None
            more = False
            try:
                more = self._gather(sock, events)
            except OSError as err:
                stopped = err
            # What was heard before the card went away is told all the same.
            if events:
                self._deliver(events)
            if stopped is not None:
                if not self._stop.is_set():
                    _LOGGER.error("The capture stopped: %s", type(stopped).__name__)
                return
            if not more:
                self._stop.wait(_GATHER)

    def _gather(self, sock: socket.socket, events: list[Event]) -> bool:
        """Decode the frames the socket holds into ``events``; whether some may be left."""
        for _ in range(_BATCH):
            try:
                data = sock.recv(_SNAPLEN)
            except BlockingIOError:
                return False
            self.frames += 1
            try:
                heard = decode_all(data, self._declared)
            except Exception as err:  # noqa: BLE001 - a frame the decoder did not foresee never stops the capture
                self.failed += 1
                if self.failed in (1, 100, 10_000):
                    _LOGGER.debug("Frames that could not be decoded: %d (last %s)", self.failed, type(err).__name__)
                continue
            self.decoded += len(heard)
            events.extend(heard)
        return True


def threadsafe(loop: asyncio.AbstractEventLoop, queue: asyncio.Queue[Event], dropped: list[int]) -> Callable[[list[Event]], None]:
    """A delivery callback for the reader thread that puts events on ``queue`` in ``loop``.

    The events of one reading wake the loop once. When the queue is full the events beyond it
    are dropped and counted in ``dropped[0]``.
    """

    def put(events: list[Event]) -> None:
        for event in events:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                dropped[0] += 1

    def deliver(events: list[Event]) -> None:
        loop.call_soon_threadsafe(put, events)

    return deliver
