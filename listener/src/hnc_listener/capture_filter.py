"""The kernel filter that keeps only the frames of the declared BSSIDs.

The expression is compiled by libpcap (BSD licence, loaded with ctypes) for the radiotap link
type, as tcpdump does, and attached to the capture socket: a frame none of whose first three
addresses is a declared BSSID never reaches the listener, with one exception. A declared
network that a radio hosts without a beacon of its own (Multiple BSSID) is announced by the
beacon of another BSSID of that radio, which differs from it by its last octet only: beacons
and probe responses of a BSSID that shares its first five octets with a declared one pass
too, and the decoder keeps of them the declared networks they host, nothing else. 76 BSSIDs
(the most the slots hold) stay under the kernel's limit of 4,096 BPF instructions.

An analysis of the channels counts the time every frame takes, whoever sent it. Its filter lets
the others through as well, cut by the kernel after the header of the card and the addresses:
what they carry never reaches the listener. Beacons and probe responses, which every radio
sends in clear to everyone, stay whole, for the channel and the load they announce.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import struct
from collections.abc import Iterable
from functools import cache

# A frame always has a length: this expression keeps nothing, used while no BSSID is declared.
NOTHING = "len < 1"
# libpcap link type of 802.11 frames behind a radiotap header.
DLT_IEEE802_11_RADIO = 127
# The kernel refuses a classic BPF program longer than this.
BPF_MAXINSNS = 4096
_SNAPLEN = 65_535
_NETMASK_UNKNOWN = 0xFFFFFFFF


# A classic BPF instruction: operation, two jumps, one operand, in the byte order of the machine.
_INSTRUCTION = struct.Struct("=HBBI")
_RETURN, _JUMP = 0x06, 0x05
# What an analysis keeps of a frame that is not declared, after the header of the card: the
# control and duration fields, then three addresses.
HEADER_KEPT = 22
# The length of the header of the card stands at its bytes 2 and 3, the lowest one first. These
# instructions add ``HEADER_KEPT`` to it and return the sum: the kernel cuts the frame there.
_KEEP_HEADERS = ((0x30, 0, 0, 3), (0x64, 0, 0, 8), (0x07, 0, 0, 0), (0x30, 0, 0, 2), (0x4C, 0, 0, 0), (0x04, 0, 0, HEADER_KEPT), (0x16, 0, 0, 0))


class FilterError(RuntimeError):
    """libpcap is missing or refused the expression."""


class _BpfProgram(ctypes.Structure):
    _fields_ = [("bf_len", ctypes.c_uint), ("bf_insns", ctypes.c_void_p)]


# The beacons and probe responses, by which a radio announces itself and the networks it hosts.
_ANNOUNCEMENTS = "wlan type mgt subtype beacon or wlan type mgt subtype probe-resp"


def capture_filter(bssids: Iterable[str]) -> str:
    """A libpcap expression keeping the frames of the BSSIDs.

    A frame whose addr1, addr2 or addr3 is a BSSID, and a beacon or probe response whose
    BSSID (addr3, at offset 16 of the 802.11 header) has the first five octets of one.
    """
    macs = sorted(set(bssids))
    if not macs:
        return NOTHING
    terms = [f"wlan addr{n} {mac}" for mac in macs for n in (1, 2, 3)]
    radios = sorted({mac.replace(":", "")[:10] for mac in macs})
    hosts = " or ".join(f"(wlan[16:4] = 0x{radio[:8]} and wlan[20] = 0x{radio[8:]})" for radio in radios)
    return f"{' or '.join(terms)} or (({_ANNOUNCEMENTS}) and ({hosts}))"


@cache
def _libpcap() -> ctypes.CDLL:
    name = ctypes.util.find_library("pcap") or "libpcap.so.0.8"
    try:
        lib = ctypes.CDLL(name)
    except OSError:
        raise FilterError("libpcap cannot be loaded") from None
    lib.pcap_open_dead.restype = ctypes.c_void_p
    lib.pcap_open_dead.argtypes = [ctypes.c_int, ctypes.c_int]
    lib.pcap_compile.restype = ctypes.c_int
    lib.pcap_compile.argtypes = [ctypes.c_void_p, ctypes.POINTER(_BpfProgram), ctypes.c_char_p, ctypes.c_int, ctypes.c_uint32]
    lib.pcap_freecode.restype = None
    lib.pcap_freecode.argtypes = [ctypes.POINTER(_BpfProgram)]
    lib.pcap_close.restype = None
    lib.pcap_close.argtypes = [ctypes.c_void_p]
    return lib


def compile_filter(expression: str) -> bytes:
    """The BPF instructions of ``expression`` for radiotap frames, 8 bytes each, as the kernel takes them."""
    lib = _libpcap()
    handle = lib.pcap_open_dead(DLT_IEEE802_11_RADIO, _SNAPLEN)
    if not handle:
        raise FilterError("libpcap could not open a compiler")
    program = _BpfProgram()
    try:
        if lib.pcap_compile(handle, ctypes.byref(program), expression.encode("ascii"), 1, _NETMASK_UNKNOWN) != 0:
            raise FilterError("libpcap refused the capture filter")
        try:
            if program.bf_len > BPF_MAXINSNS:
                raise FilterError("the capture filter is longer than the kernel accepts")
            return ctypes.string_at(program.bf_insns, program.bf_len * 8)
        finally:
            lib.pcap_freecode(ctypes.byref(program))
    finally:
        lib.pcap_close(handle)


def analysis_filter(bssids: Iterable[str]) -> bytes:
    """The BPF instructions of an analysis: the declared frames and the announcements whole, the headers of all the others.

    A program ends where it refuses a frame by returning zero: each of these ends jumps instead
    to a last part that keeps the headers.
    """
    declared = capture_filter(bssids)
    whole = _ANNOUNCEMENTS if declared == NOTHING else f"{declared} or ({_ANNOUNCEMENTS})"
    program = [list(item) for item in _INSTRUCTION.iter_unpack(compile_filter(whole))]
    for place, item in enumerate(program):
        if item[0] == _RETURN and item[3] == 0:
            item[:] = [_JUMP, 0, 0, len(program) - place - 1]
    program += [list(item) for item in _KEEP_HEADERS]
    if len(program) > BPF_MAXINSNS:
        raise FilterError("the filter of the analysis is longer than the kernel accepts")
    return b"".join(_INSTRUCTION.pack(*item) for item in program)
