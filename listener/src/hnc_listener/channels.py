"""Wi-Fi channels: frequency and channel number, and the frequencies the card may listen on."""

from __future__ import annotations

import re

# 2.4 and 5 GHz only: the listener does not hear 6 GHz (no 6E card, no ESP32 that does).
_BANDS_MHZ = ((2400, 2500), (5150, 5900))
# iw prints each frequency as "* 2412.0 MHz [1] (22.0 dBm)" or "* 2484 MHz [14] (disabled)".
_IW_FREQUENCY = re.compile(r"^\s*\*\s+(\d+)(?:\.\d+)?\s+MHz\s+\[(\d+)\](.*)$")

# Used when the card cannot be asked: the channels allowed in the European Union.
FALLBACK_FREQUENCIES = tuple(
    [2412 + 5 * i for i in range(13)]
    + [5000 + 5 * c for c in (36, 40, 44, 48, 52, 56, 60, 64, 100, 104, 108, 112, 116, 120, 124, 128, 132, 136, 140)]
)


def band_of(frequency: int) -> str | None:
    """``2.4`` or ``5`` for a frequency in MHz, None outside both bands."""
    if 2400 <= frequency < 2500:
        return "2.4"
    if 5150 <= frequency < 5900:
        return "5"
    return None


def channel_of(frequency: int) -> int | None:
    """The channel number of a 2.4 or 5 GHz frequency in MHz."""
    if frequency == 2484:
        return 14
    if 2412 <= frequency <= 2472:
        return (frequency - 2407) // 5
    if 5150 <= frequency < 5900:
        return (frequency - 5000) // 5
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
    return None


def enabled_frequencies(iw_info: str) -> tuple[int, ...]:
    """The 2.4 and 5 GHz frequencies ``iw phy <phy> info`` lists as usable, in order.

    A frequency marked disabled by the regulatory domain is left out. Listening is
    allowed on radar (DFS) and no-IR channels, which only restrict transmitting.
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
