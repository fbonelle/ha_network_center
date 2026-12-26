"""Wi-Fi channels: frequency and channel number, and the frequencies the card may listen on."""

from __future__ import annotations

import re

# 2.4, 5 and 6 GHz. Whether the listener hears 6 GHz is for its card and its regulatory domain
# to say: the band is used when the card lists 6 GHz frequencies it may listen on.
_BANDS_MHZ = ((2400, 2500), (5150, 5900), (5925, 7125))
# iw prints each frequency as "* 2412.0 MHz [1] (22.0 dBm)" or "* 2484 MHz [14] (disabled)".
_IW_FREQUENCY = re.compile(r"^\s*\*\s+(\d+)(?:\.\d+)?\s+MHz\s+\[(\d+)\](.*)$")

# Used when the card cannot be asked: the 2.4 and 5 GHz channels allowed in the European
# Union. Nothing then says that the card hears 6 GHz, so that band is left out.
FALLBACK_FREQUENCIES = tuple(
    [2412 + 5 * i for i in range(13)]
    + [5000 + 5 * c for c in (36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140)]
)


# The widths the card may be tuned on, in MHz, the widest first. 320 MHz channels overlap
# (two plans share the band): a radio that announces one is listened to on 160 MHz.
WIDTHS = (160, 80, 40, 20)
# Channels wider than 20 MHz are fixed blocks of each range of the 5 and 6 GHz bands: the
# lower and upper edges of those ranges, in MHz. On 2.4 GHz a wide channel is wherever its
# access point puts it, and nearly none uses one: that band is listened to on 20 MHz.
_WIDE_RANGES = ((5170, 5330), (5490, 5730), (5735, 5895), (5945, 7125))


def wide_centre(frequency: int, width: int) -> int | None:
    """The centre in MHz of the ``width`` MHz channel that holds the 20 MHz channel at ``frequency``.

    None when there is none: a width that is not 40, 80 or 160 MHz, the 2.4 GHz band, a
    frequency outside the ranges, or a block that would end beyond its range (channels 132
    to 144 hold an 80 MHz channel and no 160 MHz one).
    """
    if width not in (40, 80, 160):
        return None
    for low, high in _WIDE_RANGES:
        if low < frequency < high:
            start = low + (frequency - low) // width * width
            return start + width // 2 if start + width <= high else None
    return None


def band_of(frequency: int) -> str | None:
    """``2.4``, ``5`` or ``6`` for a frequency in MHz, None outside the three bands."""
    if 2400 <= frequency < 2500:
        return "2.4"
    if 5150 <= frequency < 5900:
        return "5"
    if 5925 <= frequency < 7125:
        return "6"
    return None


def channel_of(frequency: int) -> int | None:
    """The channel number of a 2.4, 5 or 6 GHz frequency in MHz.

    6 GHz channels are numbered from 5950 MHz (channel 1 at 5955, channel 233 at 7115), with
    one channel apart, numbered 2, at 5935 MHz (IEEE 802.11ax, 27.3.23.2).
    """
    if frequency == 2484:
        return 14
    if 2412 <= frequency <= 2472:
        return (frequency - 2407) // 5
    if 5150 <= frequency < 5900:
        return (frequency - 5000) // 5
    if frequency == 5935:
        return 2
    if 5955 <= frequency <= 7115:
        return (frequency - 5950) // 5
    return None


def frequency_of(channel: int, band: str) -> int | None:
    """The frequency in MHz of a channel number in a band."""
    if band == "2.4":
        if channel == 14:
            return 2484
        return 2407 + 5 * channel if 1 <= channel <= 13 else None
    if band == "5":
        frequency = 5000 + 5 * channel
        return frequency if 5150 <= frequency < 5900 else None
    if band == "6":
        if channel == 2:
            return 5935
        return 5950 + 5 * channel if 1 <= channel <= 233 else None
    return None


def survey_times(iw_survey: str, frequency: int) -> tuple[int, int] | None:
    """How long the card listened to ``frequency`` and found it busy, in ms, as ``iw dev <interface> survey dump`` prints them.

    The counters add up since the card started. None for a card that does not count both, and
    many do not: its channel time is then not known from it.
    """
    found: dict[str, int] = {}
    here = False
    for line in iw_survey.splitlines():
        name, _, value = line.strip().partition(":")
        words = value.split()
        if name == "frequency":
            here = bool(words) and words[0].isdigit() and int(words[0]) == frequency
        elif here and name in ("channel active time", "channel busy time") and words and words[0].isdigit():
            found[name] = int(words[0])
    if len(found) < 2:
        return None
    return found["channel active time"], found["channel busy time"]


def enabled_frequencies(iw_info: str) -> tuple[int, ...]:
    """The 2.4, 5 and 6 GHz frequencies ``iw phy <phy> info`` lists as usable, in order.

    A frequency marked disabled by the regulatory domain is left out. Listening is
    allowed on radar (DFS) and no-IR channels, which only restrict transmitting: most
    6 GHz channels are no-IR. A card that lists no usable 6 GHz frequency (it has no 6 GHz
    radio, or its regulatory domain keeps the band disabled) simply does not hear that band.
    """
    found: list[int] = []
    for line in iw_info.splitlines():
        match = _IW_FREQUENCY.match(line)
        if not match or "disabled" in match.group(3):
            continue
        frequency = int(match.group(1))
        if any(low <= frequency < high for low, high in _BANDS_MHZ) and frequency not in found:
            found.append(frequency)
    return tuple(found)


def monitor_known(iw_info: str) -> bool | None:
    """Whether ``iw phy <phy> info`` lists monitor mode among the modes of the card; None when it lists none."""
    modes, listing = [], False
    for line in iw_info.splitlines():
        if line.strip() == "Supported interface modes:":
            listing = True
        elif listing and line.strip().startswith("* "):
            modes.append(line.strip()[2:])
        elif listing:
            break
    return "monitor" in modes if modes else None
