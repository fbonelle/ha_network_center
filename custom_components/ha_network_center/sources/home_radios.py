"""The channels of the other 2.4 GHz radios of the home: Zigbee and Thread, which share the band with Wi-Fi.

Each connector that knows one says how to read it (``HomeRadio``). Nothing is asked of the
radios themselves, and only a channel is kept, with what says where the network may go. The channels hardly ever change: what was read
serves for ten minutes.
"""

from __future__ import annotations

import logging
from time import monotonic
from typing import TYPE_CHECKING

from ..connectors import CONNECTORS
from ..model.channel_plan import HOME_CHANNELS, HomeNetwork
from .provider_settings import DISABLED_SOURCES

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
KEPT_SECONDS = 600


async def read_home_networks(hass: HomeAssistant, entry: ConfigEntry) -> list[HomeNetwork]:
    """The Zigbee and Thread networks Home Assistant knows the channel of, by name then channel.

    One that cannot be read says nothing and never withholds the others. A source turned off is
    read by nobody. Two panels that ask together share one reading: the second waits for the first.
    """
    runtime = entry.runtime_data
    async with runtime.home_networks_lock:
        off = frozenset(entry.options.get(DISABLED_SOURCES, ()))
        if (kept := runtime.home_networks) is None or kept[0] != off or monotonic() - kept[1] >= KEPT_SECONDS:
            kept = runtime.home_networks = (off, monotonic(), await _read_networks(hass, off))
        return list(kept[2])


async def _read_networks(hass: HomeAssistant, off: frozenset[str]) -> tuple[HomeNetwork, ...]:
    """Every network a connector gives now."""
    found: set[HomeNetwork] = set()
    failed = 0
    for connector in CONNECTORS.values():
        if (radio := connector.radio) is None:
            continue
        needed = radio.through or connector.domain
        if needed not in hass.config.components or needed in off or connector.domain in off:
            continue
        try:
            readings = await radio.read_channels(hass)
        except Exception as error:  # noqa: BLE001 - whatever another integration raises, the Wi-Fi advice goes on without it
            failed += 1
            _LOGGER.debug("Home radio could not be read: error=%s", type(error).__name__)
            continue
        found |= {HomeNetwork(" · ".join(filter(None, (radio.label, item.name))), item.channel, radio.follows, item.shared_radio, item.allowed) for item in readings
                  if isinstance(item.channel, int) and not isinstance(item.channel, bool) and item.channel in HOME_CHANNELS}
    networks = sorted(found, key=lambda item: (item.name.casefold(), item.channel))
    _LOGGER.debug("Home radios read: networks=%d, failed=%d", len(networks), failed)
    return tuple(networks)
