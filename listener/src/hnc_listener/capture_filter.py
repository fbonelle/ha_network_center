"""The kernel filter that keeps only the frames of the declared BSSIDs.

The expression is compiled by libpcap (BSD licence, loaded with ctypes) for the radiotap link
type, as tcpdump does, and attached to the capture socket: a frame none of whose first three
addresses is a declared BSSID never reaches the listener. 76 BSSIDs (the most the slots hold)
compile to about 2,000 BPF instructions, under the kernel's limit of 4,096.
"""

from __future__ import annotations

import ctypes
import ctypes.util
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


class FilterError(RuntimeError):
    """libpcap is missing or refused the expression."""


class _BpfProgram(ctypes.Structure):
    _fields_ = [("bf_len", ctypes.c_uint), ("bf_insns", ctypes.c_void_p)]


def capture_filter(bssids: Iterable[str]) -> str:
    """A libpcap expression keeping the frames whose addr1, addr2 or addr3 is a BSSID."""
    terms = [f"wlan addr{n} {mac}" for mac in sorted(set(bssids)) for n in (1, 2, 3)]
    return " or ".join(terms) if terms else NOTHING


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
