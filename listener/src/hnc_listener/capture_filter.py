"""The kernel filter that keeps only the frames of the declared BSSIDs.

The expression is compiled by libpcap (BSD licence, loaded with ctypes) for the radiotap link
type, as tcpdump does, and attached to the capture socket: a frame none of whose first three
addresses is a declared BSSID never reaches the listener, with one exception. A declared
network that a radio hosts without a beacon of its own (Multiple BSSID) is announced by the
beacon of another BSSID of that radio, which differs from it by its last octet only: beacons
and probe responses of a BSSID that shares its first five octets with a declared one pass
too, and the decoder keeps of them the declared networks they host, nothing else. 76 BSSIDs
(the most the slots hold) stay under the kernel's limit of 4,096 BPF instructions.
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
