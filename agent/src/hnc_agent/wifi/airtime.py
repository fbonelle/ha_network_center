"""How long the frames of a channel take, for the analysis of the channels.

Stations take turns on a channel: a frame keeps it for the time it lasts, and its Duration
field reserves it for the answer that follows (the network allocation vector, IEEE 802.11-2020
§9.2.4.2 and §10.3.2.4). The time a channel is taken is therefore the time its frames last
together with the time they reserve, counted once where the two overlap. It is what a card
that does not count it by itself can still tell, and a least one: a frame the card did not
decode is not counted.

The time a frame lasts follows the TXTIME formulas of the standard (§15.3.4 and §16.3.4 for
DSSS and CCK, §17.4.3 for OFDM, §19.4.3 for HT, §21.4.3 for VHT, and §27.4.3 of 802.11ax for
HE) from its length and the rate the card wrote in the radiotap header. A preamble in the
older form (L-SIG) announces the length of the whole transmission: it is used when it is given.

Only headers are read. Nothing that names a station, a network or a content leaves this module:
it gives, per channel, times and a count.
"""

from __future__ import annotations

import struct
from collections.abc import Callable
from dataclasses import dataclass, field
from math import ceil

from .addresses import is_unicast
from .channels import band_of, channel_of
from .frames import announced_place

# The fields of the first presence word of a radiotap header, in order: (alignment, size).
_LAYOUT = (
    (8, 8), (1, 1), (1, 1), (2, 4), (2, 2), (1, 1), (1, 1), (2, 2), (2, 2), (2, 2), (1, 1), (1, 1), (1, 1), (1, 1),
    (2, 2), (2, 2), (1, 1), (1, 1), (4, 8), (1, 3), (4, 8), (2, 12), (8, 12), (2, 12), (2, 12), (2, 6), (1, 1), (2, 4),
)
_TSFT, _FLAGS, _RATE, _CHANNEL = 0, 1, 2, 3
_MCS, _AMPDU, _VHT, _HE, _NO_PSDU, _LSIG = 19, 20, 21, 23, 26, 27
_EXTENDED = 1 << 31
_SHORT_PREAMBLE, _FCS, _BAD_FCS = 0x02, 0x10, 0x40
_LSIG_LENGTH_KNOWN = 0x0002

# DSSS and CCK rates, in units of 500 kbit/s as radiotap writes them: every other legacy rate is OFDM.
_DSSS_RATES = frozenset({2, 4, 11, 22})
# Data bits of one symbol and one stream, relative to the number of data subcarriers: coded
# bits of the modulation by the coding rate, MCS 0 to 13.
_BITS = (0.5, 1, 1.5, 2, 3, 4, 4.5, 5, 6, 20 / 3, 7.5, 25 / 3, 9, 10)
# Data subcarriers by channel width (20, 40, 80, 160 MHz), then for HE by the parts of a channel
# a transmission may take (26, 52, 106, 242, 484, 996 and 2x996 tones).
_HT_CARRIERS = (52, 108)
_VHT_CARRIERS = {0: 52, 1: 108, 4: 234, 11: 468}
_HE_CARRIERS = (234, 468, 980, 1960, 24, 48, 102, 234, 468, 980, 1960)
_HE_GUARDS = (0.8, 1.6, 3.2)
# Long training fields by number of streams, up to eight.
_TRAINING = (1, 1, 2, 4, 4, 6, 6, 8, 8)

_HEADER = 24
_MANAGEMENT, _CONTROL, _DATA = 0, 1, 2
_BEACON, _PROBE_RESPONSE, _CF_END = 8, 5, 14
# The Duration field holds a time while its highest bit is clear, 32,767 microseconds at most.
_NO_DURATION = 0x8000
# A card that starts its own clock again counts from zero: this far back is no late frame.
_CLOCK_STEP = 100_000


@dataclass(frozen=True, slots=True)
class Taken:
    """What one frame takes of its channel, in microseconds."""

    frequency: int
    # When it started on the clock of the card, None for a card that dates no frame.
    start: int | None
    airtime: float
    reserved: int
    # The aggregate it is a part of, None for a frame alone.
    aggregate: int | None
    # It gives back what was left of the time reserved before it.
    released: bool
    stations: tuple[str, ...]
    # A beacon or a probe response: its BSSID, the channel it names and the occupancy it announces.
    announces: tuple[str, int | None, int | None] | None


def dsss_time(length: int, rate: int, short_preamble: bool) -> float:
    """The time of a DSSS or CCK frame of ``length`` bytes at ``rate`` (500 kbit/s units)."""
    return (96 if short_preamble and rate != 2 else 192) + ceil(length * 16 / rate)


def symbols_time(length: int, bits: float, preamble: float, symbol: float = 4.0) -> float:
    """The time of a frame sent as symbols of ``bits`` data bits, with its service and tail bits."""
    return preamble + ceil((16 + 8 * length + 6) / bits) * symbol


def _frame_time(length: int, frequency: int, flags: int, fields: dict[int, bytes]) -> float:
    """The time ``length`` bytes last at the rate the card wrote; the preamble alone when it wrote none it is known by."""
    # On 2.4 GHz every OFDM transmission is followed by six microseconds of silence (signal extension).
    extension = 6 if band_of(frequency) == "2.4" else 0
    if (he := fields.get(_HE)) is not None:
        data3, data5, data6 = struct.unpack_from("<H", he, 4)[0], struct.unpack_from("<H", he, 8)[0], struct.unpack_from("<H", he, 10)[0]
        part, guard, streams = data5 & 0x0F, (data5 >> 4) & 0x03, max(data6 & 0x0F, 1)
        if part < len(_HE_CARRIERS) and guard < len(_HE_GUARDS) and (mcs := (data3 >> 8) & 0x0F) < len(_BITS):
            each = 6.4 + _HE_GUARDS[guard]
            return symbols_time(length, _HE_CARRIERS[part] * _BITS[mcs] * streams, 36 + _training(streams) * each, 12.8 + _HE_GUARDS[guard]) + extension
    elif (vht := fields.get(_VHT)) is not None:
        carriers, mcs, streams = _VHT_CARRIERS.get(vht[3] & 0x1F), vht[4] >> 4, vht[4] & 0x0F
        if carriers and mcs < 12 and 1 <= streams <= 8:
            return symbols_time(length, carriers * _BITS[mcs] * streams, 36 + 4 * _training(streams), 3.6 if vht[2] & 0x04 else 4.0)
    elif (ht := fields.get(_MCS)) is not None:
        known, how, mcs = ht
        if known & 0x02 and mcs < 32:
            streams = mcs // 8 + 1
            carriers = _HT_CARRIERS[known & 0x01 and how & 0x03 == 1]
            return symbols_time(length, carriers * _BITS[mcs % 8] * streams, 32 + 4 * _training(streams), 3.6 if how & 0x04 else 4.0) + extension
    elif (rate := fields.get(_RATE, b"\0")[0]) in _DSSS_RATES:
        return dsss_time(length, rate, bool(flags & _SHORT_PREAMBLE))
    elif rate:
        # 20 MHz OFDM: 48 data subcarriers, 4 microseconds a symbol; a rate of 500 kbit/s is 2 bits a symbol.
        return symbols_time(length, 2 * rate, 20) + extension
    return 20 + extension


def _training(streams: int) -> int:
    return _TRAINING[streams] if streams < len(_TRAINING) else _TRAINING[-1]


def read(data: bytes, length: int) -> Taken | None:
    """What the frame ``data`` takes of its channel; ``length`` is its length on the air, header of the card included.

    ``data`` may hold the start of the frame only. None for what is no frame, or says no channel.
    """
    if len(data) < 8 or data[0] != 0:
        return None
    header = struct.unpack_from("<H", data, 2)[0]
    if header < 8 or header > len(data) or length < header:
        return None
    present = struct.unpack_from("<I", data, 4)[0]
    offset, word = 8, present
    while word & _EXTENDED:
        if offset + 4 > header:
            return None
        word = struct.unpack_from("<I", data, offset)[0]
        offset += 4
    fields: dict[int, bytes] = {}
    for bit, (align, size) in enumerate(_LAYOUT):
        if not present & (1 << bit):
            continue
        offset = (offset + align - 1) & ~(align - 1)
        if offset + size > header:
            return None
        fields[bit] = data[offset:offset + size]
        offset += size
    if _CHANNEL not in fields or _NO_PSDU in fields:
        return None
    frequency = struct.unpack_from("<H", fields[_CHANNEL])[0]
    if band_of(frequency) is None:
        return None
    flags = fields.get(_FLAGS, b"\0")[0]
    # A length without its check sequence misses the four bytes the frame had on the air.
    size = length - header + (0 if flags & _FCS else 4)
    airtime = _frame_time(size, frequency, flags, fields)
    if (lsig := fields.get(_LSIG)) is not None:
        known, values = struct.unpack_from("<HH", lsig)
        if known & _LSIG_LENGTH_KNOWN and (told := values >> 4):
            airtime = 20 + 4 * ceil((told + 3) / 3) + (6 if band_of(frequency) == "2.4" else 0)
    start = struct.unpack_from("<Q", fields[_TSFT])[0] if _TSFT in fields else None
    aggregate = struct.unpack_from("<I", fields[_AMPDU])[0] if _AMPDU in fields else None
    frame = data[header:]
    if flags & _BAD_FCS or len(frame) < 10:
        # Damaged or cut: it took the channel, and nothing it says can be trusted.
        return Taken(frequency, start, airtime, 0, aggregate, False, (), None)
    kind, subtype = (frame[0] >> 2) & 0x3, (frame[0] >> 4) & 0xF
    duration = struct.unpack_from("<H", frame, 2)[0]
    addresses = 1 if kind == _CONTROL and subtype in (12, 13) else 2 if kind == _CONTROL else 3
    stations = tuple(frame[at:at + 6].hex(":") for at in (4, 10, 16)[:addresses] if at + 6 <= len(frame))
    announces = None
    if kind == _MANAGEMENT and subtype in (_BEACON, _PROBE_RESPONSE) and len(stations) == 3:
        channel, occupancy = announced_place(frame, frequency)
        announces = (stations[2], channel, occupancy)
    return Taken(frequency, start, airtime, 0 if duration & _NO_DURATION else duration, aggregate,
                 kind == _CONTROL and subtype == _CF_END, stations, announces)


@dataclass(slots=True)
class _Channel:
    """The time taken on one channel, as its frames are read one after the other."""

    taken: float = 0.0
    own: float = 0.0
    # Until when the channel is counted as taken, on the clock of the card; and the end of the
    # last frame itself, without what it reserves.
    until: float | None = None
    ended: float = 0.0
    aggregate: int | None = None
    own_last: bool = False
    # The networks heard on this channel that are not declared, and the occupancy each radio announces.
    networks: set[str] = field(default_factory=set)
    announced: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Occupancy:
    """How a channel was taken while it was listened to: shares of the time, in percent, and a count."""

    frequency: int
    # What the frames heard took, None for a channel that was not listened to.
    heard: int | None
    # The part of it the declared radios and their clients took.
    own: int | None
    # What the card counted by itself, and the most a radio of that channel announces; None without one.
    counted: int | None
    announced: int | None
    networks: int


def _radio_of(bssid: str) -> str:
    """What the networks of one radio share: they differ by their first or their last octet."""
    return bssid[3:14]


class AirtimeMeter:
    """The time taken on each channel during an analysis, and the networks heard there.

    ``mine`` are the declared BSSIDs and the clients known with them. A client met during the
    analysis is told from the frames it exchanges with them. What is not theirs is the rest:
    neighbours, and what could not be told. Addresses stay in the memory of the analysis and go
    with it.
    """

    def __init__(self, declared: frozenset[str], clients: frozenset[str] = frozenset()) -> None:
        self._mine = set(declared | clients)
        self._declared = declared
        self._radios = {_radio_of(bssid) for bssid in declared}
        self._channels: dict[int, _Channel] = {}
        self.frames = 0

    def add(self, data: bytes, length: int) -> None:
        """Count one frame."""
        if (taken := read(data, length)) is None:
            return
        self.frames += 1
        channel = self._channels.setdefault(taken.frequency, _Channel())
        self._count(channel, taken, self._is_mine(taken))
        if taken.announces is not None:
            self._announced(channel, taken.frequency, *taken.announces)

    def _is_mine(self, taken: Taken) -> bool:
        if not any(station in self._mine for station in taken.stations):
            return False
        if any(station in self._declared for station in taken.stations):
            # Who talks with a declared radio is one of its clients: its acknowledgements name it alone.
            self._mine.update(station for station in taken.stations if is_unicast(station))
        return True

    def _count(self, channel: _Channel, taken: Taken, own: bool) -> None:
        start = float(taken.start) if taken.start is not None else channel.ended
        part = taken.aggregate is not None and taken.aggregate == channel.aggregate
        if part:
            # The frames of one aggregate carry the same date and follow each other.
            start = channel.ended
        elif channel.until is not None and start < channel.until - _CLOCK_STEP:
            channel.until = None
        ended = start + taken.airtime
        if channel.until is None:
            channel.until = start
        elif taken.released and channel.until > ended:
            # What was reserved and is given back was not taken; what this frame lasts is inside it.
            back = channel.until - ended
            channel.taken -= back
            if channel.own_last:
                channel.own -= back
            channel.until = ended
        reserved = ended if taken.released else ended + taken.reserved
        added = max(0.0, reserved - max(channel.until, start))
        channel.taken += added
        if own:
            channel.own += added
        if added:
            channel.own_last = own
        channel.until, channel.ended, channel.aggregate = max(channel.until, reserved), ended, taken.aggregate

    def _announced(self, channel: _Channel, frequency: int, bssid: str, named: int | None, occupancy: int | None) -> None:
        # A beacon is heard beside its channel too: the network stands on the one it names.
        if named is not None and named != channel_of(frequency):
            return
        if occupancy is not None:
            channel.announced[bssid] = occupancy
        if bssid not in self._declared and _radio_of(bssid) not in self._radios:
            channel.networks.add(bssid)

    def occupancy(self, frequency: int, listened: float, counted: int | None = None) -> Occupancy:
        """How the channel at ``frequency`` was taken during ``listened`` microseconds of listening."""
        channel = self._channels.get(frequency, _Channel())
        share: Callable[[float], int] = lambda taken: round(100 * min(max(taken, 0.0) / listened, 1.0))  # noqa: E731 - one expression, used twice
        heard = share(channel.taken) if listened > 0 else None
        return Occupancy(frequency, heard, None if heard is None else min(share(channel.own), heard), counted,
                         max(channel.announced.values(), default=None), len(channel.networks))
