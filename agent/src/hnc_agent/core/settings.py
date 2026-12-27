"""What can be set of the agent while it runs: its log, and how often it works.

The agent has a value of its own for each setting: the one its environment gives, else the one
below. Network Center may ask for another one, which holds for as long as it asks for it.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from typing import Any

from .logs import DEFAULT_LEVEL, LEVELS

LOG_LEVEL = "log_level"
# The bounds of each setting that is a number, as the contract gives them: seconds, but for the
# time on a channel, in milliseconds.
BOUNDS: Mapping[str, tuple[int, int]] = {
    "sweep_every": (60, 3_600),
    "ping_every": (30, 120),
    "ask_every": (3_600, 2_592_000),
    "wifi_dwell_ms": (120, 5_000),
    "wifi_away_after": (30, 86_400),
}


@dataclass(frozen=True, slots=True)
class Settings:
    """A value for each setting; None for one of the Wi-Fi while no card is declared."""

    log_level: str = DEFAULT_LEVEL
    # From one sweep to the next, and from one ping of the equipment followed to the next.
    sweep_every: int = 300
    ping_every: int = 60
    # From one question asked of the devices to the next: Bonjour, UPnP and their names.
    ask_every: int = 86_400
    # The time on each channel of the declared radios, and the silence after which a Wi-Fi client is away.
    wifi_dwell_ms: int | None = None
    wifi_away_after: int | None = None

    def given(self) -> dict[str, str | int]:
        """Each setting this agent has, as the contract writes it."""
        return {key: value for key, value in asdict(self).items() if value is not None}

    def asked(self, wanted: Mapping[str, Any]) -> Settings:
        """These values, but for those that are asked."""
        return replace(self, **wanted) if wanted else self


def read_settings(raw: Any, offered: Mapping[str, str | int]) -> dict[str, str | int] | None:
    """The settings an order asks of an agent that offers ``offered``; None when one of them does not follow its form.

    A setting this agent does not have, which a later version may, is left out.
    """
    if not isinstance(raw, dict):
        return None
    wanted = {key: value for key, value in raw.items() if key in offered}
    for key, value in wanted.items():
        if key == LOG_LEVEL:
            if value not in LEVELS:
                return None
            continue
        low, high = BOUNDS[key]
        if type(value) is not int or not low <= value <= high:
            return None
    return wanted
