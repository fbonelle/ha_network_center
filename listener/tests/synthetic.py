"""Synthetic frames and addresses for the tests: locally administered MAC addresses and
invented network names only.

Frames are built with Scapy, in the test image only: the listener reads them with its own
decoder, so each test also checks that decoder against an independent implementation."""

from __future__ import annotations

from scapy.layers.dot11 import Dot11, Dot11Beacon, Dot11Elt, Dot11QoS, RadioTap
from scapy.packet import Packet, raw

AP_5 = "02:00:5e:00:00:01"
AP_24 = "02:00:5e:00:00:02"
AP_6 = "02:00:5e:00:00:03"
OTHER_AP = "02:00:5e:00:00:09"
CLIENT = "02:00:5e:10:00:01"
CLIENT_2 = "02:00:5e:10:00:02"
BROADCAST = "ff:ff:ff:ff:ff:ff"
SSID = "Exemple"


def _radiotap(frequency: int, signal: int | None) -> Packet:
    if signal is None:
        return RadioTap(present="Flags+Channel", ChannelFrequency=frequency, ChannelFlags=0x0140)
    return RadioTap(present="Flags+Channel+dBm_AntSignal", ChannelFrequency=frequency, ChannelFlags=0x0140, dBm_AntSignal=signal)


def reparse(packet: Packet) -> bytes:
    """The bytes the capture reads."""
    return raw(packet)


def data(addr1: str, addr2: str, addr3: str, *, to_ds: bool, from_ds: bool, frequency: int = 5240, signal: int | None = -52) -> bytes:
    """A QoS data frame with the given addresses and direction bits."""
    flags = (0x1 if to_ds else 0) | (0x2 if from_ds else 0)
    frame = _radiotap(frequency, signal) / Dot11(type=2, subtype=8, FCfield=flags, addr1=addr1, addr2=addr2, addr3=addr3) / Dot11QoS()
    return reparse(frame / (b"\x00" * 24))


def management(subtype: int, addr1: str, addr2: str, addr3: str, frequency: int = 5240) -> bytes:
    """A management frame (authentication 11, action 13, probe request 4...)."""
    return reparse(_radiotap(frequency, -60) / Dot11(type=0, subtype=subtype, addr1=addr1, addr2=addr2, addr3=addr3) / (b"\x00" * 6))


def beacon(bssid: str, frequency: int, *elements: Packet, ssid: bytes = SSID.encode()) -> bytes:
    """A beacon of ``bssid`` carrying its network name and ``elements``."""
    frame = (
        _radiotap(frequency, -40)
        / Dot11(type=0, subtype=8, addr1=BROADCAST, addr2=bssid, addr3=bssid)
        / Dot11Beacon(cap=0x1111)
        / Dot11Elt(ID=0, info=ssid)
    )
    for element in elements:
        frame = frame / element
    return reparse(frame)


# Operation elements written byte by byte, as an access point sends them.
DSSS_11 = Dot11Elt(ID=3, info=bytes([11]))
HT_20 = Dot11Elt(ID=61, info=bytes([48, 0x00]) + bytes(20))
HT_40 = Dot11Elt(ID=61, info=bytes([48, 0x05]) + bytes(20))
VHT_80 = Dot11Elt(ID=192, info=bytes([1, 42, 0, 0, 0]))
VHT_160 = Dot11Elt(ID=192, info=bytes([1, 42, 50, 0, 0]))
HE = Dot11Elt(ID=255, info=bytes([36, 0, 0, 0, 0, 0, 0]))
EHT_320 = Dot11Elt(ID=255, info=bytes([106, 0x01, 0, 0, 0, 0, 4, 15, 0]))


def he_6ghz(primary: int, width_code: int, *, vht: bool = False, co_hosted: bool = False, cut: int = 0) -> Packet:
    """The HE Operation element of a 6 GHz radio, with its 6 GHz Operation Information.

    The parameters set bit 17 (that information is present) and, on request, bits 14 and 15,
    whose optional fields come before it. ``cut`` removes bytes from the end.
    """
    parameters = (1 << 17) | (1 << 14 if vht else 0) | (1 << 15 if co_hosted else 0)
    body = parameters.to_bytes(3, "little") + bytes(3) + (bytes(3) if vht else b"") + (bytes(1) if co_hosted else b"")
    body += bytes([primary, width_code, primary + 2, 0, 0])
    return Dot11Elt(ID=255, info=bytes([36]) + (body[:-cut] if cut else body))
