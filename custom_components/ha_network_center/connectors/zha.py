"""Zigbee Home Automation: the channel of the Zigbee network Home Assistant runs itself."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING

from .base import Connector, HomeRadio

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant


async def read_channels(hass: HomeAssistant) -> Sequence[int | None]:
    """The channel of the running network. Its settings hold the network key too: only the channel is taken."""
    # Imported when ZHA runs only: its libraries are installed with it.
    from homeassistant.components.zha.api import async_get_active_network_settings

    return [async_get_active_network_settings(hass).network_info.channel]


CONNECTOR = Connector(domain="zha", name="Zigbee Home Automation", radio=HomeRadio("Zigbee ZHA", read_channels))
