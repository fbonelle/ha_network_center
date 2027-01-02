"""The channels of the other 2.4 GHz radios of the home: Zigbee and Thread, which share the band with Wi-Fi.

Each connector that knows one says how to read it (``HomeRadio``). Nothing is asked of the
radios themselves, and only a channel is kept, with what says where the network may go. The channels hardly ever change: what was read
serves for ten minutes. A network whose channel cannot be read for a while, because its bridge, its
broker or its integration does not answer, keeps the last one read: a failure there is no reason to
arrange the Wi-Fi another way. Nothing else of these networks is followed.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import replace
from time import monotonic
from typing import TYPE_CHECKING

from ..connectors import CONNECTORS
from ..connectors.base import HomeReading
from ..model.channel_plan import HOME_CHANNELS, HomeNetwork
from .provider_settings import DISABLED_SOURCES

if TYPE_CHECKING:
    from ..connectors.base import Connector
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)
KEPT_SECONDS = 600

# The networks each connector gave when it was last read, by their name.
type Known = dict[str, dict[str, HomeReading]]


async def read_home_networks(hass: HomeAssistant, entry: ConfigEntry) -> list[HomeNetwork]:
    """The Zigbee and Thread networks Home Assistant knows the channel of, by name then channel.

    One that cannot be read keeps the channel last read and never withholds the others. A source turned off is
    read by nobody. Two panels that ask together share one reading: the second waits for the first.
    """
    runtime = entry.runtime_data
    async with runtime.home_networks_lock:
        off = frozenset(entry.options.get(DISABLED_SOURCES, ()))
        if (kept := runtime.home_networks) is None or kept[0] != off or monotonic() - kept[1] >= KEPT_SECONDS:
            known = kept[3] if kept is not None else {}
            kept = runtime.home_networks = (off, monotonic(), await _read_networks(hass, off, known), known)
        return list(kept[2])


def _channel(reading: HomeReading) -> int | None:
    channel = reading.channel
    return channel if isinstance(channel, int) and not isinstance(channel, bool) and channel in HOME_CHANNELS else None


async def _read_connector(hass: HomeAssistant, connector: Connector, known: Mapping[str, HomeReading]) -> tuple[list[HomeReading], bool]:
    """The networks of one connector, each with its channel now or the last one read, and whether the reading failed."""
    assert connector.radio is not None
    needed, failed = connector.radio.through or connector.domain, False
    if needed in hass.config.components:
        try:
            readings = await connector.radio.read_channels(hass)
        except Exception as error:  # noqa: BLE001 - whatever another integration raises, the Wi-Fi advice goes on without it
            failed = True
            _LOGGER.debug("Home radio could not be read: error=%s", type(error).__name__)
        else:
            return [replace(known[item.name], silent=True) if _channel(item) is None and item.name in known else item for item in readings], False
    # It does not run, or could not be read: what it gave last holds for as long as it is set up in Home Assistant.
    there = known and any(not entry.disabled_by for entry in hass.config_entries.async_entries(needed))
    return ([replace(item, silent=True) for item in known.values()] if there else []), failed


async def _read_networks(hass: HomeAssistant, off: frozenset[str], known: Known) -> tuple[HomeNetwork, ...]:
    """Every network a connector gives now; what each gave is kept in ``known``."""
    found: set[HomeNetwork] = set()
    failed = 0
    for connector in CONNECTORS.values():
        if (radio := connector.radio) is None:
            continue
        needed = radio.through or connector.domain
        if needed in off or connector.domain in off:
            known.pop(connector.domain, None)
            continue
        readings, broken = await _read_connector(hass, connector, known.get(connector.domain, {}))
        failed += broken
        known[connector.domain] = {item.name: item for item in readings if _channel(item) is not None}
        found |= {HomeNetwork(" · ".join(filter(None, (radio.label, item.name))), channel, radio.follows, item.shared_radio, item.allowed, item.silent)
                  for item in readings if (channel := _channel(item)) is not None}
    networks = sorted(found, key=lambda item: (item.name.casefold(), item.channel))
    _LOGGER.debug("Home radios read: networks=%d, silent=%d, failed=%d", len(networks), sum(item.silent for item in networks), failed)
    return tuple(networks)
