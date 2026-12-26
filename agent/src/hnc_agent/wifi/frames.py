"""What one captured frame says: a client heard with a declared BSSID, or a declared radio.

Only headers are read, with the standard library: the radiotap header (frequency, received
signal, frame check flags), the 802.11 header (type, direction bits, addresses) and the
information elements of beacons and probe responses. The body of data frames is encrypted
and never looked at. A truncated or malformed frame says nothing.

References: radiotap (https://www.radiotap.org), IEEE 802.11-2020 §9.2 to §9.4 (§9.4.1.4 for
the capability field, §9.4.2.24 for the RSN element, §9.4.2.27 for the BSS Load element,
§9.4.2.26 for the extended capabilities), 802.11ax §9.4.2.249 for the HE Operation element
and its 6 GHz Operation Information, and 802.11be §9.4.2.321 for the EHT Operation element.
"""

from __future__ import annotations

import struct
from collections.abc import Iterator
from dataclasses import dataclass, replace

from .addresses import is_unicast
from .channels import band_of, channel_of, frequency_of

# Radiotap fields read, by bit of the first presence word: (alignment, size).
_RT_TSFT, _RT_FLAGS, _RT_RATE, _RT_CHANNEL, _RT_FHSS, _RT_SIGNAL = range(6)
_RT_LAYOUT = {_RT_TSFT: (8, 8), _RT_FLAGS: (1, 1), _RT_RATE: (1, 1), _RT_CHANNEL: (2, 4), _RT_FHSS: (2, 2), _RT_SIGNAL: (1, 1)}
_RT_EXTENDED = 1 << 31
# Radiotap flags: the frame ends with its 4-byte check sequence; that check failed.
_FLAG_FCS, _FLAG_BAD_FCS = 0x10, 0x40

_MANAGEMENT, _DATA = 0, 2
_PROBE_RESPONSE, _BEACON = 5, 8
# A client that asks to join announces what it can do. Its request starts with the capability
# field and the listen interval; a reassociation request adds the address of its current access point.
_ASSOCIATION_FIXED = {0: 4, 2: 10}
# The answer of an access point to a client that asked to join (association and reassociation
# responses): capability (2 bytes), then the status, 0 when the client was accepted. It is the
# only management frame that shows a client joined to the BSS. A request, an authentication
# or an action frame only shows a station that tries or passes by (one the access point
# refuses sends them too), a probe request a device that knows the network, and
# deauthentication or disassociation a client leaving: none of them makes a client present.
_ASSOCIATION_RESPONSES = frozenset({1, 3})
_STATUS_ACCEPTED = 0
_TO_DS, _FROM_DS, _ORDER = 0x01, 0x02, 0x80
_HEADER = 24
# Timestamp, beacon interval and capabilities precede the elements of a beacon.
_BEACON_FIXED = 12

# A network name is at most 32 bytes long (IEEE 802.11-2020 §9.4.2.2); the element could hold 255.
_SSID_LONGEST = 32
_EID_SSID, _EID_DSSS, _EID_HT_OPERATION, _EID_VHT_OPERATION, _EID_EXTENSION = 0, 3, 61, 192, 255
_EID_BSS_LOAD, _EID_RSN, _EID_MOBILITY_DOMAIN, _EID_RRM_CAPABILITIES = 11, 48, 54, 70
_EID_EXTENDED_CAPABILITIES, _EID_VENDOR = 127, 221
# The capabilities a client announces, one element per Wi-Fi generation, and the operating
# classes it supports, which name its bands.
_EID_HT_CAPABILITIES, _EID_OPERATING_CLASSES, _EID_VHT_CAPABILITIES = 45, 59, 191
_EXT_HE_CAPABILITIES, _EXT_HE_6GHZ_CAPABILITIES, _EXT_EHT_CAPABILITIES = 35, 59, 108
# The bands a listener names, and the global operating classes of each (IEEE 802.11-2020,
# table E-4). Class 130 also marks the end of the list in that element and is left out: a
# client that supports 5 GHz lists other 5 GHz classes.
BANDS = ("2.4", "5", "6")
_CLASS_BANDS = {**dict.fromkeys(range(81, 85), "2.4"), **dict.fromkeys(range(115, 130), "5"), **dict.fromkeys(range(131, 138), "6")}
# The Wi-Fi generations, oldest first.
STANDARDS = ("wifi4", "wifi5", "wifi6", "wifi6e", "wifi7")
# Capability field of a beacon: the network is encrypted; the radio measures for its clients.
_CAP_PRIVACY, _CAP_RADIO_MEASUREMENT = 1 << 4, 1 << 12
# Extended capabilities: bit 19 announces BSS transition management (802.11v).
_EXT_BSS_TRANSITION = 19
# The vendor element of the first WPA (Microsoft OUI, type 1), before the RSN element existed.
_VENDOR_WPA = bytes([0x00, 0x50, 0xF2, 0x01])
_RSN_OUI = bytes([0x00, 0x0F, 0xAC])
# Key management suites of the RSN element (00-0F-AC:n), by the protection they give.
_AKM_ENTERPRISE = frozenset({1, 3, 5, 11, 12, 13})
_AKM_PSK = frozenset({2, 4, 6, 19, 20})
_AKM_SAE = frozenset({8, 9, 24, 25})
_AKM_OWE = 18
# How a network is protected, from none to the newest: open, encrypted without a password
# (OWE), WEP, the first WPA, WPA and WPA2 together, WPA2, WPA2 and WPA3 together, WPA3, and a
# sign-in per user (802.1X).
SECURITIES = ("open", "owe", "wep", "wpa", "wpa_wpa2", "wpa2", "wpa2_wpa3", "wpa3", "enterprise")
# The aids to roaming a radio announces: neighbour reports (802.11k), BSS transition
# management (802.11v) and fast transition (802.11r).
ROAMING = ("k", "v", "r")
_EXT_HE_OPERATION, _EXT_EHT_OPERATION = 36, 106
# A radio about to change channel (radar on its channel, a better one chosen) says where it
# goes in its beacons until it does: the Channel Switch Announcement (mode, new channel,
# count) and its extended form (mode, operating class, new channel, count).
_EID_CHANNEL_SWITCH, _EID_EXTENDED_CHANNEL_SWITCH = 37, 60
# Multiple BSSID: one beacon for several networks of a radio. The element holds the profiles
# of the networks that do not beacon themselves; a profile starts with its capability element
# and names its place with its index element, and may list what it does not inherit.
_EID_MULTIPLE_BSSID, _EID_NONTRANSMITTED_CAPABILITY, _EID_MULTIPLE_BSSID_INDEX = 71, 83, 85
_SUB_NONTRANSMITTED_PROFILE, _EXT_NON_INHERITANCE = 0, 56
# What a hosted network never takes from the beacon that hosts it: the other network's name,
# and the profiles themselves.
_NEVER_INHERITED = frozenset({_EID_SSID, _EID_MULTIPLE_BSSID})
# The Multi-Link element of Wi-Fi 7 (IEEE 802.11be), an extension element.
_EXT_MULTI_LINK = 107
# EHT Operation channel width codes, in MHz.
_EHT_WIDTHS = {0: 20, 1: 40, 2: 80, 3: 160, 4: 320}
# HE Operation: the parameters (3 bytes), the BSS colour (1) and the basic MCS set (2) come
# first; bits of the parameters then say which optional fields follow, in this order.
_HE_FIXED = 6
_HE_VHT_INFORMATION, _HE_CO_HOSTED, _HE_6GHZ_INFORMATION = 1 << 14, 1 << 15, 1 << 17
# 6 GHz Operation Information channel width codes (bits 0-1 of its control byte), in MHz.
_6GHZ_WIDTHS = {0: 20, 1: 40, 2: 80, 3: 160}


@dataclass(frozen=True, slots=True)
class ClientFrame:
    """A frame between a client and a declared BSSID.

    A client that asks to join (an association or reassociation request) says what it can
    do: ``standard`` is the newest Wi-Fi generation whose capabilities it announces, and
    ``bands`` the bands of the operating classes it lists, in the order of ``BANDS``. Any
    other frame, and a request that says neither, leaves both empty.

    ``rssi`` is the signal of a frame the client itself transmitted, None for a frame the
    access point sent to it: that one was received with the access point's signal.
    """

    client: str
    bssid: str
    frequency: int
    rssi: int | None
    standard: str | None = None
    bands: tuple[str, ...] = ()
    # False for a request to join: it says what the station can do, and does not make it
    # present. The access point's answer, or the first data frame, does.
    present: bool = True
    # The address the network knows a multi-link (Wi-Fi 7) client by, when its request to join
    # names one that differs from the address it sent the request from; None otherwise.
    mld: str | None = None


@dataclass(frozen=True, slots=True)
class RadioBeacon:
    """What a declared radio announces in a beacon or a probe response.

    ``security`` is how the network is protected (one of ``SECURITIES``), ``roaming`` the aids
    to roaming the radio announces (among ``ROAMING``), and ``stations`` and ``utilization``
    the load it announces about itself (associated clients, and the share of time its channel
    is busy, in percent), both None for a radio that announces no load. ``rssi`` is the signal
    the listener received the frame with, in dBm, when its card reports one.
    """

    bssid: str
    frequency: int
    ssid: str | None
    channel: int | None
    channel_width: int | None
    standard: str | None
    security: str | None = None
    roaming: tuple[str, ...] = ()
    stations: int | None = None
    utilization: int | None = None
    rssi: int | None = None
    # The frequency (MHz) the radio announces it is about to move to, None when it announces none.
    switch_to: int | None = None


def decode(data: bytes, declared: frozenset[str]) -> ClientFrame | RadioBeacon | None:
    """The first thing a radiotap frame says about the declared BSSIDs, or None when it says nothing usable."""
    return next(iter(decode_all(data, declared)), None)


def decode_all(data: bytes, declared: frozenset[str]) -> tuple[ClientFrame | RadioBeacon, ...]:
    """Everything a radiotap frame says about the declared BSSIDs.

    One frame says one thing, except a beacon of a radio that uses Multiple BSSID: it speaks
    for the BSSID that sent it and for each network it hosts, the declared ones being told.
    """
    found = _decode(data, declared)
    if found is None:
        return ()
    return found if isinstance(found, tuple) else (found,)


def _decode(data: bytes, declared: frozenset[str]) -> ClientFrame | RadioBeacon | tuple[RadioBeacon, ...] | None:
    radiotap = _radiotap(data)
    if radiotap is None:
        return None
    start, frequency, rssi, has_fcs = radiotap
    if band_of(frequency) is None:
        # A frequency outside the three bands is no Wi-Fi channel the contract can name.
        return None
    frame = data[start:-4] if has_fcs else data[start:]
    if len(frame) < _HEADER:
        return None
    control, flags = frame[0], frame[1]
    kind, subtype = (control >> 2) & 0x3, (control >> 4) & 0xF
    addr1, addr2, addr3 = _mac(frame, 4), _mac(frame, 10), _mac(frame, 16)
    if kind == _MANAGEMENT and subtype in (_BEACON, _PROBE_RESPONSE):
        body = _HEADER + (4 if flags & _ORDER else 0) + _BEACON_FIXED
        if len(frame) < body:
            return None
        elements = _elements(frame[body:])
        itself = addr3 in declared
        if not itself and _EID_MULTIPLE_BSSID not in elements:
            return None
        capability = struct.unpack_from("<H", frame, body - 2)[0]
        # Of the beacon of a BSSID that is not declared, only the declared networks it hosts are kept.
        return (
            *((_radio(elements, addr3, frequency, capability, rssi),) if itself else ()),
            *_hosted(frame[body:], elements, frame[16:22], declared, frequency, rssi),
        )
    start = _HEADER + (4 if flags & _ORDER else 0)
    if kind == _MANAGEMENT and subtype in _ASSOCIATION_RESPONSES and (
            len(frame) < start + 4 or struct.unpack_from("<H", frame, start + 2)[0] != _STATUS_ACCEPTED):
        # A client the access point refused, or an answer cut short: nobody joined.
        return None
    pair = _client_and_bssid(kind, subtype, flags, addr1, addr2, addr3, declared)
    if pair is None:
        return None
    # The signal is the client's only for a frame the client transmitted.
    own = rssi if pair[0] == addr2 else None
    if kind == _MANAGEMENT and subtype in _ASSOCIATION_FIXED:
        if pair[0] != addr2:
            return None
        # The client's own request: what follows its fixed fields says what it can do.
        elements = _elements(frame[start + _ASSOCIATION_FIXED[subtype]:])
        standard, bands = _client_capabilities(elements, band_of(frequency))
        return ClientFrame(pair[0], pair[1], frequency, own, standard, bands, present=False,
                           mld=_mld_address(elements, pair[0], declared))
    return ClientFrame(pair[0], pair[1], frequency, own)


def _radiotap(data: bytes) -> tuple[int, int, int | None, bool] | None:
    """Where the 802.11 frame starts, its frequency, its signal and whether it ends with a check sequence."""
    if len(data) < 8 or data[0] != 0:
        return None
    length = struct.unpack_from("<H", data, 2)[0]
    if length < 8 or length > len(data):
        return None
    # Every presence word comes before the fields; only the first one's fields are read.
    present = struct.unpack_from("<I", data, 4)[0]
    offset, word = 8, present
    while word & _RT_EXTENDED:
        if offset + 4 > length:
            return None
        word = struct.unpack_from("<I", data, offset)[0]
        offset += 4
    frequency = flags = 0
    rssi: int | None = None
    for bit in range(_RT_SIGNAL + 1):
        if not present & (1 << bit):
            continue
        align, size = _RT_LAYOUT[bit]
        offset = (offset + align - 1) & ~(align - 1)
        if offset + size > length:
            return None
        if bit == _RT_FLAGS:
            flags = data[offset]
        elif bit == _RT_CHANNEL:
            frequency = struct.unpack_from("<H", data, offset)[0]
        elif bit == _RT_SIGNAL:
            # A signal is received below 0 dBm; a card that writes more wrote no signal.
            signal = struct.unpack_from("<b", data, offset)[0]
            rssi = signal if signal <= 0 else None
        offset += size
    if not frequency or flags & _FLAG_BAD_FCS:
        return None
    return length, frequency, rssi, bool(flags & _FLAG_FCS)


def _mac(frame: bytes, offset: int) -> str:
    return frame[offset:offset + 6].hex(":")


def _client_and_bssid(
    kind: int, subtype: int, flags: int, addr1: str, addr2: str, addr3: str, declared: frozenset[str]
) -> tuple[str, str] | None:
    """The client and the declared BSSID a data frame, or a request to join and its answer, is exchanged between."""
    to_ds, from_ds = bool(flags & _TO_DS), bool(flags & _FROM_DS)
    if kind == _DATA:
        if to_ds and not from_ds:
            # Client to access point: the receiver is the BSSID, the transmitter the client.
            bssid, client = addr1, addr2
        elif from_ds and not to_ds:
            # Access point to client.
            bssid, client = addr2, addr1
        elif not to_ds and not from_ds:
            # Within the BSS (direct link): addr3 names the BSSID.
            bssid, client = addr3, addr2 if addr2 != addr3 else addr1
        else:
            # Four addresses: a frame between two access points (mesh backhaul, WDS).
            return None
    elif kind == _MANAGEMENT and (subtype in _ASSOCIATION_FIXED or subtype in _ASSOCIATION_RESPONSES):
        # A request to join and its answer: addr3 names the BSSID.
        bssid, client = addr3, addr2 if addr2 != addr3 else addr1
    else:
        # Control frames carry too few addresses to tell the BSS.
        return None
    if bssid not in declared or client == bssid or client in declared or not is_unicast(client):
        return None
    return client, bssid


def _walk(body: bytes) -> Iterator[tuple[int, bytes]]:
    """Each element of ``body`` in order, as its identifier and its value; a truncated one ends the walk."""
    offset = 0
    while offset + 2 <= len(body):
        size = body[offset + 1]
        value = body[offset + 2:offset + 2 + size]
        if len(value) < size:
            return
        yield body[offset], value
        offset += 2 + size


def _elements(body: bytes) -> dict[int, bytes]:
    """The information elements of a beacon body; an extension element is keyed 256 + its extension id.

    A beacon carries several vendor elements: only the one of the first WPA is kept, under
    the vendor element's own identifier.
    """
    found: dict[int, bytes] = {}
    for element, value in _walk(body):
        if element == _EID_EXTENSION and value:
            found.setdefault(256 + value[0], value[1:])
        elif element == _EID_VENDOR:
            if value.startswith(_VENDOR_WPA):
                found.setdefault(element, value)
        else:
            found.setdefault(element, value)
    return found


def _client_capabilities(elements: dict[int, bytes], band: str | None) -> tuple[str | None, tuple[str, ...]]:
    """The newest Wi-Fi generation a client announces capabilities for, and the bands of its operating classes.

    A client announces on a band only what exists there (no VHT capabilities on 2.4 GHz):
    what one request says is a lower bound, which the tracker keeps the best of. The HE
    generation reads as Wi-Fi 6E once the client says it works on 6 GHz.
    """
    classes = elements.get(_EID_OPERATING_CLASSES, b"")
    # The first byte is the class in use; the list ends at a zero, which starts another form.
    listed = classes[:classes.index(0)] if 0 in classes else classes
    found = {_CLASS_BANDS[value] for value in listed if value in _CLASS_BANDS}
    bands = tuple(name for name in BANDS if name in found)
    six = band == "6" or "6" in found or 256 + _EXT_HE_6GHZ_CAPABILITIES in elements
    if 256 + _EXT_EHT_CAPABILITIES in elements:
        return "wifi7", bands
    if 256 + _EXT_HE_CAPABILITIES in elements:
        return ("wifi6e" if six else "wifi6"), bands
    if _EID_VHT_CAPABILITIES in elements:
        return "wifi5", bands
    if _EID_HT_CAPABILITIES in elements:
        return "wifi4", bands
    return None, bands


def _akm_suites(rsn: bytes) -> frozenset[int] | None:
    """The key management suites an RSN element lists, or None when it cannot be read.

    Version (2 bytes), group cipher (4), pairwise cipher count (2) and list (4 each), then
    the key management count (2) and list (4 each). An element that stops before the key
    management list leaves the defaults of the standard, 802.1X: such an element is not
    sent by a household access point, and says nothing here.
    """
    if len(rsn) < 8:
        return None
    offset = 6 + 2 + 4 * struct.unpack_from("<H", rsn, 6)[0]
    if offset + 2 > len(rsn):
        return None
    count = struct.unpack_from("<H", rsn, offset)[0]
    offset += 2
    if count == 0 or offset + 4 * count > len(rsn):
        return None
    suites = (rsn[offset + 4 * n:offset + 4 * n + 4] for n in range(count))
    return frozenset(suite[3] for suite in suites if suite[:3] == _RSN_OUI)


def _security(elements: dict[int, bytes], capability: int) -> str | None:
    """How the network of a beacon is protected, or None when its elements cannot be read."""
    wpa = _EID_VENDOR in elements
    rsn = elements.get(_EID_RSN)
    if rsn is None:
        if wpa:
            return "wpa"
        return "wep" if capability & _CAP_PRIVACY else "open"
    suites = _akm_suites(rsn)
    if not suites:
        return None
    if suites & _AKM_ENTERPRISE:
        return "enterprise"
    personal, sae = bool(suites & _AKM_PSK), bool(suites & _AKM_SAE)
    if personal and sae:
        return "wpa2_wpa3"
    if sae:
        return "wpa3"
    if personal:
        return "wpa_wpa2" if wpa else "wpa2"
    return "owe" if _AKM_OWE in suites else None


def _roaming(elements: dict[int, bytes], capability: int) -> tuple[str, ...]:
    """The aids to roaming a beacon announces, in the order of ``ROAMING``."""
    found = []
    if capability & _CAP_RADIO_MEASUREMENT and _EID_RRM_CAPABILITIES in elements:
        found.append("k")
    extended = elements.get(_EID_EXTENDED_CAPABILITIES, b"")
    if len(extended) > _EXT_BSS_TRANSITION // 8 and extended[_EXT_BSS_TRANSITION // 8] & (1 << _EXT_BSS_TRANSITION % 8):
        found.append("v")
    if _EID_MOBILITY_DOMAIN in elements:
        found.append("r")
    return tuple(found)


def _load(elements: dict[int, bytes]) -> tuple[int | None, int | None]:
    """The clients and the channel occupancy, in percent, a radio announces about itself.

    BSS Load: station count (2 bytes), channel utilization (1 byte, out of 255), available
    admission capacity (2 bytes).
    """
    load = elements.get(_EID_BSS_LOAD)
    if load is None or len(load) < 3:
        return None, None
    return struct.unpack_from("<H", load, 0)[0], round(load[2] * 100 / 255)


def _profiles(body: bytes) -> list[tuple[int, bytes]]:
    """The profiles of the networks a beacon hosts, each with the Max BSSID Indicator of its element.

    A Multiple BSSID element is the indicator, then subelements; subelement 0 is a profile.
    A profile too long for one element goes on in the next one: a part that does not start
    with the capability element of a profile is the rest of the profile before it.
    """
    found: list[tuple[int, bytes]] = []
    for element, value in _walk(body):
        if element != _EID_MULTIPLE_BSSID or not value or not 1 <= value[0] <= 8:
            continue
        for sub, part in _walk(value[1:]):
            if sub != _SUB_NONTRANSMITTED_PROFILE:
                continue
            if part[:1] == bytes([_EID_NONTRANSMITTED_CAPABILITY]):
                found.append((value[0], part))
            elif found:
                found[-1] = (found[-1][0], found[-1][1] + part)
    return found


def _not_inherited(profile: dict[int, bytes]) -> frozenset[int]:
    """The elements a hosted network says it does not take from the beacon that hosts it.

    Non-Inheritance element: a count and that many element identifiers, then a count and
    that many extension identifiers.
    """
    listed = profile.get(256 + _EXT_NON_INHERITANCE)
    if not listed:
        return frozenset()
    plain = listed[1:1 + listed[0]]
    rest = listed[1 + listed[0]:]
    extended = rest[1:1 + rest[0]] if rest else b""
    return frozenset(plain) | {256 + ext for ext in extended}


def _hosted(body: bytes, elements: dict[int, bytes], transmitted: bytes, declared: frozenset[str],
            frequency: int, rssi: int | None) -> Iterator[RadioBeacon]:
    """The declared networks a beacon hosts without their own beacon (Multiple BSSID).

    A hosted BSSID is the transmitted one with its last ``n`` bits (the Max BSSID Indicator)
    moved on by the index of its profile. It is on the channel, the width and the Wi-Fi
    generation of the beacon, under its own name and its own capability; an element its
    profile does not carry is the beacon's, unless the profile says otherwise. The clients
    a beacon counts are those of the network that sent it: a hosted network takes the
    occupancy of the channel, not that count.
    """
    if _EID_MULTIPLE_BSSID not in elements:
        return
    base = int.from_bytes(transmitted, "big")
    for indicator, raw in _profiles(body):
        profile = _elements(raw)
        own, place = profile.get(_EID_NONTRANSMITTED_CAPABILITY, b""), profile.get(_EID_MULTIPLE_BSSID_INDEX, b"")
        if len(own) < 2 or not place or not 1 <= place[0] < 1 << indicator:
            continue
        mask = (1 << indicator) - 1
        bssid = ((base & ~mask) | ((base & mask) + place[0]) & mask).to_bytes(6, "big").hex(":")
        if bssid not in declared:
            continue
        left_out = _NEVER_INHERITED | _not_inherited(profile)
        merged = {key: value for key, value in elements.items() if key not in left_out} | profile
        beacon = _radio(merged, bssid, frequency, struct.unpack_from("<H", own)[0], rssi)
        yield beacon if _EID_BSS_LOAD in profile else replace(beacon, stations=None)


def _radio(elements: dict[int, bytes], bssid: str, frequency: int, capability: int = 0, rssi: int | None = None) -> RadioBeacon:
    """The network name, channel, width, Wi-Fi generation, protection, roaming aids and load a beacon announces."""
    raw = elements.get(_EID_SSID, b"")
    # A name longer than the standard allows is no name: nothing is published in its place.
    ssid = raw.decode("utf-8", errors="replace") if raw.strip(b"\x00") and len(raw) <= _SSID_LONGEST else None
    # A 6 GHz radio carries neither the DSSS nor the HT element: it names its primary channel
    # and its width in the HE Operation element.
    band = band_of(frequency)
    six = _six_ghz_operation(elements) if band == "6" else None
    # A radio names its own channel, which a card tuned beside it still hears. A number that
    # does not exist on the band the frame was heard on is no channel: the one heard stands.
    channel = _announced_channel(elements, band, six) or channel_of(frequency)
    stations, utilization = _load(elements)
    return RadioBeacon(
        bssid, frequency, ssid, channel, _width(elements, six), _standard(elements, band),
        _security(elements, capability), _roaming(elements, capability), stations, utilization, rssi,
        _switch(elements, band, channel),
    )


def announced_place(frame: bytes, frequency: int) -> tuple[int | None, int | None]:
    """The channel a beacon or a probe response names, and how busy, in percent, its radio announces that channel to be.

    ``frame`` is the 802.11 frame, without the header of the card. Whatever cannot be read is None.
    """
    body = _HEADER + (4 if frame[1] & _ORDER else 0) + _BEACON_FIXED
    if len(frame) < body:
        return None, None
    elements = _elements(frame[body:])
    band = band_of(frequency)
    six = _six_ghz_operation(elements) if band == "6" else None
    return _announced_channel(elements, band, six), _load(elements)[1]


def _announced_channel(elements: dict[int, bytes], band: str | None, six: tuple[int, int | None] | None) -> int | None:
    """The channel a radio names in its beacon, None when it names none that exists on the band it was heard on."""
    announced = None
    if dsss := elements.get(_EID_DSSS):
        announced = dsss[0]
    elif (ht := elements.get(_EID_HT_OPERATION)) and ht[0]:
        announced = ht[0]
    elif six is not None:
        announced = six[0]
    return announced if announced and band and frequency_of(announced, band) is not None else None


def _mld_address(elements: dict[int, bytes], link: str, declared: frozenset[str]) -> str | None:
    """The MLD address a multi-link client names in its request to join, when it is another address than ``link``.

    A Wi-Fi 7 client that joins on several links sends from one address per link, and is
    known to the network (its router, its DHCP server) by the address of the device as a
    whole, its MLD address. The Basic Multi-Link element carries it: a control field whose
    first three bits say the type (0 for Basic), the length of the common information, then
    the address. An address that names a group, the null address or a declared BSSID names
    no client.
    """
    multi_link = elements.get(256 + _EXT_MULTI_LINK)
    if multi_link is None or len(multi_link) < 9 or multi_link[0] & 0x07 or multi_link[2] < 7:
        return None
    address = multi_link[3:9].hex(":")
    if address == link or address in declared or not is_unicast(address) or not any(multi_link[3:9]):
        return None
    return address


def _switch(elements: dict[int, bytes], band: str | None, channel: int | None) -> int | None:
    """The frequency a radio announces it is about to move to, None when it announces none.

    The extended announcement names an operating class, which says the band; the first form
    stays on the band of the frame. A channel that does not exist on that band announces
    nothing, and neither does the channel the radio is on.
    """
    target, new = band, 0
    if (extended := elements.get(_EID_EXTENDED_CHANNEL_SWITCH)) and len(extended) >= 4:
        target, new = _CLASS_BANDS.get(extended[1], band), extended[2]
    elif (announcement := elements.get(_EID_CHANNEL_SWITCH)) and len(announcement) >= 3:
        new = announcement[1]
    if not new or target is None or (target == band and new == channel):
        return None
    return frequency_of(new, target)


def _six_ghz_operation(elements: dict[int, bytes]) -> tuple[int, int | None] | None:
    """The primary channel and the width in MHz a 6 GHz radio announces, None when it says neither.

    The 6 GHz Operation Information (primary channel, control, two centre channels, minimum
    rate) follows the optional VHT information and co-hosted BSSID fields of HE Operation.
    """
    he = elements.get(256 + _EXT_HE_OPERATION)
    if he is None or len(he) < _HE_FIXED:
        return None
    parameters = int.from_bytes(he[:3], "little")
    if not parameters & _HE_6GHZ_INFORMATION:
        return None
    offset = _HE_FIXED + (3 if parameters & _HE_VHT_INFORMATION else 0) + (1 if parameters & _HE_CO_HOSTED else 0)
    if len(he) < offset + 2 or not he[offset]:
        return None
    return he[offset], _6GHZ_WIDTHS.get(he[offset + 1] & 0x03)


def _standard(elements: dict[int, bytes], band: str | None) -> str | None:
    """The newest Wi-Fi generation whose operation element the beacon carries.

    On 6 GHz the HE generation is Wi-Fi 6E: Wi-Fi 6 names the same generation on 2.4 and 5 GHz.
    """
    if 256 + _EXT_EHT_OPERATION in elements:
        return "wifi7"
    if 256 + _EXT_HE_OPERATION in elements:
        return "wifi6e" if band == "6" else "wifi6"
    if _EID_VHT_OPERATION in elements:
        return "wifi5"
    if _EID_HT_OPERATION in elements:
        return "wifi4"
    return None


def _width(elements: dict[int, bytes], six: tuple[int, int | None] | None = None) -> int | None:
    """The channel width in MHz the operation elements announce, the widest one first."""
    eht = elements.get(256 + _EXT_EHT_OPERATION)
    # Parameters (1 byte, bit 0: operation information present), basic MCS set (4 bytes), then
    # the operation information: control (bits 0-2: width), CCFS0, CCFS1.
    if eht and len(eht) >= 6 and eht[0] & 0x01:
        width = _EHT_WIDTHS.get(eht[5] & 0x07)
        if width:
            return width
    if six is not None and six[1]:
        return six[1]
    vht = elements.get(_EID_VHT_OPERATION)
    if vht and len(vht) >= 3:
        code, centre0, centre1 = vht[0], vht[1], vht[2]
        if code == 1:
            # 80 MHz, or 160 MHz (or 80+80) announced with a second centre.
            return 160 if centre1 and abs(centre1 - centre0) >= 8 else 80
        if code in (2, 3):
            return 160
    ht = elements.get(_EID_HT_OPERATION)
    if ht and len(ht) >= 2:
        return 40 if ht[1] & 0x04 else 20
    return 20 if _EID_DSSS in elements else None
