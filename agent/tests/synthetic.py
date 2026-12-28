"""Synthetic frames and addresses for the tests: locally administered MAC addresses and
invented network names only.

Frames are built with Scapy, in the test image only: the listener reads them with its own
decoder, so each test also checks that decoder against an independent implementation."""

from __future__ import annotations

from hnc_agent.wifi.frames import ClientFrame
from hnc_agent.wifi.tracker import Tracker
from scapy.layers.dot11 import (
    AKMSuite,
    Dot11,
    Dot11AssoReq,
    Dot11Beacon,
    Dot11Elt,
    Dot11EltMicrosoftWPA,
    Dot11EltRSN,
    Dot11QoS,
    Dot11ReassoReq,
    RadioTap,
    RSNCipherSuite,
)
from scapy.packet import Packet, raw

AP_5 = "02:00:5e:00:00:01"
AP_24 = "02:00:5e:00:00:02"
AP_6 = "02:00:5e:00:00:03"
OTHER_AP = "02:00:5e:00:00:09"
CLIENT = "02:00:5e:10:00:01"
CLIENT_2 = "02:00:5e:10:00:02"
BROADCAST = "ff:ff:ff:ff:ff:ff"
SSID = "Exemple"


def heard_once(tracker: Tracker, *clients: str, at: float) -> Tracker:
    """The tracker once it heard one frame of each of these addresses: the next one makes them clients."""
    for client in clients:
        tracker.client_frame(ClientFrame(client, min(tracker.declared), 5240, None), at)
    return tracker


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


def beacon(bssid: str, frequency: int, *elements: Packet, ssid: bytes = SSID.encode(), cap: int = 0x0001,
           signal: int | None = -40) -> bytes:
    """A beacon of ``bssid`` carrying its network name and ``elements``.

    ``cap`` is the capability field as the standard numbers its bits (bit 4: encrypted).
    Scapy holds that field as the two bytes of the frame read the other way round.
    """
    frame = (
        _radiotap(frequency, signal)
        / Dot11(type=0, subtype=8, addr1=BROADCAST, addr2=bssid, addr3=bssid)
        / Dot11Beacon(cap=((cap & 0xFF) << 8) | (cap >> 8))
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


# Capability field of a beacon: an infrastructure network; encrypted; measuring for its clients.
CAP_OPEN, CAP_PRIVACY, CAP_RADIO_MEASUREMENT = 0x0001, 0x0011, 0x1000


def rsn(*suites: int) -> Packet:
    """An RSN element listing the given key management suites (00-0F-AC:n), built by Scapy."""
    return Dot11EltRSN(
        group_cipher_suite=RSNCipherSuite(cipher=4),
        pairwise_cipher_suites=[RSNCipherSuite(cipher=4)],
        akm_suites=[AKMSuite(suite=suite) for suite in suites],
    )


# The vendor element of the first WPA, and another vendor element a beacon carries beside it.
WPA = Dot11EltMicrosoftWPA()
WMM = Dot11Elt(ID=221, info=bytes([0x00, 0x50, 0xF2, 0x02, 0x01, 0x01]) + bytes(18))
# BSS Load: 14 clients, a channel busy 200/255 of the time (78 %), admission capacity.
BSS_LOAD = Dot11Elt(ID=11, info=bytes([14, 0, 200, 0, 0]))
# Aids to roaming: radio measurement capabilities (802.11k), extended capabilities with bit
# 19 set (802.11v), and a mobility domain (802.11r).
RRM = Dot11Elt(ID=70, info=bytes(5))
EXTENDED_BSS_TRANSITION = Dot11Elt(ID=127, info=bytes([0, 0, 0x08, 0, 0, 0, 0, 0]))
MOBILITY_DOMAIN = Dot11Elt(ID=54, info=bytes([0x34, 0x12, 0x01]))


def load(stations: int, busy: int) -> Packet:
    """A BSS Load element: ``stations`` clients and a channel busy ``busy``/255 of the time."""
    return Dot11Elt(ID=11, info=stations.to_bytes(2, "little") + bytes([busy, 0, 0]))


# What a client announces when it asks to join: one capabilities element per Wi-Fi generation,
# and the operating classes it supports (the class in use first).
HT_CAPABILITIES = Dot11Elt(ID=45, info=bytes(26))
VHT_CAPABILITIES = Dot11Elt(ID=191, info=bytes(12))
HE_CAPABILITIES = Dot11Elt(ID=255, info=bytes([35]) + bytes(21))
HE_6GHZ_CAPABILITIES = Dot11Elt(ID=255, info=bytes([59, 0, 0]))
EHT_CAPABILITIES = Dot11Elt(ID=255, info=bytes([108]) + bytes(11))


def operating_classes(*classes: int) -> Packet:
    """A Supported Operating Classes element: the class in use, then the classes supported."""
    return Dot11Elt(ID=59, info=bytes(classes))


def association(client: str, bssid: str, *elements: Packet, again: bool = False, frequency: int = 5240) -> bytes:
    """A client's request to join ``bssid``; ``again`` makes it a reassociation request, which names its current access point."""
    request = Dot11ReassoReq(current_AP=OTHER_AP) if again else Dot11AssoReq()
    frame = _radiotap(frequency, -55) / Dot11(type=0, subtype=2 if again else 0, addr1=bssid, addr2=client, addr3=bssid) / request
    for element in (Dot11Elt(ID=0, info=SSID.encode()), *elements):
        frame = frame / element
    return reparse(frame)
