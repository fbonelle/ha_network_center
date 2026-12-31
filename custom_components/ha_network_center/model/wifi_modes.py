"""What each Wi-Fi band is for: every device on the market, or the most speed.

The advice about the channels of a band depends on what the administrator expects from it. In
``compatibility`` every device connects and stays connected, the old ones included: 20 MHz on
2.4 GHz, 80 MHz at most on 5 GHz, the main network where no radar can stop it. In ``performance``
the recent devices go as fast as they can: a wide channel is kept, and offered where there is
room. A band nobody set follows ``DEFAULT_MODES``, and only what differs from it is stored.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

COMPATIBILITY = "compatibility"
PERFORMANCE = "performance"
MODES = (COMPATIBILITY, PERFORMANCE)
# The option that holds the choices, by band.
WIFI_MODES = "wifi_modes"
# The band the oldest and the most modest devices are on is made for them; the others are for speed.
DEFAULT_MODES = {"2.4": COMPATIBILITY, "5": PERFORMANCE, "6": PERFORMANCE}


def band_key(band: float) -> str:
    """A band as the option and the snapshot name it."""
    return f"{band:g}"


def modes_in_force(stored: Any) -> dict[str, str]:
    """The mode of each band; a stored choice that cannot be one is set aside alone."""
    chosen = stored if isinstance(stored, Mapping) else {}
    return {band: mode if isinstance(mode := chosen.get(band), str) and mode in MODES else default for band, default in DEFAULT_MODES.items()}


def with_mode(stored: Any, band: float, mode: str) -> dict[str, str]:
    """The choices to store once a band is given a mode: those that differ from the default."""
    chosen = {**modes_in_force(stored), band_key(band): mode}
    return {key: value for key, value in chosen.items() if value != DEFAULT_MODES[key]}
