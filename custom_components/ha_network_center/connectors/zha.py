"""Zigbee Home Automation: the channel of the Zigbee network Home Assistant runs itself."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from homeassistant.loader import async_get_integration

from .base import Connector, HomeRadio, HomeReading

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

DOMAIN = "zha"
# What ZHA offers the other integrations of Home Assistant so that two radios agree on a channel.
# Its name is the one of a Silicon Labs firmware, but it answers for every Zigbee adapter.
CHANNEL_PLATFORM = "silabs_multiprotocol"


async def read_channels(hass: HomeAssistant) -> Sequence[HomeReading]:
    """The channel of the running network, unknown while ZHA does not run: it stops with its radio, and starts again with it.

    ZHA is asked for its channel, and whether its radio runs Thread too, through the platform it
    has for that: the settings of the network, which hold its key, never come here. The platform
    is loaded from the integration that runs, so that a home without Zigbee neither installs its
    libraries nor waits for it at start.
    """
    if not hass.config_entries.async_loaded_entries(DOMAIN):
        return [HomeReading(None, silent=True)] if any(not entry.disabled_by for entry in hass.config_entries.async_entries(DOMAIN)) else []
    platform = await (await async_get_integration(hass, DOMAIN)).async_get_platform(CHANNEL_PLATFORM)
    return [HomeReading(await platform.async_get_channel(hass), shared_radio=await platform.async_using_multipan(hass))]


CONNECTOR = Connector(domain=DOMAIN, name="Zigbee Home Automation", radio=HomeRadio("Zigbee ZHA", read_channels))
